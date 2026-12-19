"""Calendar entities, editing through Home Assistant, and mirrored HA calendars."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import DATA_COMPONENT, CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
)

from custom_components.hubbub.domain import SYSTEM, new_ulid
from custom_components.hubbub.domain import household as household_module

from .test_gateway import Admin, put

FAMILY = "calendar.hubbub_family"


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    await hass.config.async_update(time_zone="Europe/Berlin")
    return Admin(await hass_ws_client(hass))


async def get_events(hass: HomeAssistant, entity_id: str, start: str, end: str) -> list[dict]:
    response = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": entity_id, "start_date_time": start, "end_date_time": end},
        blocking=True,
        return_response=True,
    )
    return response[entity_id]["events"]


def anna(entry) -> str:
    return next(m["id"] for m in entry.runtime_data.household.records("members"))


async def test_calendar_entities_and_birthdays(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    member = anna(setup_hubbub)
    household.apply([put("members", member, birthday="1990-12-20")], SYSTEM)
    household.apply(
        [
            put(
                "events",
                new_ulid(),
                summary="Dentist",
                start="2026-12-18T10:00",
                end="2026-12-18T11:00",
                tz="Europe/Berlin",
                participants=[member],
            ),
            put(
                "events", new_ulid(), summary="Family dinner", start="2026-12-19", end="2026-12-20"
            ),
        ],
        SYSTEM,
    )
    await hass.async_block_till_done()
    assert hass.states.get(FAMILY) is not None
    family = await get_events(
        hass, FAMILY, "2026-12-14T00:00:00+01:00", "2026-12-25T00:00:00+01:00"
    )
    assert [e["summary"] for e in family] == ["Dentist", "Family dinner", "🎂 Anna (36)"]
    assert family[0]["start"] == "2026-12-18T10:00:00+01:00"
    mine = await get_events(
        hass, "calendar.hubbub_anna", "2026-12-14T00:00:00+01:00", "2026-12-25T00:00:00+01:00"
    )
    assert [e["summary"] for e in mine] == ["Dentist", "🎂 Anna (36)"]


async def test_editing_series_from_home_assistant(
    hass: HomeAssistant, setup_hubbub, ws, hass_ws_client
) -> None:
    """HA's calendar UI: create a series, delete one, move one, change the future."""
    household = setup_hubbub.runtime_data.household
    await hass.services.async_call(
        "calendar",
        "create_event",
        {
            "entity_id": FAMILY,
            "summary": "Piano",
            "start_date_time": "2026-12-15T16:00:00+01:00",
            "end_date_time": "2026-12-15T17:00:00+01:00",
        },
        blocking=True,
    )
    [series] = household.records("events")
    assert (series["start"], series["tz"]) == ("2026-12-15T16:00:00", "Europe/Berlin")
    client = await hass_ws_client(hass)

    async def call(type_: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": type_, "entity_id": FAMILY, **data})
        msg = await client.receive_json()
        assert msg["success"], msg
        return msg

    await call(
        "calendar/event/update",
        uid=series["id"],
        event={
            "summary": "Piano",
            "dtstart": "2026-12-15T16:00:00+01:00",
            "dtend": "2026-12-15T17:00:00+01:00",
            "rrule": "FREQ=WEEKLY",
        },
    )
    # skip the 22nd, move the 29th, end the series after 12 January
    await call("calendar/event/delete", uid=series["id"], recurrence_id="20261222T160000")
    await call(
        "calendar/event/update",
        uid=series["id"],
        recurrence_id="20261229T160000",
        event={
            "summary": "Piano (moved)",
            "dtstart": "2026-12-30T10:00:00+01:00",
            "dtend": "2026-12-30T11:00:00+01:00",
        },
    )
    await call(
        "calendar/event/delete",
        uid=series["id"],
        recurrence_id="20270119T160000",
        recurrence_range="THISANDFUTURE",
    )
    events = await get_events(
        hass, FAMILY, "2026-12-14T00:00:00+01:00", "2027-03-01T00:00:00+01:00"
    )
    assert [(e["summary"], e["start"][:10]) for e in events] == [
        ("Piano", "2026-12-15"),
        ("Piano (moved)", "2026-12-30"),
        ("Piano", "2027-01-05"),
        ("Piano", "2027-01-12"),
    ]

    # change this and the following ones: a new series from 5 January
    await call(
        "calendar/event/update",
        uid=series["id"],
        recurrence_id="20270105T160000",
        recurrence_range="THISANDFUTURE",
        event={
            "summary": "Piano with Ms. Lee",
            "dtstart": "2027-01-05T17:00:00+01:00",
            "dtend": "2027-01-05T18:00:00+01:00",
            "rrule": "FREQ=WEEKLY;COUNT=2",
        },
    )
    events = await get_events(
        hass, FAMILY, "2026-12-14T00:00:00+01:00", "2027-03-01T00:00:00+01:00"
    )
    assert [(e["summary"], e["start"][:16]) for e in events] == [
        ("Piano", "2026-12-15T16:00"),
        ("Piano (moved)", "2026-12-30T10:00"),
        ("Piano with Ms. Lee", "2027-01-05T17:00"),
        ("Piano with Ms. Lee", "2027-01-12T17:00"),
    ]
    # deleting the whole series also removes its moved occurrence
    await call("calendar/event/delete", uid=series["id"])
    events = await get_events(
        hass, FAMILY, "2026-12-14T00:00:00+01:00", "2027-01-01T00:00:00+01:00"
    )
    assert events == []

    # birthdays are not editable here
    await client.send_json_auto_id(
        {
            "type": "calendar/event/delete",
            "entity_id": FAMILY,
            "uid": f"birthday-{anna(setup_hubbub)}",
        }
    )
    assert not (await client.receive_json())["success"]


class SchoolCalendar(CalendarEntity):
    """A stand-in for any calendar integration (Google, CalDAV, local...)."""

    _attr_name = "School"
    _attr_unique_id = "school"

    def __init__(self) -> None:
        self.events: list[CalendarEvent] = []

    @property
    def event(self) -> CalendarEvent | None:
        return self.events[0] if self.events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return [e for e in self.events if e.start_datetime_local < end_date]


@pytest.fixture
async def school(hass: HomeAssistant) -> SchoolCalendar:
    assert await async_setup_component(hass, "calendar", {})
    entity = SchoolCalendar()
    await hass.data[DATA_COMPONENT].async_add_entities([entity])
    await hass.async_block_till_done()
    assert hass.states.get("calendar.school") is not None
    return entity


async def test_external_calendar_is_mirrored(
    hass: HomeAssistant, setup_hubbub, ws, school: SchoolCalendar, freezer: FrozenDateTimeFactory
) -> None:
    """Roadmap 0.4: an external calendar appears next to Hubbub's own events."""
    household = setup_hubbub.runtime_data.household
    today = dt_util.now().date()
    school.events = [
        CalendarEvent(
            start=dt_util.start_of_local_day(today) + timedelta(days=3, hours=19),
            end=dt_util.start_of_local_day(today) + timedelta(days=3, hours=21),
            summary="Parents' evening",
            location="Hall",
        ),
        CalendarEvent(
            start=today + timedelta(days=10), end=today + timedelta(days=15), summary="Holidays"
        ),
    ]
    calendar_id = new_ulid()
    result = await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[put("external_calendars", calendar_id, entity_id="calendar.school", color="#44af69")],
    )
    assert result["results"][0]["status"] == "applied"
    freezer.tick(timedelta(seconds=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mirrored = sorted(household.records("external_events"), key=lambda r: r["start"])
    assert [(r["summary"], r["location"]) for r in mirrored] == [
        ("Parents' evening", "Hall"),
        ("Holidays", None),
    ]
    assert mirrored[1]["start"] == (today + timedelta(days=10)).isoformat()

    # changes in the source show up after the next refresh
    school.events = school.events[1:]
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [r["summary"] for r in household.records("external_events")] == ["Holidays"]

    # an event after the next one changes no state, but the entity still tells
    school.events.append(
        CalendarEvent(
            start=today + timedelta(days=40), end=today + timedelta(days=41), summary="Sports day"
        )
    )
    state_before = hass.states.get("calendar.school").last_updated
    school.async_write_ha_state()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("calendar.school").last_updated == state_before
    for _ in range(2):  # HA's 1 s cooldown, then ours
        freezer.tick(timedelta(seconds=3))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert sorted(r["summary"] for r in household.records("external_events")) == [
        "Holidays",
        "Sports day",
    ]
    school.events.pop()

    # a calendar that disappears keeps its last copy
    await school.async_remove()
    await hass.async_block_till_done()
    setup_hubbub.runtime_data.mirror.schedule(0)
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [r["summary"] for r in household.records("external_events")] == [
        "Holidays",
        "Sports day",
    ]

    # unselecting it removes the copy
    await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[
            {
                "id": new_ulid(),
                "type": "delete",
                "collection": "external_calendars",
                "record_id": calendar_id,
            }
        ],
    )
    assert household.records("external_events") == []


async def test_hubbub_calendars_are_never_mirrored(
    hass: HomeAssistant, setup_hubbub, ws, freezer: FrozenDateTimeFactory
) -> None:
    household = setup_hubbub.runtime_data.household
    household.apply(
        [put("events", new_ulid(), summary="Own", start="2026-12-15", end="2026-12-16")], SYSTEM
    )
    await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[put("external_calendars", new_ulid(), entity_id=FAMILY)],
    )
    freezer.tick(timedelta(seconds=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert household.records("external_events") == []


async def test_open_tasks_roll_over_at_midnight(
    hass: HomeAssistant, setup_hubbub, ws, freezer: FrozenDateTimeFactory
) -> None:
    """Regression: the midnight refresh runs on the event loop."""
    freezer.move_to(datetime(2026, 12, 14, 23, 59, 50, tzinfo=dt_util.get_default_time_zone()))
    # set up again so the midnight timer is scheduled from this time
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    household = setup_hubbub.runtime_data.household
    member = anna(setup_hubbub)
    household.apply(
        [put("tasks", new_ulid(), title="Bins", assignees=[member], due="2026-12-15")], SYSTEM
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_anna_open_tasks").state == "0"
    freezer.tick(timedelta(seconds=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_anna_open_tasks").state == "1"


async def test_calendar_actions_keep_the_record_limit(
    hass: HomeAssistant, setup_hubbub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any Home Assistant user may call calendar actions (security review 2, G8)."""
    household = setup_hubbub.runtime_data.household
    monkeypatch.setattr(household_module, "MAX_RECORDS", 3)
    event = {
        "entity_id": FAMILY,
        "summary": "Spam",
        "start_date_time": "2026-12-15T16:00:00+01:00",
        "end_date_time": "2026-12-15T17:00:00+01:00",
    }
    for _ in range(3):
        await hass.services.async_call("calendar", "create_event", event, blocking=True)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("calendar", "create_event", event, blocking=True)
    assert len(household.records("events")) == 3
