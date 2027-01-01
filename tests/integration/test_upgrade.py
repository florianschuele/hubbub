"""Upgrading from every earlier version keeps all data.

The fixtures in tests/fixtures/upgrade/ were written by the released
versions themselves (see upgrade_fixture.py): Home Assistant's store files
after a household was filled with each version's code.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hubbub.const import DOMAIN
from custom_components.hubbub.domain import COLLECTIONS, hof, new_ulid
from custom_components.hubbub.domain.migrations import DATA_VERSION
from custom_components.hubbub.domain.pin import verify_pin
from tests.device_signer import TestDevice
from tests.integration.helpers import HOST, PUBLIC_URL, P, put, signed

FIXTURES = sorted((Path(__file__).parents[1] / "fixtures" / "upgrade").glob("*.json"))
ENTRY_ID = "01JUPGRADE0000000000000000"
PREFIX = f"{DOMAIN}.{ENTRY_ID}."


def load(path: Path) -> dict[str, Any]:
    fixture: dict[str, Any] = json.loads(path.read_text())
    return fixture


def saved_at(fixture: dict[str, Any]) -> datetime:
    """When the old version wrote the fixture (its last operation)."""
    seen = fixture["stores"][PREFIX + "meta"]["data"]["seen_ops"].values()
    return datetime.fromisoformat(max(seen).replace("Z", "+00:00"))


async def start(
    hass: HomeAssistant, hass_storage: dict[str, Any], fixture: dict[str, Any]
) -> MockConfigEntry:
    hass_storage.update(copy.deepcopy(fixture["stores"]))
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title="The Millers",
        data=fixture["entry"]["data"],
        options=fixture["entry"]["options"],
        version=fixture["entry"]["version"],
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture(autouse=True)
def no_exposure_check(aioclient_mock) -> None:
    for path in ("/", "/auth/authorize", "/api/"):
        aioclient_mock.get(PUBLIC_URL + path, status=404)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
async def test_upgrade_keeps_everything(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, freezer, path: Path
) -> None:
    fixture = load(path)
    freezer.move_to(saved_at(fixture) + timedelta(hours=1))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = await start(hass, hass_storage, fixture)
    assert entry.state is ConfigEntryState.LOADED
    household = entry.runtime_data.household
    expected = fixture["expected"]

    # every record, live or deleted, with every field it had
    for name, records in expected["records"].items():
        now = household.collection_data(name)
        assert set(now) >= set(records), name
        for record_id, old in records.items():
            new = now[record_id]
            assert {k: new.get(k) for k in old} == old, (name, record_id)
            # fields added since then are there, empty or derived
            if not new["deleted"]:
                assert set(new) >= set(COLLECTIONS[name].fields), (name, record_id)
    for member_id, balance in expected["balances"].items():
        assert household.balance(member_id) == balance
    for member in household.records("members"):
        assert bool(member["has_pin"]) == (member["pin_hash"] is not None)

    # a module that was switched on is still on, and its data is offered
    if "hof" in fixture["features"]:
        assert household.modules == ["hof"]
        assert "hof" in household.capabilities()
        assert hof.due(household, date(2027, 3, 1)).jobs == []  # in the window, and ticked off
        assert hof.due(household, date(2027, 9, 4)).harvest == ["Leek"]

    if fixture["pin"]:
        anna = next(m for m in household.records("members") if m["name"] == "Anna")
        assert verify_pin(fixture["pin"], anna["pin_hash"])

    # a phone paired with the old version still syncs, reads and writes
    if fixture["test_only_device_key"]:
        gateway = fixture["stores"][PREFIX + "gateway"]["data"]
        device = TestDevice(HOST)
        device.key = serialization.load_pem_private_key(
            fixture["test_only_device_key"].encode(), password=None
        )
        [paired] = gateway["devices"]
        device.device_id = paired["id"]
        client = await hass_client_no_auth()
        resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None})
        assert resp.status == 200, await resp.text()
        names = {
            c["record"].get("name") for c in (await resp.json())["changes"]
            if c["collection"] == "members"
        }  # fmt: skip
        assert {"Anna", "Tom", "Mia"} <= names
        lists = [r for r in household.records("shopping_lists") if r["name"] == "Groceries"]
        op = put("shopping_items", new_ulid(), list_id=lists[0]["id"], name="Butter")
        resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None, "ops": [op]})
        [result] = (await resp.json())["results"]
        assert result["status"] == "applied"

    # saved in the current format, and it loads again
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[PREFIX + "meta"]["data"]["version"] == DATA_VERSION
    for name in expected["records"]:
        assert set(hass_storage[PREFIX + name]["data"]) >= set(expected["records"][name])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_data_from_a_newer_version_is_left_alone(
    hass: HomeAssistant, hass_storage, freezer
) -> None:
    """Going back to an older Hubbub must not overwrite what a newer one saved."""
    fixture = load(FIXTURES[-1])
    freezer.move_to(saved_at(fixture) + timedelta(hours=1))
    fixture["stores"][PREFIX + "meta"]["data"]["version"] = DATA_VERSION + 1
    before = copy.deepcopy(fixture["stores"])
    entry = await start(hass, hass_storage, fixture)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.reason is not None
    assert "newer" in entry.reason
    for key, value in before.items():
        assert hass_storage[key] == value, key


async def test_unknown_gateway_fields_are_tolerated(
    hass: HomeAssistant, hass_storage, freezer
) -> None:
    """A field a newer version added to a paired phone does not break loading."""
    fixture = load(FIXTURES[-1])
    freezer.move_to(saved_at(fixture) + timedelta(hours=1))
    gateway = fixture["stores"][PREFIX + "gateway"]["data"]
    gateway["devices"][0]["future_field"] = 1
    gateway["settings"]["future_setting"] = True
    gateway["audit"] = [
        {"id": new_ulid(), "at": "2026-12-01T10:00:00+00:00", "kind": "paired", "later": 1}
    ]
    entry = await start(hass, hass_storage, fixture)
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.runtime_data.remote.state.devices) == 1
