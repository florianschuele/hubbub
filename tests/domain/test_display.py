"""What an ESP32 display shows, and what it may do."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
from pathlib import Path
import re

import pytest

from custom_components.hubbub.domain import (
    Household,
    Principal,
    RequestError,
    Role,
    display,
    new_ulid,
    pin,
)

from .test_household import put
from .test_notifications import ADMIN, add, at, family

ROOT = Path(__file__).parents[2]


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
    # (a chore with a picture carries it and its color; one that does not repeat,
    # for whom it is and its day in words, so a display can change it)
    assert data["t"][1] == {
        "id": dishes, "s": "Dishes", "d": "2026-12-15", "p": 5, "r": 1, "o": 0, "f": [mia],
        "e": "🍽", "k": "#e8eaed", "x": [mia], "dl": "Today",
    }  # fmt: skip
    # lists with something to buy, in their order; items in the shop's (by their group,
    # "g", an index into "ai"), then in theirs (things with a picture to tap carry it)
    assert data["sl"] == [
        {"id": groceries, "n": "Groceries",
         "i": [{"id": eggs, "s": "Eggs", "q": "1.5", "g": 6, "e": "🥚"},
               {"id": milk, "s": "Milk", "q": "2 l", "g": 6, "e": "🥛"}]},
        {"id": drugstore, "n": "Drugstore",
         "i": [{"id": soap, "s": "Soap", "q": "", "g": 7, "e": "🧼"}]},
    ]  # fmt: skip
    assert data["ai"][6] == "Milk products" and data["ai"][-1] == "Other"
    # a display can add to every list, also the empty one
    assert [entry["n"] for entry in data["add"]["l"]] == ["Hardware", "Groceries", "Drugstore"]
    assert data["add"]["l"][1]["id"] == groceries
    assert ["🥛", "Milk", "#8ecae6"] in data["add"]["q"]
    assert data["add"]["kb"] == "en"
    # birthdays: Tom was born on 14 December
    assert overview(hh, "2026-12-14T09:00")["b"] == ["Tom turns 36"]
    assert data["b"] == []

    encoded = display.encode(data)
    assert json.loads(encoded) == data
    assert '": ' not in encoded and '", "' not in encoded  # compact


def test_the_week_ahead() -> None:
    hh, ids = family()
    # Saturday 12 December 2026; Tom's birthday is on Monday
    add(hh, summary="Today", start="2026-12-12T10:00:00", end="2026-12-12T11:00:00")
    add(hh, summary="Swimming", start="2026-12-13T16:30:00", end="2026-12-13T17:30:00",
        participants=[ids["mia"]])  # fmt: skip
    add(hh, summary="Trip", start="2026-12-13", end="2026-12-16")  # Sunday to Tuesday
    add(hh, summary="Next week", start="2026-12-19T08:00:00", end="2026-12-19T09:00:00")
    for hour in range(8, 15):
        add(hh, summary=f"Lesson {hour}", start=f"2026-12-17T{hour:02d}:00:00",
            end=f"2026-12-17T{hour:02d}:45:00")  # fmt: skip

    data = overview(hh, "2026-12-12T07:00")
    week = data["w"]
    assert [d["l"] for d in week] == [
        "Today", "Tomorrow", "Mon 12/14", "Tue 12/15", "Wed 12/16", "Thu 12/17", "Fri 12/18"
    ]  # fmt: skip
    # Hubbub's own events that do not repeat carry what a display needs to change
    # them, on the day they start: the id, the time and the participants (and,
    # like every timed event, the minutes it takes on the day's clock)
    [today] = week[0]["e"]
    assert today == {
        "t": "10:00 AM",
        "s": "Today",
        "c": "",
        "w": [],
        "g": [600, 660],
        "id": today["id"],
        "at": "10:00",
    }
    assert [e["s"] for e in data["e"]] == ["Today"]
    # all-day first; an event over several days is on each of them
    mia = data["m"][2]
    assert [{k: v for k, v in e.items() if k != "id"} for e in week[1]["e"]] == [
        {"t": "", "s": "Trip", "c": "", "w": [], "at": ""},
        {"t": "4:30 PM", "s": "Swimming", "c": mia["c"], "w": [2], "g": [990, 1050], "at": "16:30"},
    ]
    # on the days after its first, an event is only shown
    assert week[2]["e"] == [{"t": "", "s": "Trip", "c": ""}]
    assert [e["s"] for e in week[3]["e"]] == ["Trip"]
    assert week[4]["e"] == []
    assert (week[2]["b"], week[3]["b"]) == (["Tom turns 36"], [])
    # a full day shows the first few and says how many more there are
    assert [e["s"] for e in week[5]["e"]] == [f"Lesson {hour}" for hour in range(8, 13)]
    assert week[5]["more"] == 2
    assert all(d["more"] == 0 for d in week[:5])
    # the seventh day is the last: Saturday week is not shown
    assert week[6]["e"] == []

    german = overview(hh, "2026-12-12T07:00", "de")["w"]
    assert [d["l"] for d in german][:3] == ["Heute", "Morgen", "Mo 14.12."]
    assert german[1]["e"][1]["t"] == "16:30"
    assert german[2]["b"] == ["Tom wird 36"]
    british = overview(hh, "2026-12-12T07:00", "en-GB")["w"]
    assert british[2]["l"] == "Mon 14/12"


def test_events_on_the_clock() -> None:
    """Timed events carry their minutes on the day, for a display's time grid."""
    hh, ids = family()
    add(hh, summary="Night shift", start="2026-12-14T22:00:00", end="2026-12-15T06:00:00",
        participants=[ids["tom"]])  # fmt: skip
    add(hh, summary="Party", start="2026-12-15T20:00:00", end="2026-12-16T01:00:00",
        participants=[ids["anna"], ids["tom"]])  # fmt: skip
    add(hh, summary="Away", start="2026-12-14T12:00:00", end="2026-12-16T12:00:00")
    add(hh, summary="Holiday", start="2026-12-15", end="2026-12-16")
    add(hh, summary="Call", start="2026-12-15T09:00:00", end="2026-12-15T09:00:00")
    calendar = new_ulid()
    hh.apply([put("external_calendars", calendar, entity_id="calendar.school")], ADMIN)
    tz = hh.tz
    hh.mirror_external(
        calendar,
        [
            {
                "summary": "School concert",
                "start": datetime(2026, 12, 15, 18, 0, tzinfo=tz).isoformat(),
                "end": datetime(2026, 12, 15, 19, 30, tzinfo=tz).isoformat(),
            },
            {"summary": "Project week", "start": "2026-12-14", "end": "2026-12-19"},
        ],
    )
    data = overview(hh)
    spans = {e["s"]: e.get("g") for e in data["e"]}
    assert spans == {
        "Night shift": [0, 360],  # began the day before
        "Party": [1200, 1440],  # goes on past midnight
        "Away": None,  # the whole day: with the all-day events
        "Holiday": None,
        "Call": [540, 540],
        "School concert": [1080, 1170],  # other calendars' events too
        "Project week": None,
    }
    # in the week too, with who takes part even where it cannot be changed
    tomorrow = {e["s"]: e for e in data["w"][1]["e"]}
    assert tomorrow["Party"]["g"] == [0, 60]
    assert tomorrow["Party"]["w"] == [0, 1]
    assert "id" not in tomorrow["Party"]
    assert "w" not in tomorrow["Away"]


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


