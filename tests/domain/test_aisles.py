"""Shopping lists in the order of the shop."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.hubbub.domain import aisles, display

FIXTURE = Path(__file__).parents[1] / "fixtures" / "aisles.json"


def test_the_order_of_the_shop() -> None:
    assert aisles.IDS == (
        "produce",
        "bakery",
        "pantry",
        "drinks",
        "frozen",
        "deli",
        "dairy",
        "household",
        "snacks",
        "alcohol",
        "other",
    )
    assert aisles.index("dairy") == 6
    assert aisles.index("nonsense") == aisles.index("other") == 10
    assert aisles.ORDER[0].name("de") == "Obst & Gemüse"
    assert aisles.ORDER[0].name("en-GB") == "Fruit & vegetables"


def test_names_go_where_they_are_bought() -> None:
    """The same names as the app's test (frontend/test/aisles.test.ts)."""
    for name, aisle in json.loads(FIXTURE.read_text(encoding="utf-8"))["names"].items():
        assert aisles.guess(name) == aisle, name


def test_everything_to_tap_has_its_place() -> None:
    for _emoji, en, de, _color in display.QUICK_ITEMS:
        assert aisles.guess(en) != "other", en
        assert aisles.guess(de) != "other", de


def test_a_chosen_group_wins() -> None:
    assert aisles.aisle_of({"name": "Gummibärchen", "category": None}) == "snacks"
    assert aisles.aisle_of({"name": "Gummibärchen", "category": "household"}) == "household"
    # something else in the field (written by another program) is no group
    assert aisles.aisle_of({"name": "Gummibärchen", "category": "Süßes"}) == "snacks"


def test_keys_are_written_as_names_are_compared() -> None:
    for aisle in aisles.AISLES:
        for key in (*aisle.markers, *aisle.phrases, *aisle.words):
            assert key == aisles.normalize(key) and key.strip() == key, key
