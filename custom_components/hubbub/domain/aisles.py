"""Where a shopping item is in a supermarket, so lists read in the order one shops.

The groups and the words that put an item in one are in ``aisles.json``, which
the app reads too (``frontend/src/data/aisles.ts`` does the same as this
module; ``tests/fixtures/aisles.json`` holds names both must place alike). An
item's ``category``, if it names a group, wins over the guess: that is how
someone moves an item the words got wrong.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any
import unicodedata

# plural and compound endings a key may carry (Banane/Bananen, egg/eggs, Ei/Eier)
ENDINGS = ("", "s", "es", "n", "en", "e", "er")


@dataclass(frozen=True)
class Aisle:
    """A group of a shopping list."""

    id: str
    emoji: str
    en: str
    de: str
    markers: tuple[str, ...] = ()  # decide wherever they are in the name
    phrases: tuple[str, ...] = ()  # several words in a row, counted at their last word
    words: tuple[str, ...] = ()

    def name(self, language: str) -> str:
        """The group's name in the household's language."""
        return self.de if language.split("-")[0].lower() == "de" else self.en


def _load() -> tuple[tuple[Aisle, ...], Aisle]:
    table = json.loads((Path(__file__).with_name("aisles.json")).read_text(encoding="utf-8"))
    aisles = []
    for entry in table["aisles"]:
        keys: list[str] = entry["keys"]
        aisles.append(
            Aisle(
                entry["id"],
                entry["emoji"],
                entry["en"],
                entry["de"],
                markers=tuple(k[1:] for k in keys if k.startswith("!")),
                phrases=tuple(k for k in keys if " " in k and not k.startswith("!")),
                words=tuple(k for k in keys if " " not in k and not k.startswith("!")),
            )
        )
    other = table["other"]
    return tuple(aisles), Aisle(other["id"], other["emoji"], other["en"], other["de"])


AISLES, OTHER = _load()
# in the order one walks through the shop, "other" last
ORDER: tuple[Aisle, ...] = (*AISLES, OTHER)
IDS = tuple(a.id for a in ORDER)


def normalize(text: str) -> str:
    """Lower case, ß as ss, accents composed (as the keys are written)."""
    return unicodedata.normalize("NFC", text).lower().replace("ß", "ss")


def words(text: str) -> list[str]:
    """The words of a name: runs of letters and their marks (as the app splits them)."""
    found: list[str] = []
    word = ""
    for char in normalize(text):
        if unicodedata.category(char)[0] in "LM":
            word += char
        elif word:
            found.append(word)
            word = ""
    return [*found, word] if word else found


def _word_matches(key: str, word: str) -> bool:
    forced = key.startswith("*")
    stem = key.lstrip("*")
    compound = forced or len(stem) >= 4
    return any(
        word == stem + ending or (compound and word.endswith(stem + ending)) for ending in ENDINGS
    )


def guess(name: str) -> str:
    """The group a name belongs in, by its words; "other" if none fits.

    A marker decides wherever it is. Otherwise the last word that has a key
    decides ("orange juice", "red wine vinegar"), a phrase counting at its last
    word; of several keys there, the longest ("peanut butter" over "butter").
    """
    found = words(name)
    for aisle in AISLES:
        if any(w.startswith(m) for m in aisle.markers for w in found):
            return aisle.id
    for end in range(len(found) - 1, -1, -1):
        head = " ".join(found[: end + 1])
        best: tuple[int, str] | None = None
        for aisle in AISLES:
            for phrase in aisle.phrases:
                if any(
                    head == phrase + ending or head.endswith(f" {phrase}{ending}")
                    for ending in ENDINGS
                ) and (best is None or len(phrase) > best[0]):
                    best = (len(phrase), aisle.id)
            for key in aisle.words:
                length = len(key.lstrip("*"))
                if _word_matches(key, found[end]) and (best is None or length > best[0]):
                    best = (length, aisle.id)
        if best is not None:
            return best[1]
    return OTHER.id


def aisle_of(item: Mapping[str, Any]) -> str:
    """The group of a shopping item: the one chosen for it, or the guess."""
    category = item.get("category")
    return category if category in IDS else guess(item.get("name") or "")


def index(aisle_id: str) -> int:
    """Where a group comes in the shop (unknown ones with "other", last)."""
    return IDS.index(aisle_id) if aisle_id in IDS else len(IDS) - 1