def test_add_shopping_item() -> None:
    hh, _ids = family()
    assert "add" not in overview(hh)  # no list, nowhere to add to
    groceries, bread = new_ulid(), new_ulid()
    hh.apply(
        [
            put("shopping_lists", groceries, name="Groceries"),
            put("shopping_items", bread, list_id=groceries, name="Bread", position=4),
        ],
        ADMIN,
    )
    screen = Principal(Role.SCREEN)

    def add_item(name: str, list_id: str = groceries) -> dict:
        op = display.add_item_op(hh, list_id, name, new_ulid(), new_ulid())
        [result] = hh.apply([op], screen)
        return {"op": op, "status": result.status, "error": result.error}

    added = add_item("  Bananas ")
    assert added["status"] == "applied"
    banana = hh.get("shopping_items", added["op"]["record_id"])
    # trimmed, at the end of the list, and nobody's in particular
    assert (banana["name"], banana["position"], banana["checked"]) == ("Bananas", 5, False)
    assert banana["added_by"] is None

    def shown(item_id: str) -> dict:
        return next(i for i in overview(hh)["sl"][0]["i"] if i["id"] == item_id)

    # first in the list: fruit comes before bread in the shop
    assert overview(hh)["sl"][0]["i"][0] == {
        "id": banana["id"],
        "s": "Bananas",
        "q": "",
        "g": 0,
        "e": "🍌",
    }

    # who tapped their face first is who added it, and the display shows them
    members = overview(hh)["m"]
    mia = next(i for i, m in enumerate(members) if m["n"] == "Mia")
    op = display.add_item_op(hh, groceries, "Chocolate", new_ulid(), new_ulid())
    hh.apply([op], Principal(Role.SCREEN, members[mia]["id"]))
    assert hh.get("shopping_items", op["record_id"])["added_by"] == members[mia]["id"]
    assert overview(hh)["sl"][0]["i"][-1]["b"] == mia
    hh.apply(
        [
            {
                "id": new_ulid(),
                "type": "delete",
                "collection": "shopping_items",
                "record_id": op["record_id"],
            }
        ],
        ADMIN,
    )

    # the same thing again is not added twice, whatever the capitals
    for name in ("Bananas", "bananas", "Bread"):
        with pytest.raises(RequestError, match="already_there"):
            add_item(name)
    assert len(hh.records("shopping_items")) == 2

    # something that was bought comes back instead of being added again, by whoever
    # put it back (the admin added it at first)
    hh.apply([put("shopping_items", bread, added_by=members[0]["id"])], Principal(Role.SYSTEM))
    assert shown(bread)["b"] == 0
    hh.apply([display.check_op(bread, new_ulid())], screen)
    again = display.add_item_op(hh, groceries, "bread", new_ulid(), new_ulid())
    hh.apply([again], Principal(Role.SCREEN, members[mia]["id"]))
    assert again["record_id"] == bread
    assert hh.get("shopping_items", bread)["checked"] is False
    # needed again, so at the end like something new (of its group)
    assert shown(bread) == {"id": bread, "s": "Bread", "q": "", "g": 1, "e": "🍞", "b": mia}
    assert hh.get("shopping_items", bread)["position"] == 6
    assert len(hh.records("shopping_items")) == 2

    # bought once and on the list again (the app allows that): the open one counts,
    # however the app spelled it, and the bought one stays bought
    old, new = new_ulid(), new_ulid()
    hh.apply(
        [
            put("shopping_items", old, list_id=groceries, name="Rice", checked=True),
            put("shopping_items", new, list_id=groceries, name="rice ", position=9),
        ],
        ADMIN,
    )
    with pytest.raises(RequestError, match="already_there"):
        add_item("Rice")
    assert hh.get("shopping_items", old)["checked"] is True

    for name in ("", "   ", "x" * 61):
        with pytest.raises(RequestError, match="invalid:name"):
            add_item(name)
    # a list that does not exist is refused by the household itself
    assert add_item("Milk", new_ulid())["status"] == "rejected"
    assert len(hh.records("shopping_items")) == 4  # bread, bananas and the rice twice


