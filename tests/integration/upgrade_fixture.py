"""Write an upgrade fixture: the data an old version of Hubbub saves.

Not collected by default. To add a fixture for a released version, run this
file with that version's code (it works with 0.1 and later):

    git worktree add /tmp/hubbub-0.5 <commit>
    cp tests/integration/upgrade_fixture.py /tmp/hubbub-0.5/tests/integration/
    cd /tmp/hubbub-0.5 && HUBBUB_FIXTURE_OUT=$OLDPWD/tests/fixtures/upgrade/0.5.json \\
        $OLDPWD/.venv/bin/pytest -p no:cacheprovider tests/integration/upgrade_fixture.py

It sets up a household with that version, fills every collection it knows
(and a phone pairing and PINs where they exist), lets it save, and writes
Home Assistant's store files plus what test_upgrade.py should find in them.
Feature detection keeps it independent of the version's API.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

# Imported here, before Home Assistant's test harness puts its own
# custom_components package first.
from custom_components.hubbub import const
from custom_components.hubbub.domain import COLLECTIONS, SYSTEM, Principal, Role, new_ulid

OUT = os.environ.get("HUBBUB_FIXTURE_OUT")
ENTRY_ID = "01JUPGRADE0000000000000000"
PUBLIC_URL = "https://home.example.org"
PIN = "2468"

pytestmark = pytest.mark.skipif(not OUT, reason="set HUBBUB_FIXTURE_OUT to write a fixture")


def _op(collection: str, record_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": collection,
        "record_id": record_id,
        "fields": fields,
    }


def _delete(collection: str, record_id: str) -> dict[str, Any]:
    return {"id": new_ulid(), "type": "delete", "collection": collection, "record_id": record_id}


def _apply(household: Any, ops: list[dict[str, Any]], principal: Any) -> None:
    for result in household.apply(ops, principal):
        assert result.status == "applied", result


async def test_write_fixture(hass, hass_storage) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        entry_id=ENTRY_ID,
        title="The Millers",
        data={const.CONF_HOUSEHOLD_NAME: "The Millers", const.CONF_FIRST_MEMBER: "Anna"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    data = entry.runtime_data
    household = data.household
    anna = household.records("members")[0]["id"]
    tom, mia, gone = new_ulid(), new_ulid(), new_ulid()
    has = set(COLLECTIONS)
    features: list[str] = []

    # ---- members, shopping (0.1)
    _apply(
        household,
        [
            _op("members", tom, name="Tom", kind="adult", birthday="1988-03-14", color="#e94f37"),
            _op("members", mia, name="Mia", kind="child", birthday="2016-07-01"),
            _op("members", gone, name="Guest", kind="adult"),
        ],
        SYSTEM,
    )
    groceries, drugstore = new_ulid(), new_ulid()
    milk, eggs, bread, soap = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    _apply(
        household,
        [
            _op("shopping_lists", groceries, name="Groceries", position=1),
            _op("shopping_lists", drugstore, name="Drugstore", position=2),
            _op("shopping_items", milk, list_id=groceries, name="Milk", quantity=2, unit="l"),
            _op("shopping_items", eggs, list_id=groceries, name="Äpfel & Eier", position=2),
            _op("shopping_items", bread, list_id=groceries, name="Bread", checked=True),
            _op("shopping_items", soap, list_id=drugstore, name="Soap"),
        ],
        SYSTEM,
    )
    _apply(household, [_delete("members", gone), _delete("shopping_items", soap)], SYSTEM)
    features += ["members", "shopping", "tombstones"]

    # ---- PINs (0.3)
    if hasattr(household, "set_pin_hash"):
        from custom_components.hubbub.domain.pin import hash_pin

        household.set_pin_hash(anna, hash_pin(PIN))
        features.append("pin")

    # ---- tasks, completions, points, rewards (0.3)
    if "tasks" in has:
        trash, room, once = new_ulid(), new_ulid(), new_ulid()
        today = household.today().isoformat()
        _apply(
            household,
            [
                _op(
                    "tasks",
                    trash,
                    title="Take out the trash",
                    assignees=[tom, mia],
                    assignment="rotating",
                    due=today,
                    repeat="FREQ=WEEKLY;BYDAY=TU",
                    points=5,
                ),
                _op(
                    "tasks",
                    room,
                    title="Tidy your room",
                    assignees=[mia],
                    due=today,
                    points=10,
                    needs_approval=True,
                ),
                _op("tasks", once, title="Call the plumber", assignees=[anna], assignment="fixed"),
            ],
            SYSTEM,
        )
        child = Principal(Role.MEMBER, mia)
        adult = Principal(Role.MEMBER, anna)
        _apply(household, [_op("completions", new_ulid(), task_id=trash, member_id=tom,
                               due=today)], adult)  # fmt: skip
        _apply(household, [_op("completions", new_ulid(), task_id=room, member_id=mia,
                               due=today)], child)  # fmt: skip
        household.adjust_points(mia, 25, "Helped with the groceries", None)
        ice, movie = new_ulid(), new_ulid()
        _apply(
            household,
            [
                _op("rewards", ice, title="Ice cream", cost=10),
                _op("rewards", movie, title="Movie night", cost=30),
            ],
            SYSTEM,
        )
        approved, requested = new_ulid(), new_ulid()
        _apply(household, [_op("redemptions", approved, reward_id=ice, member_id=mia)], child)
        _apply(household, [_op("redemptions", approved, status="approved")], adult)
        _apply(household, [_op("redemptions", requested, reward_id=ice, member_id=mia)], child)
        features += ["tasks", "points", "rewards"]

    # ---- the calendar (0.4)
    if "events" in has:
        swim, trip, dentist = new_ulid(), new_ulid(), new_ulid()
        _apply(
            household,
            [
                _op(
                    "events",
                    swim,
                    summary="Swimming",
                    start="2026-12-01T16:30:00",
                    end="2026-12-01T17:30:00",
                    tz="Europe/Berlin",
                    rrule="FREQ=WEEKLY",
                    exdates=["2026-12-22T16:30:00"],
                    participants=[mia],
                    location="Pool",
                    reminders=[30],
                ),
                _op(
                    "events",
                    trip,
                    summary="Trip to the sea",
                    start="2026-12-27",
                    end="2026-12-31",
                    participants=[anna, tom, mia],
                ),
                _op(
                    "events",
                    dentist,
                    summary="Dentist",
                    start="2026-12-16T09:00:00",
                    end="2026-12-16T09:30:00",
                    tz="Europe/Berlin",
                    color="#8e5ea2",
                ),
            ],
            SYSTEM,
        )
        features.append("events")

    # ---- the meal plan and the pinboard (0.8)
    if "meals" in has:
        _apply(
            household,
            [
                _op(
                    "meals",
                    new_ulid(),
                    date="2026-12-15",
                    title="Spaghetti",
                    cook=tom,
                    ingredients="500 g spaghetti\n1 onion",
                    url="https://example.com/r",
                ),
                _op("notes", new_ulid(), text="Swim bag!", until="2026-12-31", position=1),
            ],
            SYSTEM,
        )
        features.append("meals")

    # ---- the Hof, a module that is switched on (1.12)
    if "hof_seasons" in has:
        household.set_modules(["hof"])
        season, leek, sow, harvest = new_ulid(), new_ulid(), new_ulid(), new_ulid()
        plot, block, bed, run = new_ulid(), new_ulid(), new_ulid(), new_ulid()
        hens, feed = new_ulid(), new_ulid()
        _apply(
            household,
            [
                _op("hof_seasons", season, year=2027, name="Garden 2027", plan="garden",
                    last_frost="05-15", shift_days=7),
                _op("hof_crops", leek, season_id=season, key="leek", name="Leek",
                    family="Alliums", yield_min=40, yield_max=60, yield_unit="stalks", position=1),
                _op("hof_jobs", sow, season_id=season, crop_id=leek, key="sow", kind="indoors",
                    title="Sow leeks", shopping=[{"name": "Seed", "quantity": "1 bag"}],
                    **{"from": "02-16", "to": "03-31"}),
                _op("hof_jobs", harvest, season_id=season, crop_id=leek, key="harvest",
                    kind="harvest", **{"from": "09-01", "to": "03-31"}),
                _op("hof_plots", plot, key="orchard", name="Orchard",
                    outline=[[0, 0], [20, 0], [20, 40], [0, 40]]),
                _op("hof_areas", block, plot_id=plot, key="block-a", name="Block A", kind="block",
                    shape={"x": 2, "y": 2, "w": 8, "h": 6}),
                _op("hof_areas", bed, plot_id=plot, key="bed-1", name="Bed 1", kind="bed",
                    parent_id=block, length_m=5, width_m=0.75, label="Alliums"),
                _op("hof_areas", run, plot_id=plot, key="run-north", name="North run", kind="run",
                    animals_from="06-01"),
                _op("hof_plantings", new_ulid(), season_id=season, area_id=bed, crop_id=leek,
                    from_m=0, to_m=1.5, amount="30 plants", plan="garden",
                    **{"from": "07-16", "to": "03-31"}),
                _op("hof_groups", hens, key="hens", name="Hens", picture="🐔", count=10,
                    areas=[run], rotate_days=42),
                _op("hof_moves", new_ulid(), group_id=hens, day="2027-05-07", areas=[run]),
                _op("hof_jobs", new_ulid(), season_id=season, group_id=hens, kind="care",
                    title="Lime the coop", **{"from": "05-16", "to": "05-31"}),
                _op("hof_log", new_ulid(), season_id=season, day="2027-02-20", kind="done",
                    job_id=sow),
                _op("hof_log", new_ulid(), season_id=season, day="2027-09-04", kind="harvest",
                    crop_id=leek, amount=12, unit="stalks"),
                _op("hof_log", new_ulid(), season_id=season, day="2027-05-20", kind="harvest",
                    group_id=hens, amount=7, unit="eggs"),
                _op("hof_log", new_ulid(), season_id=season, day="2027-01-09", kind="note",
                    text="First vole by bed 2."),
                _op("tasks", feed, title="Feed the hens", assignees=[mia], due="2027-05-20",
                    repeat="FREQ=DAILY", points=3, hof_group=hens),
            ],
            SYSTEM,
        )  # fmt: skip
        features.append("hof")

    # ---- a paired phone (0.2)
    private_key = None
    remote = getattr(data, "remote", None)
    if remote is not None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        from custom_components.hubbub.gateway import state as gateway_state

        key = ec.generate_private_key(ec.SECP256R1())
        public = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        state = remote.state
        state.settings.enabled = True
        state.settings.public_url = PUBLIC_URL
        device_id = new_ulid()
        now = "2026-12-01T10:00:00+00:00"
        state.devices[device_id] = gateway_state.Device(
            id=device_id,
            member_id=anna,
            name="Anna's phone",
            public_key=base64.urlsafe_b64encode(public).rstrip(b"=").decode(),
            status="active",
            created_at=now,
            app_origin=gateway_state.CENTRAL_APP_ORIGIN,
            confirmed_at=now,
        )
        state.changed()
        private_key = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        features.append("phone")

    # what test_upgrade.py must find: every record as this version saw it
    expected = {
        name: {record_id: record for record_id, record in household.collection_data(name).items()}
        for name in COLLECTIONS
    }
    balances = (
        {m["id"]: household.balance(m["id"]) for m in household.records("members")}
        if hasattr(household, "balance")
        else {}
    )

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    stores = {
        key: value
        for key, value in hass_storage.items()
        if key.startswith(f"{const.DOMAIN}.{ENTRY_ID}.")
    }
    fixture = {
        "entry": {
            "data": dict(entry.data),
            "options": dict(entry.options),
            "version": entry.version,
        },
        "stores": stores,
        "features": features,
        "expected": {"records": expected, "balances": balances},
        "test_only_device_key": private_key,
        "pin": PIN if "pin" in features else None,
    }
    text = json.dumps(fixture, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    await hass.async_add_executor_job(Path(OUT).write_text, text)
