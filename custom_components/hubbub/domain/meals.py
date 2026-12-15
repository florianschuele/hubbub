"""The meal plan and the pinboard.

Meals belong to a day and a slot (breakfast, lunch, dinner, snack; empty
means dinner). Ingredients are free text, one per line; when they go to a
shopping list, a leading amount ("500 g", "1,5 l", "2", "½") becomes the
item's quantity and unit. The app does the same in
``frontend/src/data/meals.ts`` (same rules, same test cases).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
import re
from typing import Any

from .household import Household
from .ids import new_ulid

SLOTS = ("breakfast", "lunch", "dinner", "snack")
MAX_INGREDIENTS = 40
# Units the parser recognizes after an amount (lower case; English and German).
UNITS = frozenset(
    {
        "g", "kg", "mg", "ml", "cl", "dl", "l",
        "tsp", "tbsp", "cup", "cups", "oz", "lb", "lbs", "pinch", "can", "cans", "pack", "packs",
        "tl", "el", "prise", "prisen", "dose", "dosen", "pck", "pck.", "pkg", "packung",
        "packungen", "bund", "becher", "glas", "gläser", "stück", "stk", "stk.", "zehe", "zehen",
        "scheibe", "scheiben", "pcs", "x",
        "clove", "cloves", "slice", "slices", "bunch", "jar", "jars", "tin", "tins", "bottle",
        "bottles", "flasche", "flaschen",
    }
)  # fmt: skip
_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}
# "500", "1,5", "1/2", "1 1/2", "1½", "½"
_AMOUNT = re.compile(r"^(\d+(?:[.,]\d+)?(?:\s+\d+/\d+|\s*/\s*\d+|\s?[½¼¾⅓⅔])?|[½¼¾⅓⅔])")
_BULLET = re.compile(r"^\s*(?:[-*•·]|\d+[.)])\s+")


@dataclass(frozen=True)
class Ingredient:
    """One line of a meal's ingredients."""

    name: str
    quantity: float | None = None
    unit: str | None = None


def slot(meal: Mapping[str, Any]) -> str:
    """The meal's slot (empty means dinner)."""
    value = meal.get("slot")
    return value if value in SLOTS else "dinner"


def on_day(household: Household, day: date) -> list[dict[str, Any]]:
    """Meals of one day, breakfast first."""
    found = [m for m in household.records("meals") if m["date"] == day.isoformat()]
    return sorted(found, key=lambda m: (SLOTS.index(slot(m)), m["created_at"]))


def main_meal(meals: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The meal that stands for the day: dinner, else lunch, else the first."""
    meals = list(meals)
    for wanted in ("dinner", "lunch"):
        for meal in meals:
            if slot(meal) == wanted:
                return meal
    return meals[0] if meals else None


def _amount(raw: str) -> float:
    """The number an _AMOUNT match stands for."""
    raw = re.sub(r"\s*/\s*", "/", raw.strip()).replace(",", ".")
    total = 0.0
    if raw[-1] in _FRACTIONS:
        raw, total = raw[:-1], _FRACTIONS[raw[-1]]
    for part in raw.split():
        top, _, bottom = part.partition("/")
        total += float(top) / float(bottom) if bottom and float(bottom) else float(top)
    return total


def parse_ingredient(line: str) -> Ingredient | None:
    """'500 g pasta' -> Ingredient('pasta', 500, 'g'); empty lines -> None.

    Without a recognizable amount, or without anything after it, the whole
    line is the name. An amount glued to a word only counts if the word is a
    unit ("500g", "2x").
    """
    text = _BULLET.sub("", line).strip()
    if not text:
        return None
    match = _AMOUNT.match(text)
    if match is None:
        return Ingredient(text[:120])
    rest = text[match.end() :]
    glued = bool(rest) and not rest[0].isspace()
    rest = rest.strip()
    unit = None
    first, _, after = rest.partition(" ")
    if first.lower() in UNITS:
        unit, rest = (None if first.lower() == "x" else first), after.strip()
    elif glued:
        # "7-Up", "3rd": not an amount after all
        return Ingredient(text[:120])
    if not rest:
        return Ingredient(text[:120])
    quantity = round(_amount(match.group(1)), 2)
    return Ingredient(rest[:120], quantity, unit[:20] if unit else None)


def ingredients(meal: Mapping[str, Any]) -> list[Ingredient]:
    """The meal's ingredients, parsed, without empty lines."""
    found = []
    for line in (meal.get("ingredients") or "").splitlines():
        item = parse_ingredient(line)
        if item is not None:
            found.append(item)
    return found[:MAX_INGREDIENTS]


def shopping_ops(
    household: Household, meal: Mapping[str, Any], list_id: str
) -> tuple[list[dict[str, Any]], int]:
    """Operations that put a meal's ingredients on a list, and how many were already on it.

    An ingredient counts as on the list when an unchecked item has the same
    name (ignoring case).
    """
    present = {
        i["name"].casefold()
        for i in household.records("shopping_items")
        if i["list_id"] == list_id and not i["checked"]
    }
    ops: list[dict[str, Any]] = []
    skipped = 0
    for item in ingredients(meal):
        key = item.name.casefold()
        if key in present:
            skipped += 1
            continue
        present.add(key)
        fields: dict[str, Any] = {"list_id": list_id, "name": item.name}
        if item.quantity is not None:
            fields["quantity"] = item.quantity
        if item.unit:
            fields["unit"] = item.unit
        ops.append(
            {
                "id": new_ulid(),
                "type": "put",
                "collection": "shopping_items",
                "record_id": new_ulid(),
                "fields": fields,
            }
        )
    return ops, skipped


def notes_on(household: Household, day: date) -> list[dict[str, Any]]:
    """Pinboard notes to show on a day, newest first."""
    today = day.isoformat()
    shown = [n for n in household.records("notes") if n["until"] is None or n["until"] >= today]
    return sorted(shown, key=lambda n: (n["position"] or 0, n["seq"]), reverse=True)