def test_pictures() -> None:
    emoji = [e for e, _en, _de, _color in display.QUICK_ITEMS]
    assert len(set(emoji)) == len(emoji)
    assert display.icon(" milch ") == display.icon("Milk") == "🥛"
    assert display.icon("Äpfel") == "🍎"
    assert display.icon("Screws") == ""
    hh, _ids = family()
    hh.apply([put("shopping_lists", new_ulid(), name="Liste")], ADMIN)
    german = overview(hh, language="de")["add"]
    assert ["🍌", "Bananen", "#f6d32d"] in german["q"]
    assert german["kb"] == "de"
    assert all(re.fullmatch("#[0-9a-f]{6}", c) for _e, _n, c in german["q"])
    assert set(display.LABELS["de"]) == set(display.LABELS["en"])

    # the display's icon font must hold every picture Hubbub can send
    package = (ROOT / "esphome/packages/hubbub-display.yaml").read_text()
    glyphs = "".join(
        re.findall(
            r'"([^"]+)"', package.split("# pictures:start", 1)[1].split("# pictures:end", 1)[0]
        )
    )
    chores = [e for e, _color, _words in display.TASK_PICTURES]
    rewards = [e for e, _color in display.REWARD_PICTURES]
    assert len(set(chores)) == len(chores)
    assert len(set(rewards)) == len(rewards)
    assert set(glyphs) == set(emoji) | set(chores) | set(rewards)
    # ESPHome refuses a glyph listed twice
    assert len(set(glyphs)) == len(glyphs)
    # one glyph each: no joined or colored variants, which the font could not draw
    assert all(len(e) == 1 for e in emoji + chores + rewards)
    colors = [c for _e, c, _words in display.TASK_PICTURES] + [
        c for _e, c in display.REWARD_PICTURES
    ]
    assert all(re.fullmatch("#[0-9a-f]{6}", color) for color in colors)


