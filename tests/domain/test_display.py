"""What an ESP32 display shows, and what it may do."""

from __future__ import annotations

from datetime import UTC, datetime
import json

from custom_components.hubbub.domain import Household, Principal, Role, display, new_ulid

from .test_household import put
from .test_notifications import ADMIN, add, at, family


def overview(hh: Household, when: str = "2026-12-15T07:00", language: str = "en") -> dict:
    return display.overview(hh, at(when), language)


def test_today_for_a_display() -> None:
    hh, ids = family()
    add(hh, summary="Swimming", start="2026-12-15T16:30:00", end="2026-12-15T17:30:00",
        participants=[ids["mia"]])  # fmt: skip
    add(hh, summary="Holiday", start="2026-12-15", end="2026-12-16", color="#ff0000")
    add(hh, summary="Tomorrow", start="2026-12-16T08:00:00", end="2026-12-16T09:00:00")
    add(hh, summary="Night shift", start="2026-12-14T22:00:00", end="2026-12-15T06:00:00",
        participants=[ids["tom"]])  # fmt: skip
    dishes, trash, later, done = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    hh.apply(
        [
            put(
                "tasks",
                dishes,
                title="Dishes",
                assignees=[ids["mia"]],
                due="2026-12-15",
                points=5,
                needs_approval=True,
            ),
            put("tasks", trash, title="Trash", assignment="open", due="2026-12-13"),
            put("tasks", later, title="Later", assignees=[ids["anna"]], due="2026-12-20"),
            put("tasks", done, title="Done", assignees=[ids["anna"]]),
        ],
        ADMIN,
    )
    hh.apply([put("completions", new_ulid(), task_id=done, member_id=ids["anna"])], ADMIN)
    groceries, drugstore, empty = new_ulid(), new_ulid(), new_ulid()
    milk, eggs, bought, soap = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    hh.apply(
        [
            put("shopping_lists", groceries, name="Groceries", position=1),
            put("shopping_lists", drugstore, name="Drugstore", position=2),
            put("shopping_lists", empty, name="Hardware", position=0),
            put(
                "shopping_items",
                milk,
                list_id=groceries,
                name="Milk",
                quantity=2,
                unit="l",
                position=2,
            ),
            put("shopping_items", eggs, list_id=groceries, name="Eggs", quantity=1.5, position=1),
            put("shopping_items", bought, list_id=groceries, name="Bread", checked=True),
            put("shopping_items", soap, list_id=drugstore, name="Soap"),
        ],
        ADMIN,
    )

    data = overview(hh)
    assert data["date"] == "2026-12-15"
    assert data["day"] == "Tuesday, December 15"
    assert data["h12"] is True
    # adults first, then children; points and open tasks per member
    assert [(m["n"], m["a"], m["o"]) for m in data["m"]] == [
        ("Anna", True, 1),
        ("Tom", True, 1),
        ("Mia", False, 2),
    ]
    mia = 2
    assert data["m"][mia]["c"].startswith("#")
    # all-day and events that started yesterday first, then by time
    assert [(e["t"], e["s"]) for e in data["e"]] == [
        ("", "Holiday"),
        ("", "Night shift"),
        ("4:30 PM", "Swimming"),
    ]
    swimming = data["e"][2]
    assert swimming["w"] == [mia]
    assert swimming["c"] == data["m"][mia]["c"]
    assert data["e"][0]["c"] == "#ff0000"
    # overdue first; done and future tasks are not shown
    assert [(t["s"], t["o"], t["f"]) for t in data["t"]] == [
        ("Trash", 1, [0, 1, 2]),
        ("Dishes", 0, [mia]),
    ]
    assert data["t"][1] == {
        "id": dishes, "s": "Dishes", "d": "2026-12-15", "p": 5, "r": 1, "o": 0, "f": [mia]
    }  # fmt: skip
    # lists with something to buy, in their order; items in theirs
    assert data["sl"] == [
        {"n": "Groceries", "i": [{"id": eggs, "s": "Eggs", "q": "1.5"},
                                 {"id": milk, "s": "Milk", "q": "2 l"}]},
        {"n": "Drugstore", "i": [{"id": soap, "s": "Soap", "q": ""}]},
    ]  # fmt: skip
    # birthdays: Tom was born on 14 December
    assert overview(hh, "2026-12-14T09:00")["b"] == ["Tom turns 36"]
    assert data["b"] == []

    encoded = display.encode(data)
    assert json.loads(encoded) == data
    assert '": ' not in encoded and '", "' not in encoded  # compact


