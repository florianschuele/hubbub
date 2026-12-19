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
# Dates one expansion may produce over all events, also those before the
# window that only lead up to it; the rest of the events then show nothing.
MAX_DATES_PER_EXPANSION = 10_000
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


def in_years(value: str) -> bool:
    """Whether a stored time (or date) lies within FIRST_YEAR..LAST_YEAR.

    Hubbub keeps events and dates within these years: near year 1 or 9999,
    moving a time into another zone or adding a day overflows.
    """
    year = value[:4]
    return year.isdigit() and FIRST_YEAR <= int(year) <= LAST_YEAR


def check_when(value: str) -> str:
    """normalize_when, for a time Hubbub stores: also within its years (ValueError)."""
    value = normalize_when(value)
    if not in_years(value):
        raise ValueError("out of range")
    return value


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


# Repeat rules are limited to forms that occur regularly. Expansion libraries
# (dateutil, rrule.js) iterate from the series start and check UNTIL only on
# matching days, so a rule that never matches (30 February) or matches every
# second would keep them busy for minutes. This grammar is what the app and
# Home Assistant's calendar editor create; the app checks the same
# (frontend/src/data/agenda.ts, tests/fixtures/rrule_policy.json).
MAX_COUNT = 1000
MAX_INTERVAL = 1000
# events lie within these years (stored before 1.8.1, others are not shown)
FIRST_YEAR, LAST_YEAR = 1900, 2200
_WEEKDAY = r"(MO|TU|WE|TH|FR|SA|SU)"
_DAYS = re.compile(rf"{_WEEKDAY}(,{_WEEKDAY})*")
_ORDINAL_DAYS = re.compile(rf"[+-]?\d{{0,2}}{_WEEKDAY}(,[+-]?\d{{0,2}}{_WEEKDAY})*")
_INTS = re.compile(r"[+-]?\d{1,2}(,[+-]?\d{1,2})*")
_UNTIL = re.compile(r"\d{8}(T\d{6}Z?)?")
# the longest each month can be (February in a leap year), and the shortest
_MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_SHORTEST_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_ALLOWED_PARTS: dict[str, frozenset[str]] = {
    "DAILY": frozenset({"BYDAY"}),
    "WEEKLY": frozenset({"BYDAY"}),
    "MONTHLY": frozenset({"BYDAY", "BYMONTHDAY", "BYSETPOS"}),
    "YEARLY": frozenset({"BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS"}),
}
_COMMON_PARTS = frozenset({"FREQ", "INTERVAL", "COUNT", "UNTIL", "WKST"})


def _ints(value: str, low: int, high: int) -> list[int]:
    if not _INTS.fullmatch(value):
        raise ValueError("invalid rule")
    numbers = [int(v) for v in value.split(",")]
    if any(n == 0 or not low <= abs(n) <= high for n in numbers):
        raise ValueError("invalid rule")
    return numbers