def test_the_app_offers_the_same_pictures() -> None:
    """The app's picture choosers offer exactly the server's pictures, in order."""
    source = (ROOT / "frontend/src/data/pictures.ts").read_text()

    def listed(name: str) -> list[str]:
        found = re.search(rf"export const {name}\b[^=]*=\s*\[(.*?)\];", source, re.DOTALL)
        assert found, name
        return re.findall(r'"([^"]+)"', found.group(1))

    assert listed("TASK_PICTURES") == [e for e, _color, _words in display.TASK_PICTURES]
    assert listed("REWARD_PICTURES") == [e for e, _color in display.REWARD_PICTURES]


def test_the_wall_offers_the_same_things_to_buy() -> None:
    """The wall's pictures for the shopping list are the display's, in order."""
    source = (ROOT / "frontend/src/data/shopping.ts").read_text()
    found = re.search(r"export const QUICK_ITEMS\b[^=]*=\s*\[(.*?)\n\];", source, re.DOTALL)
    assert found
    rows = re.findall(r'\["([^"]+)", "([^"]+)", "([^"]+)", "([^"]+)"\]', found.group(1))
    assert tuple(rows) == display.QUICK_ITEMS


def test_task_pictures() -> None:
    picture = display.task_picture
    # whole words in either language, whatever the capitals
    assert picture("Zähne putzen") == picture("Brush your TEETH") == ("🪥", "#8ecae6")
    assert picture("Müll rausbringen")[0] == picture("Take out the trash")[0] == "🗑"
    assert picture("Mülleimer leeren")[0] == "🗑"
    # a word with * stands for every word that begins so
    assert picture("Hausaufgabenheft einpacken")[0] == "📚"
    assert picture("Katzenklo")[0] == "🐱"
    # the more particular picture wins
    assert picture("Zimmer saugen")[0] == "🧹"
    assert picture("Zimmer aufräumen")[0] == "🧸"
    assert picture("Bettwäsche wechseln")[0] == "🧺"
    assert picture("Bett machen")[0] == "🛏"
    # no guessing from parts of words
    assert picture("Tablet time") is None  # not a table
    assert picture("Tischtennis") is None
    assert picture("Hundert Schritte") is None  # not a dog
    assert picture("Steuererklärung") is None
    assert picture("") is None

    hh, ids = family()
    teeth, taxes = new_ulid(), new_ulid()
    hh.apply(
        [
            put("tasks", teeth, title="Zähne putzen", assignees=[ids["mia"]]),
            put("tasks", taxes, title="Steuererklärung", assignees=[ids["anna"]]),
        ],
        ADMIN,
    )
    shown = {t["id"]: t for t in overview(hh)["t"]}
    assert (shown[teeth]["e"], shown[teeth]["k"]) == ("🪥", "#8ecae6")
    assert "e" not in shown[taxes] and "k" not in shown[taxes]


