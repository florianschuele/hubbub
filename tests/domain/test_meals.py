"""The meal plan, ingredients on the shopping list, and the pinboard."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import pytest

from custom_components.hubbub.domain import Household, Principal, Role, display, meals, new_ulid

from .test_household import delete, put
from .test_notifications import ADMIN, at, family

CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "ingredients.json").read_text())
WALL = Principal(Role.DISPLAY)


@pytest.mark.parametrize(("line", "name", "quantity", "unit"), CASES)
def test_ingredient_lines(line: str, name: str | None, quantity: float | None, unit: str | None):
    """The same cases run against the app's parser (frontend/src/data/meals.test.ts)."""
    parsed = meals.parse_ingredient(line)
    if name is None:
        assert parsed is None
    else:
        assert parsed == meals.Ingredient(name, quantity, unit)


def plan(hh: Household, principal: Principal = ADMIN, **fields: object) -> tuple[str, str]:
    meal_id = new_ulid()
    [result] = hh.apply([put("meals", meal_id, **fields)], principal)
    return meal_id, result.error or result.status


def test_a_week_of_meals() -> None:
    hh, ids = family()
    lunch, _ = plan(hh, date="2026-12-15", slot="lunch", title="Soup")
    dinner, _ = plan(hh, date="2026-12-15", title="Pasta", cook=ids["tom"])
    breakfast, _ = plan(hh, date="2026-12-15", slot="breakfast", title="Porridge")
    plan(hh, date="2026-12-16", title="Pizza")
    day = meals.on_day(hh, date(2026, 12, 15))
    assert [m["title"] for m in day] == ["Porridge", "Soup", "Pasta"]
    assert meals.main_meal(day)["id"] == dinner  # type: ignore[index]
    assert meals.main_meal(day[:2])["id"] == lunch  # type: ignore[index]
    assert meals.main_meal(day[:1])["id"] == breakfast  # type: ignore[index]
    assert meals.main_meal([]) is None
    assert hh.get("meals", dinner)["created_by"] is None  # admin without a member  # type: ignore[index]


def test_who_may_plan() -> None:
    hh, ids = family()
    mia = Principal(Role.MEMBER, ids["mia"])
    meal_id, status = plan(hh, mia, date="2026-12-15", title="Pancakes")
    assert status == "applied"
    assert hh.get("meals", meal_id)["created_by"] == ids["mia"]  # type: ignore[index]
    assert plan(hh, WALL, date="2026-12-15", title="Cake")[1] == "forbidden"
    assert plan(hh, Principal(Role.SCREEN), date="2026-12-15", title="Cake")[1] == "forbidden"
    assert plan(hh, date="2026-12-15")[1] == "required:title"
    assert plan(hh, date="2026-12-15", title="Stew", slot="brunch")[1] == "invalid:slot"


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://example.com/recipe?id=3", True),
        ("http://chefkoch.de/rezepte/123", True),
        ("https://example.com", True),
        ("javascript:alert(1)", False),
        ("ftp://example.com/x", False),
        ("https://user:pw@example.com/", False),
        ("https://exa mple.com/", False),
        ("example.com", False),
    ],
)
def test_recipe_links_are_web_links(url: str, ok: bool) -> None:
    hh, _ids = family()
    _meal_id, status = plan(hh, date="2026-12-15", title="Pasta", url=url)
    assert (status == "applied") is ok