def rule_parts(text: str) -> dict[str, str]:
    """Check a repeat rule against the supported grammar; return its parts."""
    if not text or len(text) > 300:
        raise ValueError("invalid rule")
    parts: dict[str, str] = {}
    for part in text.split(";"):
        key, sep, value = part.partition("=")
        if not sep or not value or key in parts:
            raise ValueError("invalid rule")
        parts[key] = value
    freq = parts.get("FREQ", "")
    if freq not in _ALLOWED_FREQ:
        raise ValueError("unsupported frequency")
    if set(parts) - _COMMON_PARTS - _ALLOWED_PARTS[freq]:
        raise ValueError("unsupported rule part")
    for key, limit in (("INTERVAL", MAX_INTERVAL), ("COUNT", MAX_COUNT)):
        if key in parts and not (parts[key].isdigit() and 1 <= int(parts[key]) <= limit):
            raise ValueError("invalid rule")
    if "COUNT" in parts and "UNTIL" in parts:
        raise ValueError("invalid rule")
    if "UNTIL" in parts and not _UNTIL.fullmatch(parts["UNTIL"]):
        raise ValueError("invalid rule")
    if "WKST" in parts and not re.fullmatch(_WEEKDAY, parts["WKST"]):
        raise ValueError("invalid rule")
    if "BYDAY" in parts:
        days = parts["BYDAY"]
        if freq in ("DAILY", "WEEKLY") or "BYSETPOS" in parts or "BYMONTHDAY" in parts:
            if not _DAYS.fullmatch(days):  # plain weekdays
                raise ValueError("invalid rule")
        else:  # MONTHLY or YEARLY: "2TU", "-1FR" (the nth weekday)
            if not _ORDINAL_DAYS.fullmatch(days):
                raise ValueError("invalid rule")
            most = 5 if freq == "MONTHLY" or "BYMONTH" in parts else 53
            for day in days.split(","):
                if day[:-2] not in ("", "+", "-"):
                    _ints(day[:-2], 1, most)
    if "BYMONTHDAY" in parts and "BYDAY" in parts:
        raise ValueError("invalid rule")  # e.g. Friday the 13th: may skip years
    if "BYSETPOS" in parts:
        if "BYDAY" not in parts:
            raise ValueError("invalid rule")
        _ints(parts["BYSETPOS"], 1, 4)  # every month has at least four of each weekday
    month_days = _ints(parts["BYMONTHDAY"], 1, 31) if "BYMONTHDAY" in parts else []
    months = _ints(parts["BYMONTH"], 1, 12) if "BYMONTH" in parts else []
    if (
        months
        and month_days
        and not any(abs(day) <= _MONTH_DAYS[month - 1] for month in months for day in month_days)
    ):
        raise ValueError("invalid rule")  # 30 February, 31 April
    _check_periods(parts, None)
    return parts


def _empty_periods(parts: Mapping[str, str], start_day: int | None) -> bool | None:
    """Whether some periods (months, years) of a rule have no date; None: none ever has one.

    ``start_day`` is the day of the series start, which a yearly rule with
    BYMONTH but no day takes as its day (None: not known yet, assumed fine).
    """
    freq = parts["FREQ"]
    if freq in ("DAILY", "WEEKLY"):
        return False
    if "BYDAY" in parts:
        days = parts["BYDAY"].split(",")
        if "BYSETPOS" in parts or any(day[:-2] in ("", "+", "-") for day in days):
            return False  # a plain weekday: every month and year has it
        # every month has four of each weekday, every year 52
        most = 4 if freq == "MONTHLY" or "BYMONTH" in parts else 52
        return all(abs(int(day[:-2])) > most for day in days)
    if "BYMONTHDAY" in parts:
        month_days = [abs(n) for n in _ints(parts["BYMONTHDAY"], 1, 31)]
    elif freq == "YEARLY" and "BYMONTH" in parts and start_day is not None:
        month_days = [start_day]
    else:
        # the day and month of the start: they exist (in leap years at least)
        return False
    if freq == "MONTHLY":
        return not any(day <= 28 for day in month_days)
    if "BYMONTH" not in parts:
        return False  # that day in every month of the year
    months = _ints(parts["BYMONTH"], 1, 12)
    pairs = [(month, day) for month in months for day in month_days]
    if not any(day <= _MONTH_DAYS[month - 1] for month, day in pairs):
        return None  # 31 April, or the 31st of a start in a rule for February
    return not any(day <= _SHORTEST_MONTH_DAYS[month - 1] for month, day in pairs)