def test_language() -> None:
    hh, _ids = family()
    add(hh, summary="Swimming", start="2026-12-15T16:30:00", end="2026-12-15T17:30:00")
    german = overview(hh, language="de")
    assert german["day"] == "Dienstag, 15. Dezember"
    assert german["h12"] is False
    assert german["e"][0]["t"] == "16:30"
    assert german["l"]["tasks"] == "Aufgaben"
    assert overview(hh, "2026-12-14T09:00", "de")["b"] == ["Tom wird 36"]
    british = overview(hh, language="en-GB")
    assert british["day"] == "Tuesday 15 December"
    assert british["e"][0]["t"] == "16:30"
    assert set(display.LABELS["de"]) == set(display.LABELS["en"])


def test_a_display_never_approves() -> None:
    hh, ids = family()
    hh.apply([put("members", ids["anna"], kind="adult")], ADMIN)
    hh.set_pin_hash(ids["anna"], "x")  # a PIN does not matter: the display cannot ask for it
    chore, own = new_ulid(), new_ulid()
    hh.apply(
        [
            put(
                "tasks", chore, title="Room", assignees=[ids["mia"]], points=10, needs_approval=True
            ),
            put("tasks", own, title="Taxes", assignees=[ids["anna"]], needs_approval=True),
        ],
        ADMIN,
    )
    op = display.complete_op(chore, ids["mia"], None, new_ulid(), new_ulid())
    [result] = hh.apply([op], Principal(Role.SCREEN, ids["mia"]))
    assert result.status == "applied"
    [completion] = hh.records("completions")
    assert completion["status"] == "pending"
    assert hh.balance(ids["mia"]) == 0

    op = display.complete_op(own, ids["anna"], None, new_ulid(), new_ulid())
    [result] = hh.apply([op], Principal(Role.SCREEN, ids["anna"]))
    assert result.status == "applied"
    assert [c["status"] for c in hh.records("completions")] == ["pending", "pending"]

    # it cannot decide, act for someone else, or plan
    decide = put("completions", completion["id"], status="approved")
    [result] = hh.apply([decide], Principal(Role.SCREEN, ids["anna"]))
    assert result.error == "forbidden"
    other = new_ulid()
    hh.apply([put("tasks", other, title="Feed cat", assignment="open")], ADMIN)
    op = display.complete_op(other, ids["tom"], None, new_ulid(), new_ulid())
    [result] = hh.apply([op], Principal(Role.SCREEN, ids["mia"]))
    assert result.error == "forbidden"
    [result] = hh.apply([put("tasks", new_ulid(), title="Hack")], Principal(Role.SCREEN))
    assert result.error == "forbidden"


def test_check_shopping_item() -> None:
    hh, _ids = family()
    groceries, milk = new_ulid(), new_ulid()
    hh.apply(
        [
            put("shopping_lists", groceries, name="Groceries"),
            put("shopping_items", milk, list_id=groceries, name="Milk"),
        ],
        ADMIN,
    )
    [result] = hh.apply([display.check_op(milk, new_ulid())], Principal(Role.SCREEN))
    assert result.status == "applied"
    assert hh.get("shopping_items", milk)["checked"] is True
    assert overview(hh)["sl"] == []
    # an unknown item is not created
    [result] = hh.apply([display.check_op(new_ulid(), new_ulid())], Principal(Role.SCREEN))
    assert result.status == "rejected"


def test_limits() -> None:
    hh, ids = family()
    groceries = new_ulid()
    hh.apply([put("shopping_lists", groceries, name="Groceries")], ADMIN)
    hh.apply(
        [put("shopping_items", new_ulid(), list_id=groceries, name=f"Item {i}") for i in range(45)]
        + [put("tasks", new_ulid(), title=f"Task {i}", assignees=[ids["mia"]]) for i in range(45)],
        ADMIN,
    )
    for i in range(10):
        add(hh, summary=f"Event {i}", start="2026-12-15", end="2026-12-16")
    data = overview(hh)
    assert len(data["sl"][0]["i"]) == display.MAX_ITEMS
    assert len(data["t"]) == display.MAX_TASKS
    assert len(data["e"]) == display.MAX_EVENTS
    assert data["more"] == 2
    assert len(display.encode(data).encode()) < 12_000


def test_clock_and_day_labels() -> None:
    assert display.clock(datetime(2026, 1, 1, 0, 5, tzinfo=UTC).time(), "en") == "12:05 AM"
    assert display.clock(datetime(2026, 1, 1, 12, 0, tzinfo=UTC).time(), "en") == "12:00 PM"
    assert display.clock(datetime(2026, 1, 1, 9, 7, tzinfo=UTC).time(), "de-CH") == "09:07"
    assert display.day_label(at("2026-03-01T00:00").date(), "de") == "Sonntag, 1. März"
