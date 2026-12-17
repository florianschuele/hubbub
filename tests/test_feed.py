"""The family calendar as an .ics feed (custom_components/hubbub/feed.py)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ical.calendar_stream import IcsCalendarStream

from custom_components.hubbub import feed, ics
from custom_components.hubbub.domain import agenda

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
MIA, ANNA = "01KMIA00000000000000000000", "01KANNA0000000000000000000"
MEMBERS = [
    {"id": MIA, "name": "Mia", "birthday": "2016-02-29"},
    {"id": ANNA, "name": "Anna", "birthday": "1990-12-17"},
]


def event(record_id: str, summary: str, start: str, end: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": record_id,
        "summary": summary,
        "start": start,
        "end": end,
        "updated_at": "2026-12-01T10:00:00.000Z",
        **extra,
    }


FOOTBALL = event(
    "01KFOOTBALL000000000000000",
    "Football",
    "2026-12-07T17:00:00",
    "2026-12-07T18:00:00",
    tz="Europe/Berlin",
    rrule="FREQ=WEEKLY;BYDAY=MO;UNTIL=20270301T170000",  # Hubbub's wall-time UNTIL
    exdates=["2026-12-28T17:00:00"],
    participants=[MIA],
)
MOVED = event(
    "01KMOVED000000000000000000",
    "Football on Tuesday",
    "2026-12-15T17:00:00",
    "2026-12-15T18:00:00",
    tz="Europe/Berlin",
    recurrence_of=FOOTBALL["id"],
    recurrence_id="2026-12-14T17:00:00",
    participants=[MIA],
)
TAKEN_BY_ANNA = event(
    "01KANNATAKES00000000000000",
    "Football (Anna drives)",
    "2027-01-11T17:00:00",
    "2027-01-11T18:00:00",
    tz="Europe/Berlin",
    recurrence_of=FOOTBALL["id"],
    recurrence_id="2027-01-11T17:00:00",
    participants=[ANNA],
)
HOLIDAY = event(
    "01KHOLIDAY0000000000000000",
    "Weihnachten bei Oma, mit Essen; danach Spiele",
    "2026-12-24",
    "2026-12-27",
    description="Mitbringen:\nGeschenke " + "ä" * 100,
)
DENTIST = event(
    "01KDENTIST0000000000000000",
    "Dentist",
    "2026-12-16T09:00:00",
    "2026-12-16T10:00:00",
    participants=[ANNA],
)
LONG_AGO = event("01KLONGAGO0000000000000000", "Long ago", "2026-01-05", "2026-01-06")
EVENTS = [FOOTBALL, MOVED, TAKEN_BY_ANNA, HOLIDAY, DENTIST, LONG_AGO]


def build(member_id: str = MIA, scope: str = "mine", events: list[dict] = EVENTS) -> str:
    return feed.build(
        events,
        MEMBERS,
        member_id=member_id,
        scope=scope,
        tz_name="Europe/Berlin",
        name="Familie Schüle",
        now=NOW,
    )


def starts(text: str, start: datetime, end: datetime) -> list[tuple[str, datetime]]:
    """What a calendar app shows: the feed expanded by an independent reader."""
    calendar = IcsCalendarStream.calendar_from_ics(text)
    return [
        (e.summary or "", e.dtstart)
        for e in calendar.timeline_tz(BERLIN).included(start.date(), end.date())
        if isinstance(e.dtstart, datetime)
    ]


def test_a_calendar_app_shows_what_hubbub_shows() -> None:
    text = build()
    window = (datetime(2026, 12, 1, tzinfo=BERLIN), datetime(2027, 3, 15, tzinfo=BERLIN))
    hubbub = [
        (o.event["summary"], o.start)
        for o in agenda.expand([FOOTBALL, MOVED, TAKEN_BY_ANNA], *window, BERLIN)
        if MIA in (o.event.get("participants") or [])
    ]
    shown = [(s, d) for s, d in starts(text, *window) if s.startswith("Football")]
    assert [(s, d.astimezone(BERLIN)) for s, d in shown] == [
        (s, (d if d.tzinfo else d.replace(tzinfo=BERLIN)).astimezone(BERLIN)) for s, d in hubbub
    ]
    # the series ends with the Monday of UNTIL; the skipped and moved dates are not there
    days = [d.astimezone(BERLIN).date().isoformat() for _s, d in shown]
    assert days[-1] == "2027-03-01"
    assert "2026-12-28" not in days and "2026-12-14" not in days and "2026-12-15" in days
    assert "2027-01-11" not in days  # Anna takes that one


def test_rfc_forms() -> None:
    text = build()
    assert text.endswith("END:VCALENDAR\r\n")
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    unfolded = text.replace("\r\n ", "")
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20270301T160000Z" in unfolded
    assert "EXDATE;TZID=Europe/Berlin:20261228T170000" in unfolded
    assert "EXDATE;TZID=Europe/Berlin:20270111T170000" in unfolded  # moved to Anna
    assert "RECURRENCE-ID;TZID=Europe/Berlin:20261214T170000" in unfolded
    assert "DTSTART;VALUE=DATE:20261224" in unfolded
    assert "SUMMARY:Weihnachten bei Oma\\, mit Essen\\; danach Spiele" in unfolded
    assert "DESCRIPTION:Mitbringen:\\nGeschenke " in unfolded
    assert unfolded.count("BEGIN:VTIMEZONE") == 1
    assert "X-WR-CALNAME:Familie Schüle" in unfolded
    # a birthday on 29 February is on the 28th in other years, as in Hubbub
    assert "RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" in unfolded


def test_whose_events() -> None:
    def summaries(text: str) -> set[str]:
        return {r["summary"] for r in ics.parse(text)}

    mine = summaries(build(MIA, "mine"))
    assert "Dentist" not in mine and "Football (Anna drives)" not in mine
    assert {"Football", "Football on Tuesday", "🎂 Mia", "🎂 Anna"} <= mine
    assert any(s.startswith("Weihnachten") for s in mine)  # for everyone
    anna = summaries(build(ANNA, "mine"))
    assert "Dentist" in anna and "Football" not in anna
    # Anna's one occurrence of Mia's series stands on its own in her feed
    assert "Football (Anna drives)" in anna
    family = summaries(build(MIA, "family"))
    assert {"Dentist (Anna)", "Football (Mia)", "Football (Anna drives) (Anna)"} <= family
    assert "Long ago" not in family


def test_rules_and_untils() -> None:
    weekly_all_day = event(
        "01KALLDAY0000000000000000A",
        "Bins",
        "2026-12-07",
        "2026-12-08",
        rrule="FREQ=WEEKLY;UNTIL=20270104T000000Z",
    )
    floating_until_date = event(
        "01KFLOAT00000000000000000A",
        "Choir",
        "2026-12-07T19:00:00",
        "2026-12-07T20:00:00",
        rrule="FREQ=WEEKLY;UNTIL=20261221",
    )
    hourly = event(
        "01KHOURLY0000000000000000A",
        "Pills",
        "2026-12-07T08:00:00",
        "2026-12-07T08:10:00",
        rrule="FREQ=HOURLY;COUNT=3",
    )
    text = build(events=[weekly_all_day, floating_until_date, hourly]).replace("\r\n ", "")
    assert "RRULE:FREQ=WEEKLY;UNTIL=20270104\r\n" in text  # a date for an all-day series
    # a date: that day's midnight in Berlin, so the 21st itself is not included
    assert "RRULE:FREQ=WEEKLY;UNTIL=20261220T230000Z" in text
    assert "FREQ=HOURLY" not in text  # Hubbub shows its first date only
    assert "SUMMARY:Pills" in text
    window = (datetime(2026, 12, 1, tzinfo=BERLIN), datetime(2027, 1, 31, tzinfo=BERLIN))
    hubbub = [o.start for o in agenda.expand([floating_until_date], *window, BERLIN)]
    shown = [d for s, d in starts(text, *window) if s == "Choir"]
    assert len(shown) == len(hubbub) == 2
