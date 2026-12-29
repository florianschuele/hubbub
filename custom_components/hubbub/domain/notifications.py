"""What to notify whom about, and when: reminders, the morning summary, open tasks.

Pure functions over the household. Timing, delivery and bookkeeping of what
was already sent are the glue layer's job (``notifier.py``).

Messages are small structured objects, not text: the phone turns them into
words in its own language (see the app's service worker).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from . import agenda
from .household import Household
from .rules import open_tasks

# All-day events are reminded relative to 09:00 on their day ("1 day before"
# means 09:00 the day before), not to midnight.
ALL_DAY_ANCHOR = time(9, 0)
MAX_REMINDER = timedelta(minutes=40_320)  # the largest reminder an event may have
DIGEST_EVENTS = 6
DIGEST_TASKS = 5


def adults(household: Household) -> list[str]:
    """IDs of adult members."""
    return [m["id"] for m in household.records("members") if m["kind"] == "adult"]


def recipients(household: Household, participants: Iterable[str] | None) -> list[str]:
    """Who hears about an event: its participants, and every adult if no adult takes part.

    For an event of only children (a swimming lesson), the adults are the
    ones who need the reminder; the children taking part get it too, on
    their own devices. Children never hear about events they are not part of.
    """
    everyone = adults(household)
    taking_part = [m for m in participants or [] if household.get("members", m) is not None]
    grown_ups = [m for m in taking_part if m in everyone] or everyone
    return grown_ups + [m for m in taking_part if m not in everyone]


def names(household: Household, member_ids: Iterable[str]) -> list[str]:
    """Names of members, skipping unknown ones."""
    found = (household.get("members", m) for m in member_ids)
    return [m["name"] for m in found if m is not None]


def _when(value: date | datetime) -> str:
    return value.isoformat()


# ---------------------------------------------------------------- reminders


@dataclass(frozen=True)
class Reminder:
    """One reminder of one occurrence of an event."""

    key: str  # stable: the same reminder always has the same key
    at: datetime  # when to send it (aware)
    start: datetime  # when the occurrence starts (aware; midnight for all-day)
    occurrence: agenda.Occurrence
    minutes: int

    @property
    def event(self) -> Mapping[str, Any]:
        """The event record."""
        return self.occurrence.event

    def message(self, household: Household) -> dict[str, Any]:
        """What the phone shows."""
        event = self.event
        message: dict[str, Any] = {
            "k": "reminder",
            "event": event["id"],
            "s": event["summary"],
            "start": _when(self.occurrence.start),
            "allDay": self.occurrence.all_day,
            "min": self.minutes,
        }
        if event.get("location"):
            message["loc"] = event["location"]
        if who := names(household, event.get("participants") or [])[:3]:
            message["who"] = who
        return message

    def bus_data(self, household: Household) -> dict[str, Any]:
        """Data of the ``hubbub_event_reminder`` event."""
        participants = list(self.event.get("participants") or [])
        return {
            "event_id": self.event["id"],
            "summary": self.event["summary"],
            "start": _when(self.occurrence.start),
            "all_day": self.occurrence.all_day,
            "location": self.event.get("location"),
            "minutes_before": self.minutes,
            "participants": participants,
            "participant_names": names(household, participants),
        }


def reminders_between(
    events: Iterable[Mapping[str, Any]], start: datetime, end: datetime, tz: tzinfo
) -> list[Reminder]:
    """Reminders due within ``[start, end)``, sorted by time."""
    with_reminders = [e for e in events if e.get("reminders") and not e.get("deleted")]
    if not with_reminders:
        return []
    # an occurrence up to MAX_REMINDER (plus a day for the all-day anchor) later
    # may have a reminder in the window
    horizon = end + MAX_REMINDER + timedelta(days=1)
    found: list[Reminder] = []
    for occurrence in agenda.expand(with_reminders, start, horizon, tz):
        if occurrence.all_day:
            assert isinstance(occurrence.start, date)
            anchor = datetime.combine(occurrence.start, ALL_DAY_ANCHOR, tzinfo=tz)
        else:
            assert isinstance(occurrence.start, datetime)
            anchor = occurrence.start
        if anchor < start:
            continue  # already started: too late to remind
        for minutes in sorted(set(occurrence.event["reminders"])):
            at = anchor - timedelta(minutes=minutes)
            if start <= at < end:
                found.append(
                    Reminder(
                        key="|".join(
                            (
                                "r",
                                occurrence.event["id"],
                                _when(occurrence.start),
                                str(minutes),
                            )
                        ),
                        at=at,
                        start=occurrence.sort_key(tz),
                        occurrence=occurrence,
                        minutes=minutes,
                    )
                )
    found.sort(key=lambda r: (r.at, r.key))
    return found


# ------------------------------------------------------------------- digest


def external_today(household: Household, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """Mirrored events of other calendars on the day ``[start, end)``.

    ``start`` is a date for an all-day event; a timed one has ``end`` too.
    """
    calendars = {c["id"] for c in household.records("external_calendars")}
    day = start.date()
    found = []
    for event in household.records("external_events"):
        if event["calendar_id"] not in calendars:
            continue
        summary = event["summary"] or ""
        try:
            if agenda.is_all_day(event["start"]):
                first = date.fromisoformat(event["start"])
                last = max(date.fromisoformat(event["end"]), first + timedelta(days=1))
                if first <= day < last:
                    found.append({"s": summary, "start": first.isoformat()})
                continue
            begin = datetime.fromisoformat(event["start"])
            finish = datetime.fromisoformat(event["end"])
            if begin.tzinfo is not None and begin < end and (finish > start or begin >= start):
                found.append(
                    {
                        "s": summary,
                        "start": begin.astimezone(start.tzinfo).isoformat(),
                        "end": finish.astimezone(start.tzinfo).isoformat(),
                    }
                )
        except ValueError, TypeError, ArithmeticError:
            continue  # year 9999 in another zone, a day after 9999-12-31
    return found


def digest(household: Household, member_id: str, now: datetime) -> dict[str, Any] | None:
    """The morning summary for one adult: the family's day and their own tasks.

    None when there is nothing to tell.
    """
    tz = household.tz
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time(), tzinfo=tz)
    end = start + timedelta(days=1)
    entries: list[tuple[str, dict[str, Any]]] = []
    for occurrence in agenda.expand(household.records("events"), start, end, tz):
        item = {"s": occurrence.event["summary"], "start": _when(occurrence.start)}
        entries.append((occurrence.sort_key(tz).isoformat(), item))
    for item in external_today(household, start, end):
        item = {"s": item["s"], "start": item["start"]}
        entries.append((item["start"] if "T" in item["start"] else start.isoformat(), item))
    # all-day first, then by time
    entries.sort(key=lambda e: ("T" in e[1]["start"], e[0]))
    events = [item for _key, item in entries]

    tasks = open_tasks(household, member_id)
    today = day.isoformat()
    overdue = sum(1 for t in tasks if t["due"] is not None and t["due"] < today)
    birthdays = [
        {"name": member["name"], "age": age}
        for member, _day, age in agenda.birthdays(household.records("members"), start, end, tz)
    ]
    if not events and not tasks and not birthdays:
        return None
    return {
        "k": "digest",
        "day": today,
        "events": events[:DIGEST_EVENTS],
        "more": max(0, len(events) - DIGEST_EVENTS),
        "tasks": [t["title"] for t in tasks[:DIGEST_TASKS]],
        "moreTasks": max(0, len(tasks) - DIGEST_TASKS),
        "overdue": overdue,
        "birthdays": birthdays,
    }


# -------------------------------------------------------------------- tasks


def task_message(task: Mapping[str, Any]) -> dict[str, Any]:
    """An open task, with a "Done" action on the phone."""
    return {
        "k": "task",
        "task": task["id"],
        "due": task["due"],
        "s": task["title"],
        "points": task["points"] or 0,
    }


def tasks_summary(tasks: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Many open tasks at once: one message instead of a flood."""
    return {"k": "tasks", "n": len(tasks), "titles": [t["title"] for t in tasks[:DIGEST_TASKS]]}


