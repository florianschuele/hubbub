"""The Hof module across Home Assistant: the switch, both ways to sync, and a restart."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.hubbub.domain import new_ulid
from custom_components.hubbub.domain.schema import FEATURES
from tests.device_signer import TestDevice
from tests.integration.helpers import HOST, Admin, P, pair, put, signed
from tests.integration.test_child_devices import add_members, phone_sync


async def phone_capabilities(client: Any, device: TestDevice) -> list[str]:
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None, "ops": []})
    assert resp.status == 200, await resp.text()
    capabilities: list[str] = (await resp.json())["capabilities"]
    return capabilities


async def test_an_admin_switches_the_module_and_every_client_hears(
    hass: HomeAssistant,
    enabled: Admin,
    client,
    setup_hubbub,
    hass_ws_client,
    hass_read_only_access_token,
) -> None:
    household = setup_hubbub.runtime_data.household
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)

    # off: nobody is offered it, on the panel's way or the phone's
    assert (await enabled.call("hubbub/info"))["capabilities"] == list(FEATURES)
    assert "hof" not in await phone_capabilities(client, device)
    season = new_ulid()
    assert await phone_sync(client, device, [put("hof_seasons", season, year=2027, name="x")]) == [
        ("rejected", "module_off")
    ]

    # an open panel is nudged with a new cursor, so it asks again
    await enabled.ws.send_json_auto_id({"type": "hubbub/subscribe"})
    subscription = (await enabled.ws.receive_json())["id"]
    assert (await enabled.ws.receive_json())["event"] == {"cursor": household.seq}
    before = household.seq
    await enabled.ws.send_json_auto_id({"type": "hubbub/modules/update", "modules": ["hof"]})
    first, second = await enabled.ws.receive_json(), await enabled.ws.receive_json()
    nudge, answer = (first, second) if first["type"] == "event" else (second, first)
    assert answer["result"] == {"modules": ["hof"]}
    assert (nudge["id"], nudge["event"]) == (subscription, {"cursor": before + 1})

    assert (await enabled.call("hubbub/info"))["capabilities"] == [*FEATURES, "hof"]
    sync = await enabled.call("hubbub/sync", cursor=None)
    assert sync["capabilities"] == [*FEATURES, "hof"]
    assert {"hof", "push", "home"} <= set(await phone_capabilities(client, device))
    resp = await signed(client, device, "GET", f"{P}/pair/status")
    assert "hof" in (await resp.json())["capabilities"]

    # only an admin, and only modules there are
    assert "hof" in await enabled.error("hubbub/modules/update", modules=["budget"])
    assert await enabled.error("hubbub/modules/update", modules=["hof", "hof"])
    member = await hass_ws_client(hass, hass_read_only_access_token)
    await member.send_json_auto_id({"type": "hubbub/modules/update", "modules": []})
    assert (await member.receive_json())["error"]["code"] == "unauthorized"
    assert household.modules == ["hof"]


async def test_a_plan_from_a_phone_and_a_childs_tick(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    await enabled.call("hubbub/modules/update", modules=["hof"])
    household = setup_hubbub.runtime_data.household
    ids = add_members(setup_hubbub, Ben="child")
    parent, child = TestDevice(HOST), TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, parent)
    await pair(enabled, client, setup_hubbub, child, member_id=ids["Ben"])

    season, crop, job, tick = (new_ulid() for _ in range(4))
    window = {"from": "02-16", "to": "03-31"}
    plan = [
        put("hof_seasons", season, year=2027, name="Gartenplan 2027", plan="gartenplan"),
        put("hof_crops", crop, season_id=season, key="lauch", name="Lauch"),
        put("hof_jobs", job, season_id=season, crop_id=crop, kind="indoors", title="Vorziehen")
        | {
            "fields": {
                "season_id": season,
                "crop_id": crop,
                "kind": "indoors",
                "title": "Vorziehen",
            }
            | window
        },
    ]
    # the plan is an adult's: a child's phone may not write it, a parent's may
    assert await phone_sync(client, child, plan) == [
        ("rejected", "forbidden"),
        ("rejected", "invalid_ref:season_id"),
        ("rejected", "invalid_ref:season_id"),
    ]
    plan = [op | {"id": new_ulid()} for op in plan]
    assert await phone_sync(client, parent, plan) == [("applied", None)] * 3

    # the child ticks the job off, as itself
    done = put("hof_log", tick, season_id=season, day="2027-02-20", kind="done", job_id=job)
    assert await phone_sync(client, child, [done]) == [("applied", None)]
    entry = household.get("hof_log", tick)
    assert entry is not None
    assert (entry["created_by"], entry["crop_id"]) == (ids["Ben"], crop)

    # and everything is there again after a restart of Home Assistant
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    household = setup_hubbub.runtime_data.household
    assert household.modules == ["hof"]
    assert [j["from"] for j in household.records("hof_jobs")] == ["02-16"]
    assert household.get("hof_log", tick) is not None
