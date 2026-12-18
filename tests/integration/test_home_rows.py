"""One list of lights and heating for phones, the wall and ESP32 displays.

An admin groups thermostats of one room into one row, puts a heater's socket
with the heating and gives rows names of their own. Displays read the rows
from ``sensor.hubbub_home`` and switch them through Hubbub, only what is
picked, without Home Assistant's permission to perform actions.
"""

from __future__ import annotations

from datetime import timedelta
import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.hubbub.displays import MAX_TAPS
from tests.integration.helpers import Admin
from tests.integration.test_displays import make_device, tap
from tests.integration.test_home import put_in_area, set_states

HOME = "sensor.hubbub_home"
PICKED = ["light.kitchen", "switch.tree", "climate.living", "climate.hallway", "climate.window"]


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    return Admin(await hass_ws_client(hass))


def more_states(hass: HomeAssistant) -> None:
    set_states(hass)
    # a second radiator in the living room, with other limits
    hass.states.async_set(
        "climate.window",
        "heat",
        {
            "friendly_name": "Window",
            "current_temperature": 19.0,
            "temperature": 21,
            "min_temp": 10,
            "max_temp": 25,
            "target_temp_step": 1,
            "hvac_action": "idle",
        },
    )


def shown(hass: HomeAssistant) -> dict[str, Any]:
    state = hass.states.get(HOME)
    assert state is not None
    data: dict[str, Any] = json.loads(state.attributes["display"])
    return data


async def test_groups_heating_switches_and_names(hass: HomeAssistant, ws: Admin) -> None:
    put_in_area(hass, "climate.living", "Living room")
    put_in_area(hass, "climate.window", "Living room")
    more_states(hass)
    chosen = await ws.call(
        "hubbub/home/select",
        entity_ids=PICKED,
        groups=[["climate.living", "climate.window"]],
        heating=["switch.tree"],
        names={"climate.living": "Radiators", "light.kitchen": " "},
    )
    assert chosen["groups"] == [["climate.living", "climate.window"]]
    assert chosen["heating"] == ["switch.tree"]
    assert chosen["names"] == {"climate.living": "Radiators"}  # an empty name is none

    for bad, error in (
        ({"groups": [["climate.living"]]}, "invalid_group"),
        ({"groups": [["climate.living", "switch.tree"]]}, "invalid_group"),
        ({"groups": [["climate.living", "climate.nowhere"]]}, "invalid_group"),
        (
            {
                "groups": [
                    ["climate.living", "climate.window"],
                    ["climate.window", "climate.hallway"],
                ]
            },
            "invalid_group",
        ),
        ({"heating": ["climate.hallway"]}, "invalid_heating"),
        ({"heating": ["light.garage"]}, "invalid_heating"),
        # the window's row is the group's: it is named through the living room
        ({"names": {"climate.window": "Window"}}, "invalid_name"),
        ({"names": {"light.kitchen": "x" * 41}}, "invalid_name"),
    ):
        assert await ws.error("hubbub/home/select", entity_ids=PICKED, **bad) == error

    # picking again without them keeps them
    await ws.call("hubbub/home/select", entity_ids=PICKED)
    home = await ws.call("hubbub/home/get")
    assert (home["groups"], home["heating"], home["names"]) == (
        [["climate.living", "climate.window"]],
        ["switch.tree"],
        {"climate.living": "Radiators"},
    )

    things = {t["id"]: t for t in setup_things(hass)}
    assert set(things) == {"light.kitchen", "switch.tree", "climate.living", "climate.hallway"}
    radiators = things["climate.living"]
    assert radiators["name"] == "Radiators"
    assert radiators["members"] == ["climate.living", "climate.window"]
    assert radiators["heating"] is True
    # the first one's temperatures, the narrowest limits, heating if one heats
    assert (radiators["current"], radiators["target"]) == (20.5, 21.0)
    assert (radiators["min"], radiators["max"], radiators["step"]) == (10.0, 25.0, 1.0)
    assert radiators["action"] == "heating"
    assert things["switch.tree"]["heating"] is True
    assert things["light.kitchen"]["heating"] is False

    # one radiator unpicked: no group left, the name stays with the living room
    await ws.call("hubbub/home/select", entity_ids=PICKED[:4])
    home = await ws.call("hubbub/home/get")
    assert (home["groups"], home["names"]) == ([], {"climate.living": "Radiators"})


def setup_things(hass: HomeAssistant) -> list[dict[str, Any]]:
    [entry] = hass.config_entries.async_entries("hubbub")
    things: list[dict[str, Any]] = entry.runtime_data.home.things()
    return things


