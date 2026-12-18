"""What gets reminded when, and what the morning summary says."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.hubbub.domain import Household, Principal, Role, new_ulid
from custom_components.hubbub.domain import notifications as plan

from .test_household import Clock, put

BERLIN = ZoneInfo("Europe/Berlin")
ADMIN = Principal(Role.ADMIN)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=BERLIN)


def family() -> tuple[Household, dict[str, str]]:
    hh = Household(now=Clock(), tz=BERLIN)
    ids = {name: new_ulid() for name in ("anna", "tom", "mia")}
    hh.apply(
        [
            put("members", ids["anna"], name="Anna", kind="adult"),
            put("members", ids["tom"], name="Tom", kind="adult", birthday="1990-12-14"),
            put("members", ids["mia"], name="Mia", kind="child"),
        ],
        ADMIN,
    )
    return hh, ids


def add(hh: Household, **fields: Any) -> str:
    record_id = new_ulid()
    [result] = hh.apply([put("events", record_id, **fields)], ADMIN)
    assert result.status == "applied", result
    return record_id


def keys(reminders: list[plan.Reminder]) -> list[tuple[str, int]]:
    return [(r.at.astimezone(BERLIN).isoformat(timespec="minutes"), r.minutes) for r in reminders]


def test_timed_all_day_and_started_events() -> None:
    hh, _ids = family()
    add(
        hh,
        summary="Dentist",
        start="2026-12-15T08:00:00",
        end="2026-12-15T09:00:00",
        tz="Europe/Berlin",
        reminders=[30, 1440],
    )
    add(hh, summary="Trip", start="2026-12-16", end="2026-12-17", reminders=[1440, 0])
    add(hh, summary="No reminder", start="2026-12-15T10:00:00", end="2026-12-15T11:00:00")
    found = plan.reminders_between(
        hh.records("events"), at("2026-12-14T00:00"), at("2026-12-17T00:00"), BERLIN
    )
    assert keys(found) == [
        ("2026-12-14T08:00+01:00", 1440),
        ("2026-12-15T07:30+01:00", 30),
        # all-day: relative to 09:00 on the day
        ("2026-12-15T09:00+01:00", 1440),
        ("2026-12-16T09:00+01:00", 0),
    ]
    assert len({r.key for r in found}) == 4
    # an event that has started is not reminded any more
    late = plan.reminders_between(
        hh.records("events"), at("2026-12-15T08:00"), at("2026-12-15T08:30"), BERLIN
    )
    assert late == []


def test_series_exceptions_and_daylight_saving() -> None:
    hh, _ids = family()
    series = add(
        hh,
        summary="Swim",
        start="2027-03-22T17:00:00",
        end="2027-03-22T18:00:00",
        tz="Europe/Berlin",
        rrule="FREQ=WEEKLY",
        exdates=["2027-04-05T17:00:00"],
        reminders=[60],
    )
    found = plan.reminders_between(
        hh.records("events"), at("2027-03-20T00:00"), at("2027-04-13T00:00"), BERLIN
    )
    # 16:00 local before and after the switch to summer time on 28 March
    assert keys(found) == [
        ("2027-03-22T16:00+01:00", 60),
        ("2027-03-29T16:00+02:00", 60),
        ("2027-04-12T16:00+02:00", 60),
    ]
    assert found[0].key == f"r|{series}|2027-03-22T17:00:00+01:00|60"
    message = found[0].message(hh)
    assert message["k"] == "reminder" and message["start"] == "2027-03-22T17:00:00+01:00"


def test_recipients_are_the_participants_and_an_adult() -> None:
    hh, ids = family()
    everyone = sorted([ids["anna"], ids["tom"]])
    # a family event (nobody named) goes to the adults, not to the children
    assert sorted(plan.recipients(hh, [])) == everyone
    assert plan.recipients(hh, [ids["tom"]]) == [ids["tom"]]
    # a child's event goes to the adults, and to the child (on its own device)
    assert sorted(plan.recipients(hh, [ids["mia"]])) == sorted([*everyone, ids["mia"]])
    assert plan.recipients(hh, [ids["mia"], ids["anna"]]) == [ids["anna"], ids["mia"]]
    # a deleted member is nobody
    assert plan.recipients(hh, [new_ulid()]) == plan.adults(hh)


def test_answers_go_out_only_for_decisions() -> None:
    hh, ids = family()
    reward, request = new_ulid(), new_ulid()
    hh.apply([put("rewards", reward, title="Ice cream", cost=1)], ADMIN)
    hh.adjust_points(ids["mia"], 5, None, None)
    hh.apply(
        [put("redemptions", request, reward_id=reward, member_id=ids["mia"])],
        Principal(Role.MEMBER, ids["mia"]),
    )
    record = hh.get("redemptions", request)
    assert record["status"] == "requested"
    assert plan.answer_message(hh, record) is None
    hh.apply([put("redemptions", request, status="rejected")], Principal(Role.MEMBER, ids["anna"]))
    assert plan.answer_message(hh, hh.get("redemptions", request)) == {
        "k": "answer",
        "c": "redemptions",
        "id": request,
        "s": "Ice cream",
        "ok": False,
        "points": 1,
    }


def test_morning_summary() -> None:
    hh, ids = family()
    now = at("2026-12-14T07:00")
    assert plan.digest(hh, ids["anna"], at("2026-12-20T07:00")) is None
    add(
        hh,
        summary="Choir",
        start="2026-12-14T19:00:00",
        end="2026-12-14T20:00:00",
        tz="Europe/Berlin",
    )
    add(hh, summary="Holiday", start="2026-12-13", end="2026-12-16")
    add(
        hh,
        summary="Tomorrow",
        start="2026-12-15T08:00:00",
        end="2026-12-15T09:00:00",
        tz="Europe/Berlin",
    )
    hh.apply(
        [
            put("tasks", new_ulid(), title="Old", assignees=[ids["anna"]], due="2026-12-10"),
            put("tasks", new_ulid(), title="Today", assignees=[ids["anna"]], due="2026-12-14"),
            put("tasks", new_ulid(), title="Tom's", assignees=[ids["tom"]], due="2026-12-14"),
        ],
        ADMIN,
    )
    calendar_id = new_ulid()
    hh.apply([put("external_calendars", calendar_id, entity_id="calendar.school")], ADMIN)
    hh.mirror_external(
        calendar_id,
        [
            {
                "uid": "x",
                "summary": "Parents' evening",
                "start": "2026-12-14T18:00:00+01:00",
                "end": "2026-12-14T19:00:00+01:00",
            }
        ],
    )
    summary = plan.digest(hh, ids["anna"], now)
    assert summary is not None
    assert [e["s"] for e in summary["events"]] == ["Holiday", "Parents' evening", "Choir"]
    assert summary["tasks"] == ["Old", "Today"] and summary["overdue"] == 1
    assert summary["birthdays"] == [{"name": "Tom", "age": 36}]
    assert plan.digest(hh, ids["tom"], now)["tasks"] == ["Tom's"]


def test_overdue_and_task_messages() -> None:
    hh, ids = family()
    task_id = new_ulid()
    hh.apply(
        [
            put(
                "tasks", task_id, title="Bins", assignees=[ids["anna"]], due="2026-12-13", points=2
            ),
            put("tasks", new_ulid(), title="Older", due="2026-12-01"),
        ],
        ADMIN,
    )
    today = at("2026-12-14T00:00").date()
    assert [t["title"] for t in plan.newly_overdue(hh, today)] == ["Bins"]
    assert plan.task_message(hh.get("tasks", task_id)) == {
        "k": "task",
        "task": task_id,
        "due": "2026-12-13",
        "s": "Bins",
        "points": 2,
    }
    many = [hh.get("tasks", task_id)] * 7
    assert plan.tasks_summary(many)["n"] == 7 and len(plan.tasks_summary(many)["titles"]) == 5
    assert timedelta(minutes=40_320) == plan.MAX_REMINDER
