"""Read iCalendar data (.ics) into the form of Hubbub's own events.

Used for subscribed addresses (Google's private address, a school's calendar)
and for importing a file once. Every VEVENT becomes a record shaped like
Hubbub's events: wall-clock start and end, an IANA time zone, a repeat rule,
exceptions and changed occurrences. Subscriptions are expanded by the same code
and under the same limits as the household's events (domain/agenda.py), so a
feed with a rule that never matches cannot keep Home Assistant busy; a rule
outside Hubbub's grammar shows its first date only.

No Home Assistant imports: this runs in an executor and in unit tests.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta, tzinfo
import re
from typing import Any
from zoneinfo import ZoneInfo

from ical.calendar_stream import IcsCalendarStream
from ical.compat import enable_compat_mode
from ical.event import Event as IcsEvent
from ical.event import EventStatus
from ical.exceptions import CalendarParseError

from .domain import agenda
from .domain.schema import EVENTS

try:  # Windows zone names (Outlook, Exchange); internal to ical, so optional
    from ical.tzif.extended_timezones import EXTENDED_TIMEZONES
except ImportError:  # pragma: no cover
    EXTENDED_TIMEZONES = {}

MAX_EVENTS = 5000  # VEVENTs in one calendar
MAX_IMPORT = 1_000_000  # characters of a file imported once
_ID_PREFIX = "ics\0"


class IcsError(ValueError):
    """The data is not a calendar Hubbub can read; ``code`` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_CALNAME_RE = re.compile(r"^X-WR-CALNAME(?:;[^:\r\n]*)?:(.*)$", re.MULTILINE | re.IGNORECASE)


def calendar_name(text: str) -> str | None:
    """The calendar's own name (X-WR-CALNAME, as Google and Outlook set it)."""
    match = _CALNAME_RE.search(text[:65536].replace("\r\n ", "").replace("\n ", ""))
    if match is None:
        return None
    name = match.group(1).strip()
    for escaped, plain in (("\\,", ","), ("\\;", ";"), ("\\n", " "), ("\\N", " ")):
        name = name.replace(escaped, plain)
    name = name.replace("\\\\", "\\").strip()
    return name[:60] or None


def parse(text: str) -> list[dict[str, Any]]:
    """The events of an .ics text in Hubbub's form.

    Each dict has ``id`` (stable, derived from the UID), ``summary``,
    ``description``, ``location``, ``start``, ``end`` and ``tz``, and where
    they apply ``rrule``, ``exdates``, ``recurrence_of`` and ``recurrence_id``.
    Cancelled events are left out; a cancelled occurrence of a series becomes
    one of its exceptions.
    """
    if "END:VCALENDAR" not in text[-4096:].upper():
        # cut off: reading it would make a subscription lose its later events
        raise IcsError("not_a_calendar")
    try:
        with enable_compat_mode(text) as compat:
            calendar = IcsCalendarStream.calendar_from_ics(compat)
    except (CalendarParseError, ValueError, TypeError) as err:
        raise IcsError("not_a_calendar") from err
    if len(calendar.events) > MAX_EVENTS:
        raise IcsError("too_large")

    series: dict[str, dict[str, Any]] = {}  # uid -> series record
    singles: list[tuple[IcsEvent, dict[str, Any]]] = []
    changed: list[IcsEvent] = []
    used: set[str] = set()

    def unique(key: str) -> str:
        record_id = agenda.stable_ulid(_ID_PREFIX + key)
        while record_id in used:  # the same UID twice
            key += "\0"
            record_id = agenda.stable_ulid(_ID_PREFIX + key)
        used.add(record_id)
        return record_id

    for event in calendar.events:
        if event.recurrence_id:
            changed.append(event)
            continue
        record = _record(event)
        if record is None:
            continue
        record["id"] = unique(event.uid or repr(event.dtstart))
        if event.status == EventStatus.CANCELLED:
            record["cancelled"] = True
        if event.uid and event.uid not in series:
            series[event.uid] = record
        singles.append((event, record))

    for event in changed:
        parent = series.get(event.uid or "")
        record = _record(event)
        if record is None:
            continue
        if parent is None or not parent.get("rrule"):
            # a changed occurrence without its series: an event of its own
            if event.status != EventStatus.CANCELLED:
                record["id"] = unique(f"{event.uid}\0{event.recurrence_id}")
                singles.append((event, record))
            continue
        wall = _recurrence_wall(event.recurrence_id or "", parent)
        if wall is None:
            continue
        if event.status == EventStatus.CANCELLED:
            parent.setdefault("exdates", []).append(wall)
            continue
        record["id"] = unique(f"{event.uid}\0{wall}")
        record["recurrence_of"] = parent["id"]
        record["recurrence_id"] = wall
        singles.append((event, record))

    cancelled = {record["id"] for _event, record in singles if record.get("cancelled")}
    return [
        record
        for _event, record in singles
        if not record.pop("cancelled", False) and record.get("recurrence_of") not in cancelled
    ]


