"""What an ESP32 display shows: today, in a compact form.

``sensor.hubbub_today`` carries this. Displays read one attribute of it,
``display``: a JSON string, because Home Assistant hands attributes to ESPHome
as plain text. Everything the display shows is ready to print: dates, times
and labels come in the household's language, members are referred to by
their index in ``m``.

The display has no PIN entry, so it acts as ``Role.SCREEN``: it may check off
tasks for the member whose tasks are shown and tick off shopping items, but
it never counts as an adult (a child's chore that needs approval stays
pending until a parent approves it).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
import json
from typing import Any

from . import agenda, meals
from .household import Household
from .notifications import external_today
from .rules import responsible

FORMAT = 1
MAX_EVENTS = 8
MAX_TASKS = 40
MAX_ITEMS = 40
MAX_NOTES = 4
# The same colors the app gives new members.
PALETTE = ("#3f88c5", "#e94f37", "#44af69", "#f6ae2d", "#8e5ea2", "#2ec4b6", "#ff6f91")

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "today": "Today",
        "tasks": "Tasks",
        "shopping": "Shopping",
        "all_day": "All day",
        "no_events": "Nothing planned today",
        "who": "Who are you?",
        "all_done": "All done!",
        "empty_list": "Nothing to buy",
        "points": "points",
        "overdue": "overdue",
        "approval": "needs OK",
        "done": "Done!",
        "sent_for_approval": "Sent for approval",
        "more": "+{n} more",
        "todo": "{n} to do",
        "breakfast": "Breakfast",
        "lunch": "Lunch",
        "dinner": "Dinner",
        "snack": "Snack",
    },
    "de": {
        "today": "Heute",
        "tasks": "Aufgaben",
        "shopping": "Einkaufen",
        "all_day": "Ganztägig",
        "no_events": "Heute nichts geplant",
        "who": "Wer bist du?",
        "all_done": "Alles erledigt!",
        "empty_list": "Nichts zu kaufen",
        "points": "Punkte",
        "overdue": "überfällig",
        "approval": "braucht OK",
        "done": "Erledigt!",
        "sent_for_approval": "Wartet auf OK",
        "more": "+{n} weitere",
        "todo": "{n} offen",
        "breakfast": "Frühstück",
        "lunch": "Mittag",
        "dinner": "Abend",
        "snack": "Snack",
    },
}
_WEEKDAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
}
_MONTHS = {
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
    "de": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
}
_TURNS = {"en": "{name} turns {age}", "de": "{name} wird {age}"}


def _lang(language: str) -> str:
    return "de" if language.lower().startswith("de") else "en"


def uses_12h(language: str) -> bool:
    """English outside the UK and Commonwealth habits reads "5:05 PM"."""
    lang = language.lower()
    return lang in ("en", "en-us")


def day_label(day: date, language: str) -> str:
    """'Tuesday, December 15' or 'Dienstag, 15. Dezember'."""
    lang = _lang(language)
    weekday, month = _WEEKDAYS[lang][day.weekday()], _MONTHS[lang][day.month - 1]
    if lang == "de":
        return f"{weekday}, {day.day}. {month}"
    if language.lower() == "en-gb":
        return f"{weekday} {day.day} {month}"
    return f"{weekday}, {month} {day.day}"


def clock(value: time, language: str) -> str:
    """A time of day as the household reads it."""
    if uses_12h(language):
        hour = value.hour % 12 or 12
        return f"{hour}:{value.minute:02d} {'AM' if value.hour < 12 else 'PM'}"
    return f"{value.hour:02d}:{value.minute:02d}"


def _color(member: Mapping[str, Any], index: int) -> str:
    color = member.get("color")
    return color if isinstance(color, str) and color else PALETTE[index % len(PALETTE)]


def _quantity(item: Mapping[str, Any]) -> str:
    quantity, unit = item.get("quantity"), item.get("unit") or ""
    if quantity is None:
        return unit
    number = int(quantity) if float(quantity).is_integer() else quantity
    return f"{number} {unit}".strip()


def overview(household: Household, now: datetime, language: str = "en") -> dict[str, Any]:
    """Today for a display: events, meals, notes, members with points, tasks, shopping."""
    lang = _lang(language)
    tz = household.tz
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time(), tzinfo=tz)
    end = start + timedelta(days=1)
    today = day.isoformat()

    members = sorted(
        household.records("members"), key=lambda m: (m["kind"] != "adult", m["name"].casefold())
    )
    index = {m["id"]: i for i, m in enumerate(members)}

    # ---- events: all-day first, then by start
    entries: list[tuple[tuple[bool, str], dict[str, Any]]] = []
    for occurrence in agenda.expand(household.records("events"), start, end, tz):
        event = occurrence.event
        who = [index[m] for m in event["participants"] or [] if m in index]
        color = event["color"] or (_color(members[who[0]], who[0]) if who else None)
        starts = occurrence.start
        if isinstance(starts, datetime):
            local = starts.astimezone(tz)
            # an event that began yesterday runs "all day" as far as today is concerned
            label = clock(local.time(), language) if local.date() == day else ""
            sort = (bool(label), local.isoformat())
        else:
            label, sort = "", (False, "")
        entries.append((sort, {"t": label, "s": event["summary"], "c": color or "", "w": who}))
    for item in external_today(household, start, end):
        if "T" in item["start"]:
            local = datetime.fromisoformat(item["start"]).astimezone(tz)
            label = clock(local.time(), language) if local.date() == day else ""
            sort = (bool(label), local.isoformat())
        else:
            label, sort = "", (False, "")
        entries.append((sort, {"t": label, "s": item["s"], "c": "", "w": []}))
    entries.sort(key=lambda e: e[0])
    events = [item for _sort, item in entries]

    # ---- open tasks, with the members they are open for
    tasks = []
    for task in household.records("tasks"):
        if task["done"] or (task["due"] is not None and task["due"] > today):
            continue
        open_for = [index[m["id"]] for m in members if responsible(task, m["id"])]
        if not open_for:
            continue
        tasks.append(
            {
                "id": task["id"],
                "s": task["title"],
                "d": task["due"] or "",
                "p": task["points"] or 0,
                "r": 1 if task["needs_approval"] else 0,
                "o": 1 if task["due"] is not None and task["due"] < today else 0,
                "f": open_for,
            }
        )
    tasks.sort(key=lambda t: (t["d"] == "", t["d"], t["s"].casefold()))

    # ---- shopping: unchecked items, list by list
    lists = []
    items_left = MAX_ITEMS
    by_list: dict[str, list[dict[str, Any]]] = {}
    for item in household.records("shopping_items"):
        if not item["checked"]:
            by_list.setdefault(item["list_id"], []).append(item)
    for shopping_list in sorted(
        household.records("shopping_lists"), key=lambda s: (s["position"] or 0, s["name"])
    ):
        items = sorted(by_list.get(shopping_list["id"], []), key=lambda i: i["position"] or 0)
        if not items or items_left <= 0:
            continue
        lists.append(
            {
                "n": shopping_list["name"],
                "i": [
                    {"id": i["id"], "s": i["name"], "q": _quantity(i)} for i in items[:items_left]
                ],
            }
        )
        items_left -= len(lists[-1]["i"])

    birthdays = [
        _TURNS[lang].format(name=member["name"], age=age)
        for member, _day, age in agenda.birthdays(members, start, end, tz)
    ]
    return {
        "v": FORMAT,
        "date": today,
        "day": day_label(day, language),
        "h12": uses_12h(language),
        "l": LABELS[lang],
        "m": [
            {
                "id": m["id"],
                "n": m["name"],
                "c": _color(m, i),
                "a": m["kind"] == "adult",
                "p": household.balance(m["id"]),
                "o": sum(1 for t in tasks if i in t["f"]),
            }
            for i, m in enumerate(members)
        ],
        "e": events[:MAX_EVENTS],
        "more": max(0, len(events) - MAX_EVENTS),
        "b": birthdays,
        "ml": [
            {"s": meals.slot(m), "t": m["title"], "c": index.get(m["cook"] or "", -1)}
            for m in meals.on_day(household, day)
        ],
        "n": [
            {"t": n["text"][:200], "c": n["color"] or ""}
            for n in meals.notes_on(household, day)[:MAX_NOTES]
        ],
        "t": tasks[:MAX_TASKS],
        "sl": lists,
    }


def encode(data: Mapping[str, Any]) -> str:
    """The compact JSON a display parses."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def complete_op(
    task_id: str, member_id: str, due: str | None, op_id: str, record_id: str
) -> dict[str, Any]:
    """A display's "done" for one task, as an ordinary operation."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "completions",
        "record_id": record_id,
        "fields": {"task_id": task_id, "member_id": member_id, "due": due or None},
    }


def check_op(item_id: str, op_id: str) -> dict[str, Any]:
    """A display ticking off a shopping item."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "shopping_items",
        "record_id": item_id,
        "fields": {"checked": True},
    }
