"""Lights and thermostats in the phone app: an admin picks them, phones switch them.

Only what an admin picked in the panel, and only switching and setting a
temperature. Every paired phone may, adults' and children's alike (as at the
wall display); each action is reported as ``hubbub_home_action``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_capture_events, async_mock_service

from custom_components.hubbub.domain import Principal, Role, new_ulid
from tests.device_signer import TestDevice
from tests.integration.helpers import HOST, Admin, P, pair, put, signed

PICKED = ["light.kitchen", "switch.tree", "climate.living", "climate.hallway"]


def set_states(hass: HomeAssistant) -> None:
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Ceiling"})
    hass.states.async_set("light.garage", "off", {"friendly_name": "Garage"})
    hass.states.async_set("switch.tree", "off", {"friendly_name": "Tree"})
    hass.states.async_set(
        "climate.living",
        "heat",
        {
            "friendly_name": "Living room",
            "current_temperature": 20.5,
            "temperature": 21,
            "min_temp": 7,
            "max_temp": 28,
            "target_temp_step": 0.5,
            "hvac_action": "heating",
        },
    )
    # a room controller that only measures (some KNX ones)
    hass.states.async_set(
        "climate.hallway",
        "heat",
        {"friendly_name": "Hallway", "current_temperature": 19.5, "temperature": None},
    )
    hass.states.async_set("sensor.outside", "3", {"friendly_name": "Outside"})


def put_in_area(hass: HomeAssistant, entity_id: str, area: str) -> None:
    area_id = ar.async_get(hass).async_get_or_create(area).id
    domain, object_id = entity_id.split(".")
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(domain, "test", object_id, suggested_object_id=object_id)
    assert entry.entity_id == entity_id
    registry.async_update_entity(entity_id, area_id=area_id)


async def act(client: Any, device: TestDevice, **body: Any) -> tuple[int, Any]:
    resp = await signed(client, device, "POST", f"{P}/home", body)
    return resp.status, await resp.json()


async def test_an_admin_picks_what_the_phones_show(
    hass: HomeAssistant,
    enabled: Admin,
    client,
    setup_hubbub,
    hass_ws_client,
    hass_read_only_access_token,
) -> None:
    put_in_area(hass, "light.kitchen", "Kitchen")
    set_states(hass)

    offered = await enabled.call("hubbub/home/get")
    assert offered["entity_ids"] == []
    candidates = {c["entity_id"]: c for c in offered["candidates"]}
    assert set(candidates) == {*PICKED, "light.garage"}  # no sensors
    assert candidates["light.kitchen"] == {
        "entity_id": "light.kitchen",
        "name": "Ceiling",
        "area": "Kitchen",
        "domain": "light",
    }
    # areas first, then the rest
    assert offered["candidates"][0]["entity_id"] == "light.kitchen"

    assert await enabled.error("hubbub/home/select", entity_ids=["sensor.outside"]) == (
        "unsupported_entity"
    )
    assert await enabled.error("hubbub/home/select", entity_ids=["light.nowhere"]) == (
        "unknown_entity"
    )
    chosen = await enabled.call("hubbub/home/select", entity_ids=[*PICKED, "light.kitchen"])
    assert chosen["entity_ids"] == PICKED  # once each, in the order picked
    assert (await enabled.call("hubbub/home/get"))["entity_ids"] == PICKED

    # only admins pick
    other = await hass_ws_client(hass, hass_read_only_access_token)
    await other.send_json_auto_id({"type": "hubbub/home/select", "entity_ids": []})
    assert (await other.receive_json())["error"]["code"] == "unauthorized"

    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "GET", f"{P}/home")
    assert resp.status == 200
    things = {t["id"]: t for t in (await resp.json())["things"]}
    # by area (the kitchen first), then by name
    assert list(things) == ["light.kitchen", "climate.hallway", "climate.living", "switch.tree"]
    assert things["light.kitchen"] == {
        "id": "light.kitchen",
        "name": "Ceiling",
        "area": "Kitchen",
        "kind": "light",
        "reachable": True,
        "on": True,
        "heating": False,
    }
    assert things["climate.living"]["heating"] is True
    assert things["switch.tree"]["kind"] == "switch"
    assert things["switch.tree"]["on"] is False
    living = things["climate.living"]
    assert (living["current"], living["target"], living["min"], living["max"]) == (
        20.5,
        21.0,
        7.0,
        28.0,
    )
    assert (living["step"], living["mode"], living["action"]) == (0.5, "heat", "heating")
    assert things["climate.hallway"]["target"] is None

    # unsigned: nothing there
    assert (await client.get(f"{P}/home")).status == 404


async def test_phones_switch_only_what_was_picked(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    set_states(hass)
    await enabled.call("hubbub/home/select", entity_ids=PICKED)
    turn_off = async_mock_service(hass, "light", "turn_off")
    switch_on = async_mock_service(hass, "switch", "turn_on")
    set_temperature = async_mock_service(hass, "climate", "set_temperature")
    events = async_capture_events(hass, "hubbub_home_action")
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    anna = setup_hubbub.runtime_data.household.records("members")[0]["id"]

    status, body = await act(client, device, entity_id="light.kitchen", on=False)
    assert status == 200
    assert [c.data["entity_id"] for c in turn_off] == ["light.kitchen"]
    assert {t["id"] for t in body["things"]} == set(PICKED)
    await hass.async_block_till_done()
    assert events[-1].data == {
        "member_id": anna,
        "device_id": device.device_id,
        "entity_id": "light.kitchen",
        "on": False,
    }

    assert (await act(client, device, entity_id="switch.tree", on=True))[0] == 200
    assert len(switch_on) == 1

    status, _ = await act(client, device, entity_id="climate.living", temperature=22.5)
    assert status == 200
    assert set_temperature[-1].data == {"entity_id": "climate.living", "temperature": 22.5}

    # not picked, not a thermostat, out of its range, or one that only measures
    for body, error in (
        ({"entity_id": "light.garage", "on": True}, "unknown_entity"),
        ({"entity_id": "sensor.outside", "on": True}, "unknown_entity"),
        ({"entity_id": "switch.tree", "temperature": 20}, "unsupported_action"),
        ({"entity_id": "climate.living", "on": True}, "unsupported_action"),
        ({"entity_id": "climate.living", "temperature": 29}, "out_of_range"),
        ({"entity_id": "climate.hallway", "temperature": 21}, "unsupported_action"),
        ({"entity_id": "light.kitchen", "on": True, "temperature": 20}, "invalid_request"),
        ({"entity_id": "light.kitchen", "on": "yes"}, "invalid_request"),
        ({"entity_id": "climate.living", "temperature": True}, "invalid_request"),
        ({"entity_id": "light.kitchen"}, "invalid_request"),
    ):
        assert await act(client, device, **body) == (400, {"error": error}), body
    assert len(turn_off) == 1 and len(switch_on) == 1 and len(set_temperature) == 1

    # Home Assistant could not do it
    async def broken(_call: ServiceCall) -> None:
        raise HomeAssistantError("offline")

    hass.services.async_register("switch", "turn_off", broken)
    assert await act(client, device, entity_id="switch.tree", on=False) == (
        400,
        {"error": "failed"},
    )

    # dropped from the pick: no longer switchable
    await enabled.call("hubbub/home/select", entity_ids=["switch.tree"])
    assert await act(client, device, entity_id="light.kitchen", on=True) == (
        400,
        {"error": "unknown_entity"},
    )


async def test_a_childs_device_switches_too(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    set_states(hass)
    await enabled.call("hubbub/home/select", entity_ids=PICKED)
    turn_on = async_mock_service(hass, "light", "turn_on")
    ben = new_ulid()
    setup_hubbub.runtime_data.household.apply(
        [put("members", ben, name="Ben", kind="child")], Principal(Role.ADMIN, None)
    )
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device, member_id=ben)
    assert (await act(client, device, entity_id="light.kitchen", on=True))[0] == 200
    assert len(turn_on) == 1


async def test_the_stream_tells_when_a_picked_entity_changes(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    set_states(hass)
    await enabled.call("hubbub/home/select", entity_ids=PICKED)
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "GET", f"{P}/stream")
    first = json.loads(await resp.content.readline())
    assert "cursor" in first

    # two lights switched together: one notice
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Ceiling"})
    hass.states.async_set("switch.tree", "on", {"friendly_name": "Tree"})
    assert json.loads(await asyncio.wait_for(resp.content.readline(), 5)) == {"home": True}

    # something not picked: nothing
    hass.states.async_set("light.garage", "on")
    try:
        line = await asyncio.wait_for(resp.content.readline(), 1.5)
    except TimeoutError:
        line = b""
    assert line == b""
    # another pick: the phones fetch the new list
    await enabled.call("hubbub/home/select", entity_ids=["light.garage"])
    assert json.loads(await asyncio.wait_for(resp.content.readline(), 5)) == {"home": True}
    resp.close()


async def _login(hass: HomeAssistant, hass_ws_client, name: str) -> Any:
    """A wall tablet's Home Assistant login: a normal user, no admin."""
    from pytest_homeassistant_custom_component.common import CLIENT_ID

    user = await hass.auth.async_create_user(name, group_ids=["system-users"])
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return user, await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def test_the_wall_shows_and_switches_what_was_picked(
    hass: HomeAssistant,
    enabled: Admin,
    setup_hubbub,
    hass_ws_client,
    hass_read_only_access_token,
) -> None:
    set_states(hass)
    await enabled.call("hubbub/home/select", entity_ids=PICKED)
    user, ws = await _login(hass, hass_ws_client, "Kitchen")
    wall = Admin(ws)
    turn_on = async_mock_service(hass, "switch", "turn_on")
    set_temperature = async_mock_service(hass, "climate", "set_temperature")
    events = async_capture_events(hass, "hubbub_home_action")

    # the picked things now, and again after a change
    await ws.send_json_auto_id({"type": "hubbub/home/subscribe"})
    assert (await ws.receive_json())["success"]
    first = (await ws.receive_json())["event"]["things"]
    assert {t["id"] for t in first} == set(PICKED)
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Ceiling"})
    hass.states.async_set("light.garage", "on")  # not picked: no news of its own
    news = (await asyncio.wait_for(ws.receive_json(), 5))["event"]["things"]
    assert next(t for t in news if t["id"] == "light.kitchen")["on"] is False

    result = await wall.call("hubbub/home/act", entity_id="switch.tree", on=True)
    assert {t["id"] for t in result["things"]} == set(PICKED)
    assert [c.data["entity_id"] for c in turn_on] == ["switch.tree"]
    assert turn_on[0].context.user_id == user.id  # Home Assistant's logbook names the user
    await wall.call("hubbub/home/act", entity_id="climate.living", temperature=22.5)
    assert set_temperature[0].data["temperature"] == 22.5
    await hass.async_block_till_done()
    assert [e.data for e in events] == [
        {"user_id": user.id, "entity_id": "switch.tree", "on": True},
        {"user_id": user.id, "entity_id": "climate.living", "temperature": 22.5},
    ]

    # only what was picked, only switching or a temperature, one at a time
    for body, code in [
        ({"entity_id": "light.garage", "on": True}, "unknown_entity"),
        ({"entity_id": "climate.living", "temperature": 99}, "out_of_range"),
        ({"entity_id": "switch.tree", "temperature": 20}, "unsupported_action"),
        ({"entity_id": "switch.tree"}, "invalid_request"),
        ({"entity_id": "switch.tree", "on": True, "temperature": 20}, "invalid_request"),
        ({"entity_id": "climate.living", "temperature": True}, "invalid_request"),
    ]:
        assert await wall.error("hubbub/home/act", **body) == code, body
    assert len(turn_on) == 1

    # a user who may only look in Home Assistant may only look here
    viewer = Admin(await hass_ws_client(hass, hass_read_only_access_token))
    assert await viewer.error("hubbub/home/act", entity_id="switch.tree", on=False) == (
        "unauthorized"
    )

    # a new pick reaches the open subscription
    await enabled.call("hubbub/home/select", entity_ids=["light.garage"])
    while True:
        things = (await asyncio.wait_for(ws.receive_json(), 5))["event"]["things"]
        if [t["id"] for t in things] == ["light.garage"]:
            break
