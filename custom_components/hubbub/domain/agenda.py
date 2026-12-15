"""Calendar events: times, repeat rules (RFC 5545), and expansion into occurrences.

Times are stored the way people think about them: as *wall time* plus a time
zone. A timed event has ``start``/``end`` like ``2026-12-14T08:00:00`` and a
``tz`` like ``Europe/Berlin``; an all-day event has plain dates, with ``end``
exclusive as in iCalendar (a one-day event on the 14th ends on the 15th).
Repeating events are expanded in wall time and only then placed in their time
zone, so "every Monday at 08:00" stays at 08:00 across daylight-saving changes
(RFC 5545, section 3.3.10).

Exceptions work as in iCalendar: ``exdates`` removes single occurrences, and a
changed occurrence is its own event with ``recurrence_of`` (the series) and
``recurrence_id`` (the start it replaces).

The expansion uses python-dateutil, the reference RRULE implementation; the app
uses rrule.js, a port of it, so both sides agree on the dates.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
import hashlib
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrule, rrulestr

MAX_OCCURRENCES_PER_EVENT = 2000
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")
_TZ_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}$")
_UNTIL_UTC_RE = re.compile(r"UNTIL=(\d{8}T\d{6})Z")
_ALLOWED_FREQ = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


# ------------------------------------------------------------------ values


def parse_when(value: str) -> date | datetime:
    """Parse a stored time: a date, or a naive wall-clock datetime."""
    if _DATE_RE.fullmatch(value):
        return date.fromisoformat(value)
    if _DATETIME_RE.fullmatch(value):
        return datetime.fromisoformat(value)
    raise ValueError("invalid time")


def format_when(value: date | datetime) -> str:
    """Format a date or a naive datetime the way it is stored."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0).isoformat(timespec="seconds")
    return value.isoformat()


def normalize_when(value: str) -> str:
    """Validate a stored time and bring datetimes to seconds precision."""
    return format_when(parse_when(value))


def is_all_day(value: str) -> bool:
    """Whether a stored time is a plain date."""
    return _DATE_RE.fullmatch(value) is not None


def validate_tz(value: str) -> str:
    """Validate an IANA time zone name."""
    if not _TZ_RE.fullmatch(value):
        raise ValueError("invalid time zone")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise ValueError("invalid time zone") from err
    return value


def _rule_text(text: str, tz: tzinfo | None) -> str:
    """Make UNTIL fit a floating DTSTART: a UTC UNTIL becomes wall time."""

    def local(match: re.Match[str]) -> str:
        until = datetime.strptime(match.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
        wall = until.astimezone(tz or UTC).replace(tzinfo=None)
        return f"UNTIL={wall:%Y%m%dT%H%M%S}"

    return _UNTIL_UTC_RE.sub(local, text)


def validate_rrule(text: str) -> str:
    """Validate an RRULE value (without the ``RRULE:`` prefix or a DTSTART)."""
    if not text or len(text) > 300 or any(c in text for c in ":\r\n"):
        raise ValueError("invalid rule")
    parts = dict(part.partition("=")[::2] for part in text.split(";"))
    if parts.get("FREQ") not in _ALLOWED_FREQ:
        raise ValueError("unsupported frequency")
    for key, limit in (("INTERVAL", 1000), ("COUNT", 10_000)):
        if key in parts and not (parts[key].isdigit() and 1 <= int(parts[key]) <= limit):
            raise ValueError("invalid rule")
    try:
        rrulestr(_rule_text(text, UTC), dtstart=datetime(2000, 1, 1))
    except (ValueError, TypeError) as err:
        raise ValueError("invalid rule") from err
    return text


def to_rfc_id(wall: str) -> str:
    """``2026-12-14T08:00:00`` → ``20261214T080000`` (iCalendar RECURRENCE-ID)."""
    return wall.replace("-", "").replace(":", "")


def from_rfc_id(value: str) -> str:
    """Accept a RECURRENCE-ID in basic (iCalendar) or extended (stored) form."""
    if re.fullmatch(r"\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    if re.fullmatch(r"\d{8}T\d{6}Z?", value):
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").isoformat()
    return normalize_when(value)


def stable_ulid(key: str) -> str:
    """A ULID-shaped ID derived from ``key`` (for mirrored records)."""
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:16])
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


# -------------------------------------------------------------- expansion


@dataclass(frozen=True)
class Occurrence:
    """One concrete occurrence of an event."""

    event: Mapping[str, Any]
    start: date | datetime  # a date, or an aware datetime
    end: date | datetime
    # Wall-time start of this occurrence in its series (None for single events).
    recurrence_id: str | None

    @property
    def all_day(self) -> bool:
        """Whether the occurrence is all-day."""
        return not isinstance(self.start, datetime)

    def sort_key(self, tz: tzinfo) -> datetime:
        """The start as an aware datetime (midnight for all-day)."""
        return _aware(self.start, tz)