def test_ingredients_go_to_the_list() -> None:
    hh, _ids = family()
    groceries, other = new_ulid(), new_ulid()
    milk, bought = new_ulid(), new_ulid()
    hh.apply(
        [
            put("shopping_lists", groceries, name="Groceries"),
            put("shopping_lists", other, name="Hardware"),
            put("shopping_items", milk, list_id=groceries, name="MILK"),
            put("shopping_items", bought, list_id=groceries, name="Onion", checked=True),
            put("shopping_items", new_ulid(), list_id=other, name="Pasta"),
        ],
        ADMIN,
    )
    meal_id, _ = plan(
        hh,
        date="2026-12-15",
        title="Pasta",
        ingredients="500 g pasta\n\n- 1 onion\n200 ml milk\nsalt\nSalt\n",
    )
    meal = hh.get("meals", meal_id)
    assert meal is not None
    ops, skipped = meals.shopping_ops(hh, meal, groceries)
    # milk is on the list already; the checked onion does not count; "Salt" twice once
    assert skipped == 2
    assert [op["fields"] for op in ops] == [
        {"list_id": groceries, "name": "pasta", "quantity": 500, "unit": "g"},
        {"list_id": groceries, "name": "onion", "quantity": 1},
        {"list_id": groceries, "name": "salt"},
    ]
    results = hh.apply(ops, ADMIN)
    assert {r.status for r in results} == {"applied"}
    # twice is harmless
    assert meals.shopping_ops(hh, meal, groceries) == ([], 5)


def test_long_ingredient_lists_are_capped() -> None:
    hh, _ids = family()
    lines = "\n".join(f"item {n}" for n in range(60))
    meal_id, _ = plan(hh, date="2026-12-15", title="Party", ingredients=lines)
    meal = hh.get("meals", meal_id)
    assert meal is not None
    assert len(meals.ingredients(meal)) == meals.MAX_INGREDIENTS


def test_removing_the_cook() -> None:
    hh, ids = family()
    meal_id, _ = plan(hh, date="2026-12-15", title="Pasta", cook=ids["tom"])
    hh.apply([delete("members", ids["tom"])], ADMIN)
    assert hh.get("meals", meal_id)["cook"] is None  # type: ignore[index]


def test_the_pinboard() -> None:
    hh, _ids = family()
    old, keep, short = new_ulid(), new_ulid(), new_ulid()
    results = hh.apply(
        [
            put("notes", old, text="Dentist card", until="2026-12-14"),
            put("notes", keep, text="Wifi: hubbub123"),
            put("notes", short, text="Lea sleeps over", until="2026-12-15", color="#f6ae2d"),
        ],
        WALL,
    )
    assert {r.status for r in results} == {"applied"}
    shown = meals.notes_on(hh, date(2026, 12, 15))
    assert [n["text"] for n in shown] == ["Lea sleeps over", "Wifi: hubbub123"]
    assert [n["text"] for n in meals.notes_on(hh, date(2026, 12, 16))] == ["Wifi: hubbub123"]
    [result] = hh.apply([put("notes", new_ulid(), text="")], WALL)
    assert result.status == "rejected"
    [result] = hh.apply([put("notes", new_ulid(), text="x" * 501)], WALL)
    assert result.status == "rejected"


def test_the_display_shows_meals_and_notes() -> None:
    hh, ids = family()
    plan(hh, date="2026-12-15", title="Pasta", cook=ids["tom"])
    plan(hh, date="2026-12-15", slot="lunch", title="Soup")
    plan(hh, date="2026-12-16", title="Pizza")
    hh.apply([put("notes", new_ulid(), text="Swim bag!")], ADMIN)
    data = display.overview(hh, at("2026-12-15T07:00"), "de")
    tom = next(i for i, m in enumerate(data["m"]) if m["n"] == "Tom")
    assert [{k: v for k, v in m.items() if k != "id"} for m in data["ml"]] == [
        {"s": "lunch", "t": "Soup", "c": -1, "z": 0},
        {"s": "dinner", "t": "Pasta", "c": tom, "z": 0},
    ]
    # the week shows each day's meals the same way
    assert [m["t"] for m in data["w"][0]["ml"]] == ["Soup", "Pasta"]
    assert [m["t"] for m in data["w"][1]["ml"]] == ["Pizza"]
    assert data["l"]["dinner"] == "Abend"
    assert [{k: v for k, v in n.items() if k != "id"} for n in data["n"]] == [
        {"t": "Swim bag!", "c": ""}
    ]