def drafts(text: str) -> dict[str, Any]:
    """The events of an .ics file, ready to become the household's own.

    Every draft passes the checks for ``events`` records, so the client can
    write it unchanged: texts are shortened to the field limits, a repeat rule
    outside Hubbub's grammar is dropped (the first date stays and
    ``rule_dropped`` says so), and changed occurrences follow their series.
    Returns ``{"events": [...], "skipped": n}``. ``id`` is stable per UID;
    the caller sets ``known`` to whether the household has that event
    (``live``), had it (``deleted``: writing that ID again would be ignored)
    or not (None).
    """
    fields = EVENTS.fields
    result: list[dict[str, Any]] = []
    series: dict[str, str] = {}  # id -> start of the series kept with its rule
    skipped = 0
    for event in parse(text):
        draft: dict[str, Any] = {
            "summary": " ".join((event.get("summary") or "").split())[:200] or "-",
            "description": (event.get("description") or "")[:4000] or None,
            "location": " ".join((event.get("location") or "").split())[:200] or None,
            "start": event["start"],
            "end": event["end"],
            "tz": event.get("tz"),
            "rrule": event.get("rrule"),
            "exdates": (event.get("exdates") or [])[: fields["exdates"].max_items] or None,
            "recurrence_of": event.get("recurrence_of"),
            "recurrence_id": event.get("recurrence_id"),
        }
        dropped = False
        if draft["rrule"] and not _rule_kept(draft):
            draft["rrule"] = draft["exdates"] = None
            dropped = True
        parent_start = series.get(draft["recurrence_of"] or "")
        if draft["recurrence_of"] and (
            parent_start is None
            or agenda.is_all_day(draft["recurrence_id"]) != agenda.is_all_day(parent_start)
        ):
            skipped += 1  # its series was left out or lost its rule
            continue
        try:
            clean = {name: fields[name].validate(name, value) for name, value in draft.items()}
        except ValueError:
            skipped += 1
            continue
        if clean["rrule"]:
            series[event["id"]] = clean["start"]
        result.append({"id": event["id"], **clean, "rule_dropped": dropped, "known": None})
    return {"events": result, "skipped": skipped}


def _rule_kept(draft: dict[str, Any]) -> bool:
    try:
        EVENTS.fields["rrule"].validate("rrule", draft["rrule"])
        agenda.check_series(draft["rrule"], draft["start"])
    except ValueError:
        return False
    return True


def occurrences(
    events: Iterable[dict[str, Any]], start: datetime, end: datetime, default_tz: tzinfo
) -> list[dict[str, Any]]:
    """Occurrences in ``[start, end)`` as mirrored items (see Household.mirror_external)."""
    items = []
    for occurrence in agenda.expand(events, start, end, default_tz):
        event = occurrence.event
        items.append(
            {
                "summary": event.get("summary"),
                "description": event.get("description"),
                "location": event.get("location"),
                "start": _iso(occurrence.start),
                "end": _iso(occurrence.end),
            }
        )
    return items