def _aware(value: date | datetime, tz: tzinfo) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time(), tzinfo=tz)


def expand(
    events: Iterable[Mapping[str, Any]],
    start: datetime,
    end: datetime,
    default_tz: tzinfo,
) -> list[Occurrence]:
    """Occurrences of ``events`` that overlap ``[start, end)``, sorted by start.

    ``start`` and ``end`` must be aware. All-day events are placed in
    ``default_tz`` (the household's time zone).
    """
    events = [e for e in events if not e.get("deleted")]
    overridden: dict[str, set[str]] = {}
    for event in events:
        if event.get("recurrence_of") and event.get("recurrence_id"):
            overridden.setdefault(event["recurrence_of"], set()).add(event["recurrence_id"])

    result: list[Occurrence] = []
    for event in events:
        try:
            result.extend(_occurrences(event, start, end, default_tz, overridden))
        except ValueError, TypeError, KeyError:
            continue  # a broken record must not hide everybody else's events
    result.sort(key=lambda o: (o.sort_key(default_tz), str(o.event.get("summary", ""))))
    return result


def _occurrences(
    event: Mapping[str, Any],
    start: datetime,
    end: datetime,
    default_tz: tzinfo,
    overridden: Mapping[str, set[str]],
) -> Iterable[Occurrence]:
    first = parse_when(event["start"])
    last = parse_when(event["end"])
    all_day = not isinstance(first, datetime)
    tz: tzinfo = default_tz if all_day or not event.get("tz") else ZoneInfo(event["tz"])
    base = first if isinstance(first, datetime) else datetime.combine(first, time())
    base_end = last if isinstance(last, datetime) else datetime.combine(last, time())
    duration = max(base_end - base, timedelta(0))

    def make(wall: datetime, recurrence_id: str | None) -> Occurrence | None:
        if all_day:
            occ_start: date | datetime = wall.date()
            occ_end: date | datetime = (wall + duration).date()
        else:
            occ_start = wall.replace(tzinfo=tz)
            occ_end = (wall + duration).replace(tzinfo=tz)
        s, e = _aware(occ_start, tz), _aware(occ_end, tz)
        # overlap with [start, end); an event without duration counts at its start
        if s < end and (e > start or (s == e and s >= start)):
            return Occurrence(event, occ_start, occ_end, recurrence_id)
        return None

    if event.get("recurrence_of"):
        occurrence = make(base, event.get("recurrence_id"))
        return [occurrence] if occurrence else []
    if not event.get("rrule"):
        occurrence = make(base, None)
        return [occurrence] if occurrence else []

    rule = rrulestr(_rule_text(event["rrule"], tz), dtstart=base)
    assert isinstance(rule, rrule)
    skip = {normalize_when(x) for x in event.get("exdates") or []}
    skip |= overridden.get(event["id"], set())
    # the window in the event's wall time, padded for DST and long events
    window_start = start.astimezone(tz).replace(tzinfo=None) - duration - timedelta(days=1)
    window_end = end.astimezone(tz).replace(tzinfo=None) + timedelta(days=1)
    found: list[Occurrence] = []
    for count, wall in enumerate(rule.xafter(window_start, inc=True)):
        if wall >= window_end or count >= MAX_OCCURRENCES_PER_EVENT:
            break
        key = format_when(wall.date() if all_day else wall)
        if key in skip:
            continue
        occurrence = make(wall, key)
        if occurrence:
            found.append(occurrence)
    return found


def birthdays(
    members: Iterable[Mapping[str, Any]], start: datetime, end: datetime, tz: tzinfo
) -> list[tuple[Mapping[str, Any], date, int]]:
    """(member, date, age) for birthdays within ``[start, end)``.

    A birthday on 29 February is celebrated on 28 February in other years.
    """
    found = []
    first, last = start.astimezone(tz).date(), end.astimezone(tz).date()
    for member in members:
        if not member.get("birthday") or member.get("deleted"):
            continue
        born = date.fromisoformat(member["birthday"])
        for year in range(first.year, last.year + 1):
            try:
                day = born.replace(year=year)
            except ValueError:
                day = date(year, 2, 28)
            if first <= day < last or (first == last == day):
                found.append((member, day, year - born.year))
    found.sort(key=lambda item: item[1])
    return found


def truncate_rrule(text: str, before: str) -> str:
    """End a series just before the occurrence that starts at ``before`` (wall time).

    COUNT and UNTIL are replaced by an UNTIL in the series' own (floating) form.
    """
    parts = [p for p in text.split(";") if not p.startswith(("COUNT=", "UNTIL="))]
    when = parse_when(before)
    if isinstance(when, datetime):
        parts.append(f"UNTIL={when - timedelta(seconds=1):%Y%m%dT%H%M%S}")
    else:
        parts.append(f"UNTIL={when - timedelta(days=1):%Y%m%d}")
    return ";".join(parts)
