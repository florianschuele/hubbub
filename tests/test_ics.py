"""Reading .ics data into Hubbub's event form (custom_components/hubbub/ics.py)."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hubbub import ics

BERLIN = ZoneInfo("Europe/Berlin")

OUTLOOK_ZONE = """BEGIN:VTIMEZONE
TZID:W. Europe Standard Time
BEGIN:STANDARD
DTSTART:16010101T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=10
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE"""


def calendar(*events: str, extra: str = "") -> str:
    body = "\n".join(
        f"BEGIN:VEVENT\nDTSTAMP:20261201T000000Z\n{e.strip()}\nEND:VEVENT" for e in events
    )
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//EN\n{extra}\n{body}\nEND:VCALENDAR\n"


FOOTBALL = """UID:football@school
DTSTART;TZID=Europe/Berlin:20261207T170000
DTEND;TZID=Europe/Berlin:20261207T180000
RRULE:FREQ=WEEKLY;WKST=SU;BYDAY=MO;UNTIL=20270301T160000Z
EXDATE;TZID=Europe/Berlin:20261228T170000
SUMMARY:Football
LOCATION:Field"""

MOVED = """UID:football@school
RECURRENCE-ID;TZID=Europe/Berlin:20261214T170000
DTSTART;TZID=Europe/Berlin:20261215T170000
DTEND;TZID=Europe/Berlin:20261215T180000
SUMMARY:Football (Tuesday)"""


def by_summary(records: list[dict]) -> dict[str, dict]:
    return {r["summary"]: r for r in records}


def test_series_exceptions_and_changed_occurrences() -> None:
    records = by_summary(ics.parse(calendar(FOOTBALL, MOVED)))
    series = records["Football"]
    assert series["start"] == "2026-12-07T17:00:00"
    assert series["end"] == "2026-12-07T18:00:00"
    assert series["tz"] == "Europe/Berlin"
    assert "BYDAY=MO" in series["rrule"]
    assert series["exdates"] == ["2026-12-28T17:00:00"]
    assert series["location"] == "Field"
    moved = records["Football (Tuesday)"]
    assert moved["recurrence_of"] == series["id"]
    assert moved["recurrence_id"] == "2026-12-14T17:00:00"
    # IDs come from the UID, so a refresh keeps them
    assert ics.parse(calendar(FOOTBALL, MOVED))[0]["id"] == series["id"]


def test_occurrences_follow_hubbubs_expansion() -> None:
    events = ics.parse(calendar(FOOTBALL, MOVED))
    start = datetime(2026, 12, 1, tzinfo=BERLIN)
    items = ics.occurrences(events, start, start + timedelta(days=35), BERLIN)
    assert [(i["summary"], i["start"]) for i in items] == [
        ("Football", "2026-12-07T17:00:00+01:00"),
        ("Football (Tuesday)", "2026-12-15T17:00:00+01:00"),  # instead of the 14th
        ("Football", "2026-12-21T17:00:00+01:00"),
        # the 28th is an exception
        ("Football", "2027-01-04T17:00:00+01:00"),
    ]


def test_zones_floating_times_and_durations() -> None:
    records = by_summary(
        ics.parse(
            calendar(
                """UID:outlook
DTSTART;TZID=W. Europe Standard Time:20260720T100000
DTEND;TZID=W. Europe Standard Time:20260720T110000
SUMMARY:Outlook""",
                """UID:utc
DTSTART:20261222T080000Z
DURATION:PT90M
SUMMARY:UTC""",
                """UID:floating
DTSTART:20261222T080000
DTEND:20261222T090000
SUMMARY:Floating""",
                """UID:day
DTSTART;VALUE=DATE:20261224
SUMMARY:Day""",
                extra=OUTLOOK_ZONE,
            )
        )
    )
    # Outlook's zone names are mapped, so a repeating event keeps its wall time over DST
    assert (records["Outlook"]["tz"], records["Outlook"]["start"]) == (
        "Europe/Berlin",
        "2026-07-20T10:00:00",
    )
    assert (records["UTC"]["tz"], records["UTC"]["end"]) == ("UTC", "2026-12-22T09:30:00")
    assert records["Floating"]["tz"] is None  # the household's zone
    # an all-day event without DTEND lasts one day (end exclusive)
    assert (records["Day"]["start"], records["Day"]["end"]) == ("2026-12-24", "2026-12-25")


def test_cancelled_events_and_occurrences() -> None:
    cancelled_occurrence = """UID:football@school
RECURRENCE-ID;TZID=Europe/Berlin:20261221T170000
DTSTART;TZID=Europe/Berlin:20261221T170000
DTEND;TZID=Europe/Berlin:20261221T180000
STATUS:CANCELLED
SUMMARY:Football"""
    gone = """UID:gone
DTSTART;VALUE=DATE:20261224
SUMMARY:Gone
STATUS:CANCELLED"""
    records = ics.parse(calendar(FOOTBALL, cancelled_occurrence, gone))
    assert [r["summary"] for r in records] == ["Football"]
    assert records[0]["exdates"] == ["2026-12-28T17:00:00", "2026-12-21T17:00:00"]


def test_rules_outside_the_grammar_show_their_first_date() -> None:
    every_second = """UID:busy