def test_chosen_pictures() -> None:
    picture = display.task_picture
    # the picture chosen in the app wins over the title
    assert picture("Zähne putzen", "🐶") == ("🐶", "#c68b59")
    assert picture("Steuererklärung", "🧹") == ("🧹", "#e0a458")
    # any picture the display can draw, in the color it has elsewhere; a chore's own first
    assert picture("Swimming", "🏊") == ("🏊", "#4fa3d1")
    assert picture("Milk the cow", "🥛") == ("🥛", "#8ecae6")
    assert picture("Fish food", "🐟") == ("🐟", "#8ecae6")  # not the shopping item's blue
    # with the variation selector some keyboards add, without stray spaces
    assert picture("Something", " 🗑\ufe0f ") == ("🗑", "#9aa0a6")
    # what the display cannot draw falls back to the guess
    assert picture("Zähne putzen", "🦄") == ("🪥", "#8ecae6")
    assert picture("Zähne putzen", "mdi:broom") == ("🪥", "#8ecae6")
    assert picture("Steuererklärung", "👨‍👩‍👧") is None
    assert picture("Zähne putzen", "") == picture("Zähne putzen", None) == ("🪥", "#8ecae6")

    reward = display.reward_picture
    assert reward("🍦") == ("🍦", "#ffc8dd")
    assert reward("🧸") == ("🧸", "#c68b59")
    assert reward("🪥") == ("🪥", "#8ecae6")  # a chore's picture is fine too
    assert reward("🦄") is None
    assert reward(None) is None
    assert reward("") is None

    hh, ids = family()
    teeth, taxes, swim = new_ulid(), new_ulid(), new_ulid()
    hh.apply(
        [
            put("tasks", teeth, title="Zähne putzen", icon="🦄", assignees=[ids["mia"]]),
            put("tasks", taxes, title="Steuererklärung", icon="📬", assignees=[ids["anna"]]),
            put("tasks", swim, title="Schwimmen", icon="🏊", assignees=[ids["mia"]]),
        ],
        ADMIN,
    )
    shown = {t["id"]: t for t in overview(hh)["t"]}
    assert (shown[teeth]["e"], shown[teeth]["k"]) == ("🪥", "#8ecae6")
    assert (shown[taxes]["e"], shown[taxes]["k"]) == ("📬", "#3f88c5")
    assert (shown[swim]["e"], shown[swim]["k"]) == ("🏊", "#4fa3d1")
    # cleared in the app: the guess again
    hh.apply([put("tasks", taxes, icon=None)], ADMIN)
    assert "e" not in {t["id"]: t for t in overview(hh)["t"]}[taxes]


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


def test_display_pin_helpers() -> None:
    stored = pin.hash_pin("2468")
    salt, iterations = pin.pin_parameters(stored) or ("", 0)
    assert iterations == 60_000 and stored.split("$")[2] == salt
    for broken in (None, "", "plain", "md5$1$00$00", "pbkdf2_sha256$x$00$" + "00" * 32):
        assert pin.pin_parameters(broken) is None
    # the display derives the stored hash from the typed PIN and signs the number with it
    key = hashlib.pbkdf2_hmac("sha256", b"2468", bytes.fromhex(salt), iterations)
    expected = hmac.new(key, b"n0|m1|t2", hashlib.sha256).hexdigest()
    assert pin.display_proof(stored, "n0", "m1", "t2") == expected
    assert pin.display_proof(stored, "n1", "m1", "t2") != expected
    assert pin.display_proof("nonsense", "n0", "m1", "t2") is None