async def test_a_group_is_set_as_one(hass: HomeAssistant, ws: Admin) -> None:
    more_states(hass)
    await ws.call(
        "hubbub/home/select",
        entity_ids=PICKED,
        groups=[["climate.living", "climate.window", "climate.hallway"]],
    )
    set_temperature = async_mock_service(hass, "climate", "set_temperature")
    [entry] = hass.config_entries.async_entries("hubbub")
    home = entry.runtime_data.home
    await home.async_set_temperature("climate.living", 22)
    # all that take a temperature (the hallway only measures)
    assert set_temperature[-1].data == {
        "entity_id": ["climate.living", "climate.window"],
        "temperature": 22.0,
    }
    with pytest.raises(ValueError, match="out_of_range"):
        await home.async_set_temperature("climate.living", 26)  # the window's limit
    with pytest.raises(ValueError, match="unknown_entity"):
        await home.async_set_temperature("climate.window", 22)  # not a row of its own


async def test_displays_read_and_switch_the_rows(hass: HomeAssistant, ws: Admin) -> None:
    put_in_area(hass, "light.kitchen", "Kitchen")
    more_states(hass)
    assert shown(hass) == {"v": 1, "h": []}
    await ws.call(
        "hubbub/home/select",
        entity_ids=PICKED,
        groups=[["climate.living", "climate.window"]],
        heating=["switch.tree"],
        names={"light.kitchen": "Ceiling light"},
    )
    await hass.async_block_till_done()
    state = hass.states.get(HOME)
    assert state is not None and state.state == "4"
    rows = {r["i"]: r for r in shown(hass)["h"]}
    assert rows["light.kitchen"] == {
        "i": "light.kitchen",
        "n": "Ceiling light",
        "s": "Kitchen",
        "k": "l",
        "r": 1,
        "o": 1,
    }
    assert rows["switch.tree"] == {
        "i": "switch.tree",
        "n": "Tree",
        "s": "",
        "k": "s",
        "r": 1,
        "h": 1,
        "o": 0,
    }
    assert rows["climate.living"] == {
        "i": "climate.living",
        "n": "Living room",
        "s": "",
        "k": "c",
        "r": 1,
        "h": 1,
        "c": 20.5,
        "t": 21.0,
        "lo": 10.0,
        "hi": 25.0,
        "st": 1.0,
        "w": 1,
    }
    assert "t" not in rows["climate.hallway"]  # it only measures

    # a light switched elsewhere: the sensor follows, the household does not
    [entry] = hass.config_entries.async_entries("hubbub")
    seq = entry.runtime_data.household.seq
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Ceiling"})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert {r["i"]: r for r in shown(hass)["h"]}["light.kitchen"]["o"] == 0
    assert entry.runtime_data.household.seq == seq

    turn_on = async_mock_service(hass, "light", "turn_on")
    set_temperature = async_mock_service(hass, "climate", "set_temperature")
    events = async_capture_events(hass, "hubbub_home_action")
    kitchen = make_device(hass, "esphome", "Kitchen display")
    displays = entry.runtime_data.displays

    await tap(hass, kitchen, action="home_switch", entity="light.kitchen", on="on")
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in turn_on] == ["light.kitchen"]
    assert events[-1].data == {"device_id": kitchen, "entity_id": "light.kitchen", "on": True}

    await tap(hass, kitchen, action="home_temperature", entity="climate.living", temperature="22.5")
    await hass.async_block_till_done()
    assert set_temperature[-1].data == {
        "entity_id": ["climate.living", "climate.window"],
        "temperature": 22.5,
    }
    assert events[-1].data == {
        "device_id": kitchen,
        "entity_id": "climate.living",
        "temperature": 22.5,
    }

    # only what is picked, and only what makes sense
    for data, error in (
        ({"action": "home_switch", "entity": "light.garage", "on": "on"}, "unknown_entity"),
        ({"action": "home_switch", "entity": "climate.window", "on": "on"}, "unknown_entity"),
        ({"action": "home_switch", "entity": "light.kitchen", "on": "yes"}, "invalid:on"),
        (
            {"action": "home_temperature", "entity": "climate.living", "temperature": "hot"},
            "invalid:temperature",
        ),
        (
            {"action": "home_temperature", "entity": "climate.living", "temperature": "40"},
            "out_of_range",
        ),
        ({"action": "home_switch", "entity": "climate.living", "on": "on"}, "unsupported_action"),
    ):
        await tap(hass, kitchen, **data)
        await hass.async_block_till_done()
        assert displays.seen[kitchen].last_error == error, data
    assert len(turn_on) == 1 and len(set_temperature) == 1

    # not an ESPHome device: not listened to
    other = make_device(hass, "mqtt", "Something else")
    await tap(hass, other, action="home_switch", entity="light.kitchen", on="on")
    await hass.async_block_till_done()
    assert len(turn_on) == 1

    # a stuck button: as many as any display may tap in a minute
    for _ in range(MAX_TAPS + 3):
        await tap(hass, kitchen, action="home_switch", entity="light.kitchen", on="on")
    await hass.async_block_till_done()
    assert len(turn_on) < MAX_TAPS
    assert displays.seen[kitchen].last_error == "too_many_taps"
