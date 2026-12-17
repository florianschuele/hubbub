"""The family calendar as an .ics feed, for the calendar app on a phone.

A phone's own calendar (and its widgets) can subscribe to an address and
reads it every so often, without Hubbub's app. A feed holds the household's
own events, for one member (what they take part in and what is for
everyone) or for the whole family, and the members' birthdays. Mirrored
calendars are left out: those are someone else's, and the phone can
subscribe to them directly.

Repeating events keep their rule, skipped dates and changed occurrences, so
the phone's calendar expands them the way Hubbub does: wall-clock times in
the event's IANA zone (a VTIMEZONE is included for each), an UNTIL in the
form RFC 5545 asks for, and a rule outside Hubbub's grammar shows its first
date only, as in Hubbub.

No Home Assistant imports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

from ical.calendar import Calendar
from ical.calendar_stream import IcsCalendarStream
from ical.timezone import Timezone

from .domain import agenda

SCOPES = ("mine", "family")
PAST = timedelta(days=60)  # older single events are left out
MAX_EVENTS = 5000
PRODID = "-//Hubbub//Family calendar//EN"


def build(
    events: Iterable[Mapping[str, Any]],
    members: Iterable[Mapping[str, Any]],
    *,
    member_id: str,
    scope: str,
    tz_name: str,
    name: str,
    now: datetime,
) -> str:
    """The feed's text (CRLF line endings, folded at 75 octets)."""
    default_tz = _zone_name(tz_name, "UTC")
    events = [e for e in events if not e.get("deleted")]
    members = [m for m in members if not m.get("deleted")]
    names = {m["id"]: m.get("name") or "" for m in members}
    horizon = now - PAST

    def relevant(event: Mapping[str, Any]) -> bool:
        participants = event.get("participants") or []
        return scope == "family" or not participants or member_id in participants

    def recent(event: Mapping[str, Any]) -> bool:
        zone = ZoneInfo(_zone_name(event.get("tz"), default_tz))
        end = agenda.parse_when(event["end"])
        if not isinstance(end, datetime):
            end = datetime.combine(end, time())
        return end.replace(tzinfo=zone) >= horizon

    series: dict[str, Mapping[str, Any]] = {}  # included, with their rule
    singles: list[Mapping[str, Any]] = []
    for event in events:
        if event.get("recurrence_of") or not relevant(event):
            continue
        if _rule(event):
            series[event["id"]] = event
        elif recent(event):
            singles.append(event)

    extra_exdates: dict[str, list[str]] = {}
    changed: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []  # (occurrence, series)
    for event in events:
        parent_id = event.get("recurrence_of")
        if not parent_id or not event.get("recurrence_id"):
            continue
        parent = series.get(parent_id)
        if parent is not None:
            if relevant(event):
                changed.append((event, parent))
            else:  # moved to someone else: not on this phone
                extra_exdates.setdefault(parent_id, []).append(event["recurrence_id"])
        elif relevant(event) and recent(event):
            singles.append(event)  # its series is not in this feed

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_text(name)}",
        f"X-WR-TIMEZONE:{default_tz}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    zones: set[str] = set()

    def summary(event: Mapping[str, Any]) -> str:
        text = event.get("summary") or "-"
        who = [names[p] for p in event.get("participants") or [] if names.get(p)]
        return f"{text} ({', '.join(who)})" if scope == "family" and who else text

    count = 0
    for event in [*series.values(), *singles]:
        if count >= MAX_EVENTS:
            break
        zone = _zone_name(event.get("tz"), default_tz)
        rule = _rule(event) if event["id"] in series else None
        lines += _vevent(
            event,
            uid=event["id"],
            zone=zone,
            summary=summary(event),
            rule=rule,
            exdates=[*(event.get("exdates") or []), *extra_exdates.get(event["id"], [])]
            if rule
            else [],
            zones=zones,
        )
        count += 1
    for event, parent in changed:
        if count >= MAX_EVENTS:
            break
        parent_zone = _zone_name(parent.get("tz"), default_tz)
        lines += _vevent(
            event,
            uid=parent["id"],
            zone=_zone_name(event.get("tz"), default_tz),
            summary=summary(event),
            recurrence_id=(event["recurrence_id"], parent_zone),
            zones=zones,
        )
        count += 1
    for member in members:
        if member.get("birthday"):
            lines += _birthday(member)

    for zone in sorted(zones):
        lines += _vtimezone(zone)
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)


# ------------------------------------------------------------------- parts