def test_add_ops_from_a_display() -> None:
    hh, ids = family()
    today = hh.today()
    note = display.add_note_op(hh, "  Frohe   Weihnachten ", "", "o", "r")
    assert note["fields"] == {"text": "Frohe Weihnachten", "color": "#fff3b0", "position": 1}
    for text, color in (("", ""), ("x" * 121, ""), ("ok", "#123456")):
        with pytest.raises(RequestError):
            display.add_note_op(hh, text, color, "o", "r")

    task = display.add_task_op(hh, "Feed the cat", ids["mia"], "", "o", "r")
    assert task["fields"] == {
        "title": "Feed the cat",
        "assignees": [ids["mia"]],
        "assignment": "fixed",
    }
    for members, due in (("nobody", ""), (ids["mia"], "2026-13-01"), (ids["mia"], "soon")):
        with pytest.raises(RequestError):
            display.add_task_op(hh, "x", members, due, "o", "r")
    late = (today + timedelta(days=display.MAX_DAYS_AHEAD + 1)).isoformat()
    with pytest.raises(RequestError, match="invalid:due"):
        display.add_task_op(hh, "x", "", late, "o", "r")

    event = display.add_event_op(hh, "Dentist", today.isoformat(), "08:05", "", "o", "r")
    assert event["fields"]["start"] == f"{today.isoformat()}T08:05:00"
    assert event["fields"]["end"] == f"{today.isoformat()}T09:05:00"
    for at_time in ("8:05", "24:00", "0805", "08:05:00", "noon"):
        with pytest.raises(RequestError, match="invalid:time"):
            display.add_event_op(hh, "x", today.isoformat(), at_time, "", "o", "r")
    # the household applies them like the app's own
    ops = [
        display.add_note_op(hh, "Hi", "", new_ulid(), new_ulid()),
        display.add_task_op(hh, "Feed the cat", ids["mia"], "", new_ulid(), new_ulid()),
        display.add_event_op(hh, "Dentist", today.isoformat(), "", "", new_ulid(), new_ulid()),
    ]
    assert [r.status for r in hh.apply(ops, ADMIN)] == ["applied"] * 3


def test_meal_ops_from_a_display() -> None:
    """An adult plans a meal: title, day, which meal and who cooks; or changes one."""
    hh, ids = family()
    today = hh.today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    meal = display.add_meal_op(hh, "  Pumpkin   soup ", tomorrow, "lunch", ids["mia"], "o", "r")
    assert meal["collection"] == "meals"
    assert meal["fields"] == {
        "title": "Pumpkin soup",
        "date": tomorrow,
        "slot": "lunch",
        "cook": ids["mia"],
    }
    assert (
        display.add_meal_op(hh, "Pizza", tomorrow, "dinner", "", "o", "r")["fields"]["cook"] is None
    )
    late = (today + timedelta(days=display.MAX_DAYS_AHEAD + 1)).isoformat()
    for title, day, slot, cook, error in (
        ("", tomorrow, "lunch", "", "invalid:title"),
        ("x" * (display.MAX_TITLE + 1), tomorrow, "lunch", "", "invalid:title"),
        ("Soup", late, "lunch", "", "invalid:date"),
        ("Soup", "soon", "lunch", "", "invalid:date"),
        ("Soup", tomorrow, "brunch", "", "invalid:slot"),
        ("Soup", tomorrow, "", "", "invalid:slot"),
        ("Soup", tomorrow, "lunch", "nobody", "invalid:cook"),
    ):
        with pytest.raises(RequestError, match=error):
            display.add_meal_op(hh, title, day, slot, cook, "o", "r")

    meal_id = new_ulid()
    [result] = hh.apply(
        [display.add_meal_op(hh, "Soup", tomorrow, "lunch", "", new_ulid(), meal_id)], ADMIN
    )
    assert result.status == "applied"
    hh.apply(
        [put("meals", meal_id, ingredients="1 pumpkin", url="https://example.org/soup")], ADMIN
    )
    changed = display.edit_meal_op(
        hh, meal_id, "Stew", today.isoformat(), "dinner", ids["mia"], new_ulid()
    )
    assert changed["fields"] == {
        "title": "Stew",
        "date": today.isoformat(),
        "slot": "dinner",
        "cook": ids["mia"],
    }
    hh.apply([changed], ADMIN)
    stored = hh.get("meals", meal_id)
    # what the display does not show stays
    assert (stored["title"], stored["ingredients"], stored["url"]) == (
        "Stew",
        "1 pumpkin",
        "https://example.org/soup",
    )
    assert display.edit_meal_op(hh, meal_id, "  ", "", "", "", "o3") == {
        "id": "o3",
        "type": "delete",
        "collection": "meals",
        "record_id": meal_id,
    }
    with pytest.raises(RequestError, match="invalid:meal"):
        display.edit_meal_op(hh, "unknown", "", "", "", "", "o4")
    assert "meal" in overview(hh, "2026-12-12T07:00")["can"]