def _check_periods(parts: Mapping[str, str], start_day: int | None) -> None:
    """Refuse a rule whose periods may all lack a date (raises ValueError).

    A rule fine in every period still finds its next date within a few
    periods: the 31st within two months, 29 February within eight years, the
    fifth Monday of February within 39. Repeated by INTERVAL, the periods it
    lands on can all lack one (every second year from an odd year has no
    29 February), and dateutil and rrule.js then search until the year 9999
    while Home Assistant waits. A monthly rule for the 29th to 31st keeps
    meeting long months unless its interval is whole years (computed over the
    400-year cycle; tests/fixtures/rrule_policy.json).
    """
    empty = _empty_periods(parts, start_day)
    if empty is None:
        raise ValueError("invalid rule")
    if not empty:
        return
    interval = int(parts.get("INTERVAL", "1"))
    if parts["FREQ"] == "MONTHLY" and "BYDAY" not in parts:
        if interval % 12 == 0:
            raise ValueError("invalid rule")
    elif interval > 1:
        raise ValueError("invalid rule")


def check_series(rule: str, start: str) -> dict[str, str]:
    """Whether Hubbub repeats an event with this rule and start; its parts, or ValueError.

    Besides the grammar: the start lies within FIRST_YEAR..LAST_YEAR (a series
    from year 1 is all expansion), and a day the rule takes from the start
    exists in the months the rule names.
    """
    parts = rule_parts(rule)
    first = parse_when(start)
    if not FIRST_YEAR <= first.year <= LAST_YEAR:
        raise ValueError("invalid start")
    _check_periods(parts, first.day)
    return parts


def validate_rrule(text: str) -> str:
    """Validate an RRULE value (without the ``RRULE:`` prefix or a DTSTART)."""
    rule_parts(text)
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
    budget = [MAX_DATES_PER_EXPANSION]
    for event in events:
        try:
            result.extend(_occurrences(event, start, end, default_tz, overridden, budget))
        except ValueError, TypeError, KeyError, ArithmeticError:
            continue  # a broken record must not hide everybody else's events
    result.sort(key=lambda o: (o.sort_key(default_tz), str(o.event.get("summary", ""))))
    return result


def _occurrences(
    event: Mapping[str, Any],
    start: datetime,
    end: datetime,
    default_tz: tzinfo,
    overridden: Mapping[str, set[str]],
    budget: list[int],
) -> Iterable[Occurrence]:
    if not (in_years(event["start"]) and in_years(event["end"])):
        return []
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
    try:
        parts = check_series(event["rrule"], event["start"]) if event.get("rrule") else None
    except ValueError:
        # saved before the grammar existed, or from another calendar: the first date only
        parts = None
    if parts is None:
        occurrence = make(base, None)
        return [occurrence] if occurrence else []

    # the window in the event's wall time, padded for DST and long events
    window_start = start.astimezone(tz).replace(tzinfo=None) - duration - timedelta(days=1)
    window_end = end.astimezone(tz).replace(tzinfo=None) + timedelta(days=1)
    rule = rrulestr(_rule_text(event["rrule"], tz), dtstart=_closer(base, parts, window_start))
    assert isinstance(rule, rrule)
    skip = {normalize_when(x) for x in event.get("exdates") or []}
    skip |= overridden.get(event["id"], set())
    found: list[Occurrence] = []
    in_window = 0
    for wall in rule:
        budget[0] -= 1
        if budget[0] < 0 or wall >= window_end or in_window >= MAX_OCCURRENCES_PER_EVENT:
            break
        if wall < window_start:
            continue
        in_window += 1
        key = format_when(wall.date() if all_day else wall)
        if key in skip:
            continue
        occurrence = make(wall, key)
        if occurrence:
            found.append(occurrence)
    return found


def _closer(base: datetime, parts: Mapping[str, str], window_start: datetime) -> datetime:
    """A later start with the same dates from ``window_start`` on, where that is exact.

    A daily or weekly series without COUNT repeats in whole periods, so its
    start can move forward by whole periods: the iteration then begins near
    the window instead of decades before it.
    """
    if "COUNT" in parts or parts["FREQ"] not in ("DAILY", "WEEKLY"):
        return base
    period = timedelta(days=int(parts.get("INTERVAL", "1")))
    if parts["FREQ"] == "WEEKLY":
        period *= 7
    periods = (window_start - base) // period - 1  # one period early, for safety
    return base + periods * period if periods > 0 else base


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
