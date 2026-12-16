"""Tests for calendar events: times, repeat rules, exceptions, expansion, mirrors."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import time
from typing import Any
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr
import pytest

from custom_components.hubbub.domain import Household, Principal, Role, new_ulid
from custom_components.hubbub.domain.agenda import (
    birthdays,
    expand,
    from_rfc_id,
    stable_ulid,
    to_rfc_id,
    validate_rrule,
    validate_tz,
)
from custom_components.hubbub.domain.ids import is_ulid

from .test_household import Clock, delete, put

BERLIN = ZoneInfo("Europe/Berlin")
ADMIN = Principal(Role.ADMIN)
VECTORS = json.loads((Path(__file__).parents[1] / "fixtures" / "rrule_vectors.json").read_text())


def event(**fields: Any) -> dict[str, Any]:
    return {"id": new_ulid(), "deleted": False, "tz": "Europe/Berlin", **fields}


def window(first: str, last: str, tz=BERLIN) -> tuple[datetime, datetime]:
    return (
        datetime.fromisoformat(first).replace(tzinfo=tz),
        datetime.fromisoformat(last).replace(tzinfo=tz),
    )


@pytest.mark.parametrize("case", VECTORS, ids=[c["rrule"] for c in VECTORS])
def test_shared_rrule_vectors(case: dict[str, Any]) -> None:
    """The same vectors run in frontend/test/agenda.test.ts against rrule.js."""
    rule = rrulestr(case["rrule"], dtstart=datetime.fromisoformat(case["dtstart"]))
    found = rule.between(
        datetime.fromisoformat(case["after"]), datetime.fromisoformat(case["before"]), inc=True
    )
    assert [d.isoformat() for d in found] == case["expected"]


def test_weekly_event_keeps_wall_time_across_dst() -> None:
    swim = event(
        summary="Swimming",
        start="2027-03-22T08:00:00",
        end="2027-03-22T09:00:00",
        rrule="FREQ=WEEKLY",
    )
    found = expand([swim], *window("2027-03-20T00:00", "2027-04-07T00:00"), BERLIN)
    assert [o.start.hour for o in found] == [8, 8, 8]
    # the clocks change on 28 March: the UTC time moves, the wall time does not
    assert [o.start.astimezone(UTC).hour for o in found] == [7, 6, 6]
    assert found[0].recurrence_id == "2027-03-22T08:00:00"


def test_exdates_and_changed_occurrences() -> None:
    series = event(
        summary="Piano",
        start="2026-12-15T16:00:00",
        end="2026-12-15T17:00:00",
        rrule="FREQ=WEEKLY",
        exdates=["2026-12-22T16:00:00"],
    )
    moved = event(
        summary="Piano (moved)",
        start="2026-12-30T10:00:00",
        end="2026-12-30T11:00:00",
        recurrence_of=series["id"],
        recurrence_id="2026-12-29T16:00:00",
    )
    found = expand([series, moved], *window("2026-12-14T00:00", "2027-01-08T00:00"), BERLIN)
    assert [(o.event["summary"], o.start.isoformat()) for o in found] == [
        ("Piano", "2026-12-15T16:00:00+01:00"),
        ("Piano (moved)", "2026-12-30T10:00:00+01:00"),
        ("Piano", "2027-01-05T16:00:00+01:00"),
    ]
    assert found[1].recurrence_id == "2026-12-29T16:00:00"


def test_all_day_and_multi_day() -> None:
    trip = event(summary="Trip", start="2026-12-27", end="2026-12-30")  # 27th to 29th
    found = expand([trip], *window("2026-12-29T12:00", "2026-12-29T13:00"), BERLIN)
    assert [(o.start, o.end, o.all_day) for o in found] == [
        (date(2026, 12, 27), date(2026, 12, 30), True)
    ]
    assert expand([trip], *window("2026-12-30T00:00", "2026-12-31T00:00"), BERLIN) == []
    trash = event(summary="Bins", start="2026-12-16", end="2026-12-17", rrule="FREQ=WEEKLY")
    found = expand([trash], *window("2026-12-14T00:00", "2027-01-01T00:00"), BERLIN)
    assert [o.start for o in found] == [date(2026, 12, 16), date(2026, 12, 23), date(2026, 12, 30)]
    assert found[1].recurrence_id == "2026-12-23"


def test_event_in_another_time_zone() -> None:
    call = event(
        summary="Call grandpa",
        start="2026-12-14T09:00:00",
        end="2026-12-14T09:30:00",
        tz="America/New_York",
    )
    [found] = expand([call], *window("2026-12-14T00:00", "2026-12-15T00:00"), BERLIN)
    assert found.start.astimezone(BERLIN).hour == 15


def test_until_in_utc_is_respected() -> None:
    series = event(
        summary="Course",
        start="2026-12-14T18:00:00",
        end="2026-12-14T19:00:00",
        rrule="FREQ=DAILY;UNTIL=20261216T170000Z",  # 18:00 in Berlin on the 16th
    )
    found = expand([series], *window("2026-12-01T00:00", "2027-01-01T00:00"), BERLIN)
    assert len(found) == 3


def test_broken_and_huge_events_do_not_break_expansion() -> None:
    broken = event(summary="Broken", start="nonsense", end="2026-12-14")
    every_day = event(
        summary="Forever",
        start="2000-01-01T07:00:00",
        end="2000-01-01T07:05:00",
        rrule="FREQ=DAILY",
    )
    found = expand([broken, every_day], *window("2026-01-01T00:00", "2036-01-01T00:00"), BERLIN)
    assert 0 < len(found) <= 2000
    assert found[0].start.year == 2026


def test_birthdays() -> None:
    leap = {"id": "x", "name": "Lea", "birthday": "2016-02-29"}
    found = birthdays([leap], *window("2027-01-01T00:00", "2029-01-01T00:00"), BERLIN)
    assert [(d, age) for _, d, age in found] == [(date(2027, 2, 28), 11), (date(2028, 2, 29), 12)]


@pytest.mark.parametrize(
    "rule",
    [
        "FREQ=WEEKLY;BYDAY=MO",
        "FREQ=MONTHLY;BYDAY=-1FR",
        "FREQ=YEARLY;COUNT=10",
        "FREQ=WEEKLY;UNTIL=20271231T225959Z",
        "FREQ=DAILY;UNTIL=20271231",
    ],
)
def test_valid_rules(rule: str) -> None:
    assert validate_rrule(rule) == rule


@pytest.mark.parametrize(
    "rule",
    [
        "",
        "FREQ=SECONDLY",
        "FREQ=HOURLY",
        "RRULE:FREQ=DAILY",
        "DTSTART:20260101T000000\nRRULE:FREQ=DAILY",
        "FREQ=DAILY;BYDAY=XX",
        "FREQ=WEEKLY;INTERVAL=0",
        "BYDAY=MO",
        "FREQ=DAILY;" * 40,
    ],
)
def test_invalid_rules(rule: str) -> None:
    with pytest.raises(ValueError):
        validate_rrule(rule)


@pytest.mark.parametrize("tz", ["../../etc/passwd", "/etc/localtime", "Mars/Olympus", "", "a" * 70])
def test_invalid_time_zones(tz: str) -> None:
    with pytest.raises(ValueError):
        validate_tz(tz)


def test_recurrence_id_formats() -> None:
    assert to_rfc_id("2026-12-14T08:00:00") == "20261214T080000"
    assert to_rfc_id("2026-12-14") == "20261214"
    assert from_rfc_id("20261214T080000") == "2026-12-14T08:00:00"
    assert from_rfc_id("20261214") == "2026-12-14"
    assert from_rfc_id("2026-12-14T08:00") == "2026-12-14T08:00:00"


def test_stable_ulid() -> None:
    assert stable_ulid("a") == stable_ulid("a") != stable_ulid("b")
    assert all(is_ulid(stable_ulid(str(i))) for i in range(200))


# ---------------------------------------------------------------- household


@pytest.fixture
def hh() -> Household:
    return Household(now=Clock(), tz=BERLIN)


def apply(hh: Household, op: dict[str, Any], principal: Principal = ADMIN) -> str:
    [result] = hh.apply([op], principal)
    return result.error or result.status


def test_event_rules(hh: Household) -> None:
    series = new_ulid()
    assert (
        apply(
            hh,
            put(
                "events",
                series,
                summary="Piano",
                start="2026-12-15T16:00",
                end="2026-12-15T17:00",
                rrule="FREQ=WEEKLY",
                exdates=["2026-12-29T16:00", "2026-12-22T16:00:00"],
                reminders=[60, 15, 15],
            ),
        )
        == "applied"
    )
    record = hh.get("events", series)
    assert record is not None
    assert record["start"] == "2026-12-15T16:00:00"  # normalized
    assert record["exdates"] == ["2026-12-22T16:00:00", "2026-12-29T16:00:00"]
    assert record["reminders"] == [15, 60]

    def try_event(**fields: Any) -> str:
        return apply(hh, put("events", new_ulid(), summary="x", **fields))

    assert try_event(start="2026-12-15", end="2026-12-15T10:00") == "invalid:end"
    assert try_event(start="2026-12-15T10:00", end="2026-12-15T09:00") == "invalid:end"
    assert try_event(start="2026-12-15", end="2026-12-15") == "invalid:end"
    assert try_event(start="2026-12-15", end="2026-12-16", tz="Nowhere/Land") == "invalid:tz"
    assert try_event(start="2026-12-15", end="2026-12-16", rrule="FREQ=MINUTELY") == "invalid:rrule"
    assert try_event(start="2026-12-15", end="2026-12-16", reminders=[-5]).startswith(
        "out_of_range"
    )
    # changed occurrences
    assert (
        try_event(start="2026-12-23T10:00", end="2026-12-23T11:00", recurrence_of=series)
        == "required:recurrence_id"
    )
    single = new_ulid()
    apply(hh, put("events", single, summary="Once", start="2026-12-15", end="2026-12-16"))
    assert (
        try_event(
            start="2026-12-23T10:00",
            end="2026-12-23T11:00",
            recurrence_of=single,
            recurrence_id="2026-12-15",
        )
        == "invalid_ref:recurrence_of"
    )
    override = new_ulid()
    op = put(
        "events",
        override,
        summary="Piano (moved)",
        start="2027-01-06T10:00",
        end="2027-01-06T11:00",
        recurrence_of=series,
        recurrence_id="2027-01-05T16:00",
    )
    assert apply(hh, op) == "applied"
    # deleting the series deletes its changed occurrences
    assert apply(hh, delete("events", series)) == "applied"
    assert hh.get("events", override) is None
    # the wall tablet does not edit the calendar
    op = put("events", new_ulid(), summary="x", start="2026-12-15", end="2026-12-16")
    assert apply(hh, op, Principal(Role.DISPLAY)) == "forbidden"


def test_member_removal_cleans_up(hh: Household) -> None:
    member, other = new_ulid(), new_ulid()
    apply(hh, put("members", member, name="Kid", kind="child"))
    apply(hh, put("members", other, name="Mom", kind="adult"))
    event_id, calendar_id = new_ulid(), new_ulid()
    apply(
        hh,
        put(
            "events",
            event_id,
            summary="Football",
            start="2026-12-15",
            end="2026-12-16",
            participants=[member, other],
        ),
    )
    apply(hh, put("external_calendars", calendar_id, entity_id="calendar.school", member_id=member))
    apply(hh, delete("members", member))
    assert hh.get("events", event_id)["participants"] == [other]  # type: ignore[index]
    assert hh.get("external_calendars", calendar_id)["member_id"] is None  # type: ignore[index]


def test_mirror_external(hh: Household) -> None:
    calendar_id = new_ulid()
    apply(hh, put("external_calendars", calendar_id, entity_id="calendar.school"))
    items = [
        {
            "summary": "Parents' evening",
            "start": "2027-01-12T19:00:00+01:00",
            "end": "2027-01-12T21:00:00+01:00",
        },
        {"summary": "Holidays", "start": "2027-02-15", "end": "2027-02-20", "location": None},
    ]
    assert hh.mirror_external(calendar_id, items) is True
    first = {r["id"]: r["seq"] for r in hh.records("external_events")}
    assert len(first) == 2
    # unchanged items cost nothing
    assert hh.mirror_external(calendar_id, items) is False
    assert {r["id"]: r["seq"] for r in hh.records("external_events")} == first
    # changes replace records; removed items are deleted
    items[0] = {**items[0], "summary": "Parents' evening (moved)"}
    assert hh.mirror_external(calendar_id, items[:1]) is True
    assert [r["summary"] for r in hh.records("external_events")] == ["Parents' evening (moved)"]
    # nobody writes mirrored events directly
    op = put("external_events", new_ulid(), calendar_id=calendar_id, start="x", end="y")
    assert apply(hh, op) == "forbidden"
    # removing the calendar removes its events
    apply(hh, delete("external_calendars", calendar_id))
    assert hh.records("external_events") == []
    assert hh.mirror_external(calendar_id, items) is False
    # long texts are cut, not rejected
    other = new_ulid()
    apply(hh, put("external_calendars", other, entity_id="calendar.work"))
    hh.mirror_external(other, [{"summary": "x" * 999, "start": "2027-01-01", "end": "2027-01-02"}])
    assert len(hh.records("external_events")[0]["summary"]) == 255


def test_expand_window_is_half_open() -> None:
    meeting = event(summary="M", start="2026-12-14T10:00:00", end="2026-12-14T11:00:00")
    start, _ = window("2026-12-14T11:00", "2026-12-14T12:00")
    assert expand([meeting], start, start + timedelta(hours=1), BERLIN) == []
    start, _ = window("2026-12-14T09:00", "2026-12-14T10:00")
    assert expand([meeting], start, start + timedelta(hours=1), BERLIN) == []
    reminder = event(summary="R", start="2026-12-14T10:00:00", end="2026-12-14T10:00:00")
    start, _ = window("2026-12-14T10:00", "2026-12-14T11:00")
    assert len(expand([reminder], start, start + timedelta(hours=1), BERLIN)) == 1


POLICY = json.loads((Path(__file__).parents[1] / "fixtures" / "rrule_policy.json").read_text())


@pytest.mark.parametrize("rule", POLICY["accept"])
def test_supported_repeat_rules(rule: str) -> None:
    """The same lists run in frontend/test/agenda.test.ts."""
    assert validate_rrule(rule) == rule


@pytest.mark.parametrize("rule", POLICY["reject"])
def test_unsupported_repeat_rules(rule: str) -> None:
    with pytest.raises(ValueError):
        validate_rrule(rule)


@pytest.mark.parametrize("case", POLICY["series"], ids=[c["rrule"] for c in POLICY["series"]])
def test_old_series_expand_to_the_same_dates(case: dict[str, Any]) -> None:
    """Daily and weekly series skip ahead to the window; the dates must not change."""
    start = datetime.fromisoformat(case["start"])
    series = event(
        summary="x",
        start=case["start"],
        end=(start + timedelta(hours=1)).isoformat(),
        rrule=case["rrule"],
        tz="UTC",
    )
    found = expand([series], *window(case["from"], case["to"], UTC), UTC)
    assert [o.start.replace(tzinfo=None).isoformat() for o in found] == case["expected"]


def test_hostile_series_cost_little() -> None:
    """Rules from the security review, as if saved before they were refused."""
    every_second = (
        "FREQ=DAILY;BYHOUR="
        + ",".join(map(str, range(24)))
        + ";BYMINUTE="
        + ",".join(map(str, range(0, 60, 2)))
        + ";BYSECOND="
        + ",".join(map(str, range(0, 60, 2)))
    )

    def series(summary: str, start: str, rule: str) -> dict[str, Any]:
        end = "2020-01-01T00:00:01" if "T" in start else date.fromisoformat(start) + timedelta(1)
        return event(summary=summary, start=start, end=str(end), rrule=rule)

    stored = [
        series("a", "0001-01-01", "FREQ=DAILY"),
        series("b", "2026-01-01", "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30"),
        series("c", "2026-01-01", "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30"),
        series("d", "2020-01-01T00:00:00", every_second),
        # allowed, but many: they share one budget
        *(series("e", "1900-01-01", "FREQ=DAILY;BYDAY=MO;COUNT=1000") for _ in range(200)),
        *(series("f", "1900-01-01", "FREQ=MONTHLY") for _ in range(200)),
    ]
    begun = time.perf_counter()
    found = expand(stored, *window("2026-12-14T00:00", "2027-12-14T00:00"), BERLIN)
    assert time.perf_counter() - begun < 1.0
    assert not [o for o in found if o.event["summary"] in "abcd"]  # first dates only, long past


def test_repeating_events_start_after_1900() -> None:
    household = Household()
    op = {
        "id": new_ulid(),
        "type": "put",
        "collection": "events",
        "record_id": new_ulid(),
        "fields": {
            "summary": "x",
            "start": "1899-12-31",
            "end": "1900-01-01",
            "rrule": "FREQ=YEARLY",
        },
    }
    [result] = household.apply([op], ADMIN)
    assert result.error == "invalid:start"
    op = {**op, "id": new_ulid(), "fields": {**op["fields"], "rrule": None}}
    [result] = household.apply([op], ADMIN)
    assert result.status == "applied"  # a single event that long ago is harmless
