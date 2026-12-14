"""Repeat rules for chores: a small, strict subset of RFC 5545 RRULE.

Supported, and nothing else (anything else is rejected, never guessed):

* ``FREQ=DAILY[;INTERVAL=n]``
* ``FREQ=WEEKLY[;INTERVAL=n][;BYDAY=MO,TH]`` (weeks start on Monday)
* ``FREQ=MONTHLY[;INTERVAL=n];BYMONTHDAY=d`` with ``d`` in 1..31 or -1 for the
  last day; days that do not exist in a month fall on its last day.

A task's due date is always an occurrence, and the next occurrence is computed
from it. That keeps every-other-week chores in step without storing a start
date. The calendar (0.4) needs full RFC 5545 and will use its own engine.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
MAX_INTERVAL = 366
# Upper bound when skipping missed occurrences: 10 years of a daily chore.
_MAX_STEPS = 3700


class RecurrenceError(ValueError):
    """The rule is not in the supported subset."""


@dataclass(frozen=True)
class Rule:
    """A parsed repeat rule."""

    freq: str
    interval: int = 1
    weekdays: tuple[int, ...] = ()  # 0 = Monday
    monthday: int | None = None

    def next_after(self, current: date) -> date:
        """Return the first occurrence strictly after ``current``."""
        match self.freq:
            case "DAILY":
                return current + timedelta(days=self.interval)
            case "WEEKLY":
                if not self.weekdays:
                    return current + timedelta(weeks=self.interval)
                later = [d for d in self.weekdays if d > current.weekday()]
                if later:
                    return current + timedelta(days=later[0] - current.weekday())
                week_start = current - timedelta(days=current.weekday())
                return week_start + timedelta(weeks=self.interval, days=self.weekdays[0])
            case _:  # MONTHLY
                assert self.monthday is not None
                month_index = current.year * 12 + current.month - 1
                # The current month counts if its occurrence is still ahead
                # (a due date set by hand need not be an occurrence).
                candidate = _monthly(month_index, self.monthday)
                if candidate > current:
                    return candidate
                return _monthly(month_index + self.interval, self.monthday)

    def next_due(self, current: date, today: date) -> date:
        """Next due date after completing the occurrence on ``current``.

        Strictly after ``current`` and not in the past: occurrences missed
        while a chore was overdue are skipped, not piled up.
        """
        result = self.next_after(current)
        for _ in range(_MAX_STEPS):
            if result >= today:
                return result
            result = self.next_after(result)
        return result


def _monthly(month_index: int, monthday: int) -> date:
    year, month = divmod(month_index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    day = last if monthday == -1 else min(monthday, last)
    return date(year, month, day)


def parse(text: str) -> Rule:
    """Parse a rule or raise RecurrenceError."""
    if not isinstance(text, str) or len(text) > 100:
        raise RecurrenceError("invalid")
    parts: dict[str, str] = {}
    for part in text.split(";"):
        key, sep, value = part.partition("=")
        if not sep or not value or key in parts:
            raise RecurrenceError("invalid")
        parts[key] = value
    freq = parts.pop("FREQ", None)
    if freq not in ("DAILY", "WEEKLY", "MONTHLY"):
        raise RecurrenceError("unsupported")

    interval = 1
    if "INTERVAL" in parts:
        raw = parts.pop("INTERVAL")
        if not raw.isdigit() or not 1 <= int(raw) <= MAX_INTERVAL:
            raise RecurrenceError("invalid")
        interval = int(raw)

    weekdays: tuple[int, ...] = ()
    if "BYDAY" in parts:
        if freq != "WEEKLY":
            raise RecurrenceError("unsupported")
        names = parts.pop("BYDAY").split(",")
        if any(n not in WEEKDAYS for n in names) or len(set(names)) != len(names):
            raise RecurrenceError("invalid")
        weekdays = tuple(sorted(WEEKDAYS.index(n) for n in names))

    monthday: int | None = None
    if "BYMONTHDAY" in parts:
        if freq != "MONTHLY":
            raise RecurrenceError("unsupported")
        raw = parts.pop("BYMONTHDAY")
        if raw != "-1" and not (raw.isdigit() and 1 <= int(raw) <= 31):
            raise RecurrenceError("invalid")
        monthday = int(raw)
    elif freq == "MONTHLY":
        raise RecurrenceError("invalid")

    if parts:
        raise RecurrenceError("unsupported")
    return Rule(freq, interval, weekdays, monthday)


def validate(text: str) -> str:
    """Return the rule if it is valid (for schema validation)."""
    parse(text)
    return text
