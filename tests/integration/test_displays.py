"""ESP32 displays: sensor.hubbub_today and taps sent as ESPHome events."""

from __future__ import annotations

import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.hubbub.displays import EVENT_TYPE, MAX_TAPS
from custom_components.hubbub.domain import new_ulid

from .helpers import Admin, put

TODAY = "sensor.hubbub_today"


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    return Admin(await hass_ws_client(hass))


def make_device(hass: HomeAssistant, domain: str, name: str) -> str:
    entry = MockConfigEntry(domain=domain, title=name)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(domain, name)}, name=name
    )
    return device.id


async def tap(hass: HomeAssistant, device_id: str, **data: Any) -> None:
    hass.bus.async_fire(EVENT_TYPE, {"device_id": device_id, **data})
    await hass.async_block_till_done()


def shown(hass: HomeAssistant) -> dict[str, Any]:
    state = hass.states.get(TODAY)
    assert state is not None
    data: dict[str, Any] = json.loads(state.attributes["display"])
    return data


async def apply(ws: Admin, *ops: dict[str, Any]) -> None:
    results = (await ws.call("hubbub/sync", cursor=None, ops=list(ops)))["results"]
    assert all(r["status"] == "applied" for r in results), results


async def test_display_checks_off_a_chore(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """Roadmap 0.7: checking off a task on the display reaches everyone."""
    household = setup_hubbub.runtime_data.household
    mia, room, groceries, milk = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    await apply(
        ws,
        put("members", mia, name="Mia", kind="child"),
        put("tasks", room, title="Tidy room", assignees=[mia], points=10, needs_approval=True),
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", milk, list_id=groceries, name="Milk"),
    )
    state = hass.states.get(TODAY)
    assert state.state == household.today().isoformat()
    assert state.attributes["open_tasks"] == 1
    assert state.attributes["shopping_items"] == 1
    data = shown(hass)
    [task] = data["t"]
    assert data["m"][task["f"][0]]["id"] == mia

    kitchen = make_device(hass, "esphome", "Kitchen display")
    completed = async_capture_events(hass, "hubbub_task_completed")
    await tap(hass, kitchen, action="hello", version="0.7.0")
    await tap(hass, kitchen, action="complete", task=room, member=mia, due=task["d"])
    [completion] = household.records("completions")
    assert (completion["member_id"], completion["status"]) == (mia, "pending")
    assert household.balance(mia) == 0
    assert len(completed) == 1
    assert shown(hass)["t"] == []

    await tap(hass, kitchen, action="check", item=milk)
    assert household.get("shopping_items", milk)["checked"] is True
    assert hass.states.get(TODAY).attributes["shopping_items"] == 0

    # a second tap on the same chore changes nothing
    await tap(hass, kitchen, action="complete", task=room, member=mia, due="")
    assert len(household.records("completions")) == 1
    info = setup_hubbub.runtime_data.displays.seen[kitchen]
    assert (info.name, info.version) == ("Kitchen display", "0.7.0")
    assert info.last_error == "already_done"


async def test_display_adds_to_the_shopping_list(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """A child taps the banana: it is on the list, once."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    kitchen = make_device(hass, "esphome", "Kitchen display")
    assert "add" not in shown(hass)
    groceries = new_ulid()
    await apply(ws, put("shopping_lists", groceries, name="Groceries"))
    offer = shown(hass)["add"]
    assert offer["l"] == [{"id": groceries, "n": "Groceries"}]
    [emoji, name, _color] = offer["q"][7]

    await tap(hass, kitchen, action="add_item", list=groceries, name=name)
    [item] = household.records("shopping_items")
    assert (item["name"], item["checked"], item["list_id"]) == (name, False, groceries)
    [shopping_list] = shown(hass)["sl"]
    assert shopping_list["i"] == [{"id": item["id"], "s": name, "q": "", "e": emoji}]
    assert hass.states.get(TODAY).attributes["shopping_items"] == 1

    await tap(hass, kitchen, action="add_item", list=groceries, name=name.upper())
    assert displays.seen[kitchen].last_error == "already_there"
    await tap(hass, kitchen, action="add_item", list=groceries, name="Schrauben 4x40")
    assert displays.seen[kitchen].last_error is None
    assert [i["name"] for i in household.records("shopping_items")] == [name, "Schrauben 4x40"]

    for data in (
        {"list": groceries},
        {"list": groceries, "name": 5},
        {"list": groceries, "name": "x" * 61},
        {"name": "Milk"},
        {"list": new_ulid(), "name": "Milk"},
    ):
        await tap(hass, kitchen, action="add_item", **data)
        assert displays.seen[kitchen].last_error is not None, data
    assert len(household.records("shopping_items")) == 2


async def test_only_esphome_devices(
    hass: HomeAssistant, setup_hubbub, ws, caplog: pytest.LogCaptureFixture
) -> None:
    household = setup_hubbub.runtime_data.household
    groceries, milk = new_ulid(), new_ulid()
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", milk, list_id=groceries, name="Milk"),
    )
    other = make_device(hass, "zha", "Button")
    for device_id in (other, "nonexistent", None):
        await tap(hass, device_id, action="check", item=milk)  # type: ignore[arg-type]
    assert not household.get("shopping_items", milk)["checked"]
    assert caplog.text.count("not an ESPHome device") == 3

    kitchen = make_device(hass, "esphome", "Kitchen display")
    dr.async_get(hass).async_update_device(kitchen, disabled_by=dr.DeviceEntryDisabler.USER)
    await tap(hass, kitchen, action="check", item=milk)
    assert not household.get("shopping_items", milk)["checked"]


async def test_bad_requests_and_flooding(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    kitchen = make_device(hass, "esphome", "Kitchen display")
    for data in (
        {"action": "delete_everything"},
        {"action": "check"},
        {"action": "check", "item": "x" * 65},
        {"action": "complete", "task": new_ulid()},
        {"action": "complete", "task": new_ulid(), "member": 5},
    ):
        await tap(hass, kitchen, **data)
        assert displays.seen[kitchen].last_error is not None
    assert household.records("completions") == []

    groceries = new_ulid()
    items = [new_ulid() for _ in range(MAX_TAPS + 5)]
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        *[put("shopping_items", i, list_id=groceries, name="Thing") for i in items],
    )
    displays.seen[kitchen].taps.clear()
    for item in items:
        await tap(hass, kitchen, action="check", item=item)
    checked = [i for i in items if household.get("shopping_items", i)["checked"]]
    assert len(checked) == MAX_TAPS
    assert displays.seen[kitchen].last_error == "too_many_taps"


async def test_today_follows_the_language(hass: HomeAssistant, setup_hubbub, ws) -> None:
    await hass.config.async_update(language="de")
    await apply(ws, put("tasks", new_ulid(), title="Müll", assignment="open"))
    data = shown(hass)
    assert data["l"]["tasks"] == "Aufgaben"
    assert [day["l"] for day in data["w"]][:2] == ["Heute", "Morgen"]
    assert len(data["w"]) == 7
    assert data["t"][0]["s"] == "Müll"
    assert "Müll" in hass.states.get(TODAY).attributes["display"]
