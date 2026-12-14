"""Tests for the chore repeat rules."""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st
import pytest

from custom_components.hubbub.domain.recurrence import RecurrenceError, parse


@pytest.mark.parametrize(
    ("rule", "current", "expected"),
    [
        ("FREQ=DAILY", date(2026, 12, 31), date(2027, 1, 1)),
        ("FREQ=DAILY;INTERVAL=3", date(2026, 12, 14), date(2026, 12, 17)),
        ("FREQ=WEEKLY", date(2026, 12, 14), date(2026, 12, 21)),
        ("FREQ=WEEKLY;INTERVAL=2", date(2026, 12, 14), date(2026, 12, 28)),
        # Monday -> Thursday of the same week, Thursday -> next Monday
        ("FREQ=WEEKLY;BYDAY=MO,TH", date(2026, 12, 14), date(2026, 12, 17)),
        ("FREQ=WEEKLY;BYDAY=TH,MO", date(2026, 12, 17), date(2026, 12, 21)),
        # every other week on Monday and Thursday
        ("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH", date(2026, 12, 17), date(2026, 12, 28)),
        ("FREQ=MONTHLY;BYMONTHDAY=15", date(2026, 12, 15), date(2027, 1, 15)),
        ("FREQ=MONTHLY;BYMONTHDAY=15", date(2026, 12, 3), date(2026, 12, 15)),
        # the 31st falls on the last day of shorter months and comes back after
        ("FREQ=MONTHLY;BYMONTHDAY=31", date(2027, 1, 31), date(2027, 2, 28)),
        ("FREQ=MONTHLY;BYMONTHDAY=31", date(2027, 2, 28), date(2027, 3, 31)),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", date(2028, 1, 31), date(2028, 2, 29)),
        ("FREQ=MONTHLY;INTERVAL=3;BYMONTHDAY=1", date(2026, 11, 1), date(2027, 2, 1)),
    ],
)
def test_next_after(rule: str, current: date, expected: date) -> None:
    assert parse(rule).next_after(current) == expected


def test_next_due_skips_missed_occurrences() -> None:
    weekly = parse("FREQ=WEEKLY")
    due = date(2026, 12, 7)  # Monday
    assert weekly.next_due(due, today=date(2026, 12, 5)) == date(2026, 12, 14)  # done early
    assert weekly.next_due(due, today=date(2026, 12, 9)) == date(2026, 12, 14)  # done late
    assert weekly.next_due(due, today=date(2026, 12, 23)) == date(2026, 12, 28)  # missed one
    assert weekly.next_due(due, today=date(2026, 12, 21)) == date(2026, 12, 21)  # due today


@pytest.mark.parametrize(
    "rule",
    [
        "",
        "FREQ=YEARLY",
        "FREQ=HOURLY",
        "FREQ=DAILY;INTERVAL=0",
        "FREQ=DAILY;INTERVAL=-1",
        "FREQ=DAILY;INTERVAL=x",
        "FREQ=DAILY;FREQ=DAILY",
        "FREQ=DAILY;COUNT=3",
        "FREQ=DAILY;BYDAY=MO",
        "FREQ=WEEKLY;BYDAY=XX",
        "FREQ=WEEKLY;BYDAY=MO,MO",
        "FREQ=WEEKLY;BYDAY=",
        "FREQ=MONTHLY",
        "FREQ=MONTHLY;BYMONTHDAY=0",
        "FREQ=MONTHLY;BYMONTHDAY=32",
        "FREQ=MONTHLY;BYMONTHDAY=-2",
        "FREQ=WEEKLY;BYMONTHDAY=3",
        "freq=daily",
        "FREQ=DAILY;" + "INTERVAL=1;" * 20,
    ],
)
def test_rejects_unsupported(rule: str) -> None:
    with pytest.raises(RecurrenceError):
        parse(rule)


RULES = st.one_of(
    st.builds(lambda i: f"FREQ=DAILY;INTERVAL={i}", st.integers(1, 30)),
    st.builds(
        lambda i, days: f"FREQ=WEEKLY;INTERVAL={i};BYDAY={','.join(days)}",
        st.integers(1, 4),
        st.lists(
            st.sampled_from(["MO", "TU", "WE", "TH", "FR", "SA", "SU"]),
            min_size=1,
            max_size=7,
            unique=True,
        ),
    ),
    st.builds(
        lambda i, d: f"FREQ=MONTHLY;INTERVAL={i};BYMONTHDAY={d}",
        st.integers(1, 12),
        st.sampled_from([*range(1, 32), -1]),
    ),
)


@given(RULES, st.dates(date(2000, 1, 1), date(2090, 1, 1)), st.integers(-400, 400))
def test_next_due_properties(rule: str, current: date, offset: int) -> None:
    parsed = parse(rule)
    today = current + timedelta(days=offset)
    result = parsed.next_due(current, today)
    assert result > current
    assert result >= today
    # and it is the first such occurrence
    step = parsed.next_after(current)
    while step < today:
        step = parsed.next_after(step)
    assert step == result