DTSTART:20260101T000000Z
DTEND:20260101T000001Z
RRULE:FREQ=SECONDLY
SUMMARY:Busy"""
    never = """UID:never
DTSTART;VALUE=DATE:19000101
RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30
SUMMARY:Never"""
    events = ics.parse(calendar(every_second, never))
    start = datetime(2025, 12, 1, tzinfo=BERLIN)
    items = ics.occurrences(events, start, start + timedelta(days=60), BERLIN)
    assert [i["summary"] for i in items] == ["Busy"]


@pytest.mark.parametrize(
    "text", ["<html><body>Sign in</body></html>", "BEGIN:VCALENDAR\nBEGIN:VEVENT\n"]
)
def test_not_a_calendar(text: str) -> None:
    with pytest.raises(ics.IcsError, match="not_a_calendar"):
        ics.parse(text)


def test_too_many_events(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ics, "MAX_EVENTS", 2)
    events = [f"UID:{n}\nDTSTART;VALUE=DATE:20261224\nSUMMARY:{n}" for n in range(3)]
    with pytest.raises(ics.IcsError, match="too_large"):
        ics.parse(calendar(*events))


def test_calendar_name() -> None:
    header = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
    assert ics.calendar_name(header + "X-WR-CALNAME:Schule\\, AG\r\n") == "Schule, AG"
    # folded onto the next line, with a parameter
    folded = header + "X-WR-CALNAME;VALUE=TEXT:Familie Schü\r\n le\r\n"
    assert ics.calendar_name(folded) == "Familie Schüle"
    assert ics.calendar_name(header + "X-WR-CALNAME:\r\n") is None
    assert ics.calendar_name(header) is None
    assert ics.calendar_name(header + "X-WR-CALNAME:" + "x" * 200 + "\r\n") == "x" * 60


def test_drafts_for_importing() -> None:
    hourly = """UID:pills
DTSTART;TZID=Europe/Berlin:20261207T080000
DTEND;TZID=Europe/Berlin:20261207T081000
RRULE:FREQ=HOURLY;COUNT=3
SUMMARY:Pills"""
    hourly_moved = """UID:pills
RECURRENCE-ID;TZID=Europe/Berlin:20261207T090000
DTSTART;TZID=Europe/Berlin:20261207T091500
DTEND;TZID=Europe/Berlin:20261207T092500
SUMMARY:Pills later"""
    long = f"""UID:long
DTSTART;VALUE=DATE:20261224
SUMMARY:{"Christmas " * 40}
DESCRIPTION:{"x" * 5000}"""
    untitled = """UID:untitled
DTSTART:20261210T120000Z
DTEND:20261210T130000Z"""
    result = ics.drafts(calendar(FOOTBALL, MOVED, hourly, hourly_moved, long, untitled))
    events = by_summary(result["events"])
    football, moved = events["Football"], events["Football (Tuesday)"]
    assert (football["rrule"], football["rule_dropped"]) == (
        "FREQ=WEEKLY;UNTIL=20270301T160000Z;BYDAY=MO;WKST=SU",
        False,
    )
    assert (moved["recurrence_of"], moved["recurrence_id"]) == (
        football["id"],
        "2026-12-14T17:00:00",
    )
    # an hourly rule is not Hubbub's: the first one stays, the changed one has no series
    pills = events["Pills"]
    assert (pills["rrule"], pills["rule_dropped"], pills["start"]) == (
        None,
        True,
        "2026-12-07T08:00:00",
    )
    assert "Pills later" not in events
    assert result["skipped"] == 1
    # cut to the field limits
    [christmas] = [e for e in result["events"] if e["summary"].startswith("Christmas")]
    assert 190 < len(christmas["summary"]) <= 200
    assert len(christmas["description"]) == 4000
    assert (christmas["start"], christmas["end"]) == ("2026-12-24", "2026-12-25")
    assert events["-"]["start"] == "2026-12-10T12:00:00"
    # importing the same file again gives the same IDs
    assert [e["id"] for e in ics.drafts(calendar(FOOTBALL, MOVED))["events"]] == [
        football["id"],
        moved["id"],
    ]


def test_events_at_the_edges_of_time_are_left_out() -> None:
    """A subscribed calendar with year 9999 or an endless rule (security review 2, G2/G4)."""
    last_day = """UID:last
DTSTART;VALUE=DATE:99991231
SUMMARY:Last day"""
    forever = """UID:forever
DTSTART:20261215T080000Z
DTEND:99991231T235959Z
SUMMARY:Forever"""
    odd_years = """UID:odd
DTSTART;VALUE=DATE:20250101
RRULE:FREQ=YEARLY;INTERVAL=2;BYMONTH=2;BYMONTHDAY=29
SUMMARY:Never on a leap day"""
    events = ics.parse(calendar(FOOTBALL, last_day, forever, odd_years))
    assert sorted(e["summary"] for e in events) == ["Football", "Never on a leap day"]
    start = datetime(2026, 12, 14, tzinfo=BERLIN)
    items = ics.occurrences(events, start, start + timedelta(days=7), BERLIN)
    assert [i["summary"] for i in items] == ["Football"]