def newly_overdue(household: Household, today: date) -> list[dict[str, Any]]:
    """Tasks that were due yesterday and are not done (they turned overdue at midnight)."""
    yesterday = (today - timedelta(days=1)).isoformat()
    return [t for t in household.records("tasks") if t["due"] == yesterday and not t["done"]]


# ----------------------------------------------------------------- shopping

SHOPPING_NAMES = 5


def shopping_message(
    household: Household, list_id: str, added_by: str | None, item_ids: Iterable[str]
) -> dict[str, Any] | None:
    """Items someone just put on a shopping list; None when none is left to buy."""
    shopping_list = household.get("shopping_lists", list_id)
    found = (household.get("shopping_items", i) for i in item_ids)
    items = [i["name"] for i in found if i is not None and not i["checked"]]
    if shopping_list is None or not items:
        return None
    message: dict[str, Any] = {
        "k": "shopping",
        "list": list_id,
        "name": shopping_list["name"],
        "items": items[:SHOPPING_NAMES],
        "more": max(0, len(items) - SHOPPING_NAMES),
    }
    if who := names(household, [added_by] if added_by else []):
        message["who"] = who[0]
    return message


# ---------------------------------------------------------------- approvals


def approval_message(
    household: Household, collection: str, record: Mapping[str, Any]
) -> dict[str, Any] | None:
    """A child's request for an adult to approve (in the app: tapping opens it there)."""
    member = household.get("members", record["member_id"])
    if collection == "completions":
        task = household.get("tasks", record["task_id"])
        if task is None:
            return None
        title, amount = task["title"], record["points"] or 0
    else:
        reward = household.get("rewards", record["reward_id"])
        if reward is None:
            return None
        title, amount = reward["title"], record["cost"] or 0
    return {
        "k": "approval",
        "c": collection,
        "id": record["id"],
        "who": member["name"] if member else "",
        "s": title,
        "points": amount,
    }


def answer_message(household: Household, record: Mapping[str, Any]) -> dict[str, Any] | None:
    """A parent's answer to a reward request, for the child who asked (and nobody else)."""
    if record["status"] not in ("approved", "rejected"):
        return None
    reward = household.get("rewards", record["reward_id"])
    return {
        "k": "answer",
        "c": "redemptions",
        "id": record["id"],
        "s": reward["title"] if reward else "",
        "ok": record["status"] == "approved",
        "points": record["cost"] or 0,
    }