# ------------------------------------------------------------------ mapping


def _record(event: IcsEvent) -> dict[str, Any] | None:
    """One VEVENT as a Hubbub event record (without ``id``), or None if it has no start.

    None too for an event outside Hubbub's years (agenda.in_years).
    """
    try:
        times = _times(event)
    except ArithmeticError, ValueError:
        return None  # 9999-12-31 plus a day
    if times is None:
        return None
    start, end, tz = times
    if not (agenda.in_years(start) and agenda.in_years(end)):
        return None
    record: dict[str, Any] = {
        "summary": (event.summary or "").strip(),
        "description": event.description or None,
        "location": event.location or None,
        "start": start,
        "end": end,
        "tz": tz,
    }
    if event.rrule is not None:
        record["rrule"] = event.rrule.as_rrule_str()
        zone = _zone(tz)
        exdates = [_wall(x, zone, agenda.is_all_day(start)) for x in event.exdate or []]
        if exdates:
            record["exdates"] = exdates
    return record


def _times(event: IcsEvent) -> tuple[str, str, str | None] | None:
    first: date | datetime | None = event.dtstart
    if first is None:
        return None
    last: date | datetime | None = event.end
    if not isinstance(first, datetime):
        end_day = last if isinstance(last, date) and not isinstance(last, datetime) else None
        if end_day is None or end_day <= first:
            end_day = first + timedelta(days=1)
        return first.isoformat(), end_day.isoformat(), None
    tz_name, zone = _zone_of(first)
    if zone is not None:
        first = first.astimezone(zone)
        last = last.astimezone(zone) if isinstance(last, datetime) and last.tzinfo else last
    wall_start = first.replace(tzinfo=None)
    wall_end = last.replace(tzinfo=None) if isinstance(last, datetime) else wall_start
    wall_end = max(wall_end, wall_start)
    return agenda.format_when(wall_start), agenda.format_when(wall_end), tz_name


def _zone_of(value: datetime) -> tuple[str | None, tzinfo | None]:
    """The IANA name for a datetime's zone; None for floating times (the household's).

    Zones the file defines under another name are looked up in the Windows
    table; anything else keeps its instant in UTC.
    """
    tz = value.tzinfo
    if tz is None:
        return None, None
    if tz is UTC:
        return "UTC", UTC
    key = tz.key if isinstance(tz, ZoneInfo) else str(tz)
    key = EXTENDED_TIMEZONES.get(key, key)
    try:
        agenda.validate_tz(key)
    except ValueError:
        return "UTC", UTC
    return key, ZoneInfo(key)


def _zone(tz_name: str | None) -> tzinfo | None:
    return ZoneInfo(tz_name) if tz_name else None


def _wall(value: date | datetime, zone: tzinfo | None, all_day: bool) -> str:
    """An exception date as stored: a date, or wall time in the event's zone."""
    if isinstance(value, datetime):
        if value.tzinfo is not None and zone is not None:
            value = value.astimezone(zone)
        return value.date().isoformat() if all_day else agenda.format_when(value)
    return value.isoformat()


def _recurrence_wall(value: str, parent: dict[str, Any]) -> str | None:
    """A RECURRENCE-ID as the wall time of the occurrence it replaces."""
    try:
        wall = agenda.from_rfc_id(value)
    except ValueError:
        return None
    if value.endswith("Z") and parent.get("tz") and not agenda.is_all_day(wall):
        instant = datetime.fromisoformat(wall).replace(tzinfo=UTC)
        wall = agenda.format_when(instant.astimezone(ZoneInfo(parent["tz"])))
    if agenda.is_all_day(parent["start"]) and not agenda.is_all_day(wall):
        wall = wall[:10]
    return wall


def _iso(value: date | datetime) -> str:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return value.isoformat()