def test_week_days_carry_their_date() -> None:
    hh, _ids = family()
    data = overview(hh, "2026-12-12T07:00")
    assert [d["d"] for d in data["w"]][:2] == ["2026-12-12", "2026-12-13"]
    assert data["kb"] == "en" and data["nc"][0] == "#fff3b0"
    assert data["pin"] == {"n": "", "a": [], "r": {}}


def test_display_request_signature() -> None:
    stored = pin.hash_pin("2468")
    salt, iterations = pin.pin_parameters(stored) or ("", 0)
    key = hashlib.pbkdf2_hmac("sha256", b"2468", bytes.fromhex(salt), iterations)
    # what the firmware signs: tag|number|action, then every field as |length:text
    message = "t|3|add_task|5:Katze|0:|10:2026-12-18"
    expected = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    assert pin.display_request(stored, "t", 3, "add_task", ["Katze", "", "2026-12-18"]) == expected
    # the lengths keep fields apart, and they count bytes
    moved = pin.display_request(stored, "t", 3, "add_task", ["Katze|0:", "", "2026-12-18"])
    assert moved != expected
    umlaut = "t|1|add_task|5:Müll|0:|0:"  # ü is two bytes
    assert (
        pin.display_request(stored, "t", 1, "add_task", ["Müll", "", ""])
        == hmac.new(key, umlaut.encode(), hashlib.sha256).hexdigest()
    )
    assert pin.display_request("nonsense", "t", 1, "add_task", []) is None


def test_dates_at_the_edges_of_time_break_nothing() -> None:
    """Saved before 1.8.1, or mirrored from another calendar (security review 2, G4).

    Year 1 in a zone east of UTC, or 9999-12-31 moved into the household's
    zone, overflow; the display's data stopped for everyone.
    """
    hh, _ids = family()
    add(hh, summary="Swimming", start="2026-12-15T16:30:00", end="2026-12-15T17:30:00")
    old = add(hh, summary="Old", start="2026-12-15T10:00:00", end="2026-12-15T11:00:00")
    hh._records["events"][old].update(
        start="0001-01-01T00:00:00", end="2100-01-01T00:00:00", tz="Etc/GMT-14"
    )
    calendar_id = new_ulid()
    [result] = hh.apply([put("external_calendars", calendar_id, entity_id="calendar.x")], ADMIN)
    assert result.status == "applied"
    far = {"summary": "Far", "start": "2026-12-15T08:00:00+00:00"} | {
        "end": "9999-12-31T23:59:59+00:00"
    }
    assert hh.mirror_external(calendar_id, [far]) is False  # left out
    near = {**far, "summary": "Near", "end": "2026-12-15T09:00:00+00:00"}
    all_day = {"summary": "All day", "start": "2026-12-15", "end": "2026-12-16"}
    assert hh.mirror_external(calendar_id, [near, all_day]) is True
    for record in hh._records["external_events"].values():  # as 1.8.0 stored them
        record["end"] = "9999-12-31" if record.get("summary") == "All day" else far["end"]
    text = json.dumps(overview(hh))
    assert "Swimming" in text and "Old" not in text