def _vevent(
    event: Mapping[str, Any],
    *,
    uid: str,
    zone: str,
    summary: str,
    zones: set[str],
    rule: str | None = None,
    exdates: list[str] | None = None,
    recurrence_id: tuple[str, str] | None = None,
) -> list[str]:
    all_day = agenda.is_all_day(event["start"])
    stamp = _stamp(event.get("updated_at") or event.get("created_at"))
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}@hubbub",
        f"DTSTAMP:{stamp}",
        f"LAST-MODIFIED:{stamp}",
        _when("DTSTART", event["start"], zone),
        _when("DTEND", event["end"], zone),
        f"SUMMARY:{_text(summary)}",
    ]
    if not all_day:
        zones.add(zone)
    if event.get("location"):
        lines.append(f"LOCATION:{_text(event['location'])}")
    if event.get("description"):
        lines.append(f"DESCRIPTION:{_text(event['description'])}")
    if event.get("category"):
        lines.append(f"CATEGORIES:{_text(event['category'])}")
    if rule:
        lines.append(f"RRULE:{_rfc_rule(rule, all_day, ZoneInfo(zone))}")
        lines += [_when("EXDATE", value, zone) for value in sorted(set(exdates or []))]
    if recurrence_id is not None:
        value, parent_zone = recurrence_id
        lines.append(_when("RECURRENCE-ID", value, parent_zone))
        if not agenda.is_all_day(value):
            zones.add(parent_zone)
    if all_day:
        lines.append("TRANSP:TRANSPARENT")
    lines.append("END:VEVENT")
    return lines


def _birthday(member: Mapping[str, Any]) -> list[str]:
    born = date.fromisoformat(member["birthday"])
    # on 29 February: the last day of February, as Hubbub shows it
    rule = (
        "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1"
        if (born.month, born.day) == (2, 29)
        else "FREQ=YEARLY"
    )
    stamp = _stamp(member.get("updated_at") or member.get("created_at"))
    return [
        "BEGIN:VEVENT",
        f"UID:birthday-{member['id']}@hubbub",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{born:%Y%m%d}",
        f"DTEND;VALUE=DATE:{born + timedelta(days=1):%Y%m%d}",
        f"RRULE:{rule}",
        f"SUMMARY:{_text('🎂 ' + (member.get('name') or ''))}",
        "TRANSP:TRANSPARENT",
        "END:VEVENT",
    ]


def _rule(event: Mapping[str, Any]) -> str | None:
    """The event's rule if Hubbub repeats it (else it shows its first date only)."""
    text = event.get("rrule")
    if not text:
        return None
    try:
        agenda.validate_rrule(text)
        start_year = int(event["start"][:4])
    except ValueError:
        return None
    return text if agenda.FIRST_YEAR <= start_year <= agenda.LAST_YEAR else None


def _rfc_rule(text: str, all_day: bool, zone: tzinfo) -> str:
    """UNTIL as RFC 5545 wants it: a date for all-day series, else UTC.

    Hubbub reads UNTIL as wall time in the series' zone (a UTC one converted
    to it), and a plain date as that day's midnight.
    """
    parts = []
    for part in text.split(";"):
        if part.startswith("UNTIL="):
            value = part[6:]
            if value.endswith("Z"):
                wall = (
                    datetime.strptime(value[:-1], "%Y%m%dT%H%M%S")
                    .replace(tzinfo=UTC)
                    .astimezone(zone)
                    .replace(tzinfo=None)
                )
            elif "T" in value:
                wall = datetime.strptime(value, "%Y%m%dT%H%M%S")
            else:
                wall = datetime.strptime(value, "%Y%m%d")
            if all_day:
                part = f"UNTIL={wall:%Y%m%d}"
            else:
                part = f"UNTIL={wall.replace(tzinfo=zone).astimezone(UTC):%Y%m%dT%H%M%SZ}"
        parts.append(part)
    return ";".join(parts)


def _when(name: str, value: str, zone: str) -> str:
    if agenda.is_all_day(value):
        return f"{name};VALUE=DATE:{value.replace('-', '')}"
    wall = agenda.parse_when(value)
    return f"{name};TZID={zone}:{wall:%Y%m%dT%H%M%S}"


def _zone_name(value: str | None, default: str) -> str:
    if value:
        try:
            return agenda.validate_tz(value)
        except ValueError:
            pass
    return default


def _stamp(value: str | None) -> str:
    try:
        moment = datetime.fromisoformat(value) if value else datetime(2000, 1, 1, tzinfo=UTC)
    except ValueError:
        moment = datetime(2000, 1, 1, tzinfo=UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return f"{moment.astimezone(UTC):%Y%m%dT%H%M%SZ}"


def _text(value: str) -> str:
    """Escape a TEXT value (RFC 5545 3.3.11)."""
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
    return "".join(ch for ch in value if ch >= " " or ch == "\t")


def _fold(line: str) -> str:
    """Fold at 75 octets without splitting a UTF-8 character."""
    if len(line.encode()) <= 75:
        return line
    pieces: list[str] = []
    current, size, limit = "", 0, 75
    for ch in line:
        width = len(ch.encode())
        if size + width > limit:
            pieces.append(current)
            current, size, limit = "", 0, 74  # continuation lines start with a space
        current += ch
        size += width
    pieces.append(current)
    return "\r\n ".join(pieces)


@lru_cache(maxsize=32)
def _vtimezone(zone: str) -> list[str]:
    """The VTIMEZONE of an IANA zone, from the zone database ([] if unknown)."""
    try:
        calendar = Calendar(prodid=PRODID)
        calendar.timezones.append(Timezone.from_tzif(zone))
    except Exception:
        return []
    text = IcsCalendarStream.calendar_to_ics(calendar)
    lines = text.replace("\r\n", "\n").split("\n")
    start = lines.index("BEGIN:VTIMEZONE")
    end = len(lines) - 1 - lines[::-1].index("END:VTIMEZONE")
    return lines[start : end + 1]
