"""Every text exists in every language, with the same placeholders."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).parents[1] / "custom_components" / "hubbub"
SOURCE = json.loads((ROOT / "strings.json").read_text())
LANGUAGES = sorted((ROOT / "translations").glob("*.json"))


def flatten(tree: object, prefix: str = "") -> dict[str, str]:
    if isinstance(tree, dict):
        out: dict[str, str] = {}
        for key, value in tree.items():
            out.update(flatten(value, f"{prefix}{key}."))
        return out
    return {prefix.rstrip("."): str(tree)}


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


@pytest.mark.parametrize("path", LANGUAGES, ids=lambda p: p.stem)
def test_translation_is_complete(path: Path) -> None:
    source, translated = flatten(SOURCE), flatten(json.loads(path.read_text()))
    assert set(translated) == set(source), (
        f"missing: {sorted(set(source) - set(translated))}, "
        f"extra: {sorted(set(translated) - set(source))}"
    )
    for key, text in source.items():
        assert placeholders(translated[key]) == placeholders(text), key


def test_english_is_the_source() -> None:
    assert json.loads((ROOT / "translations" / "en.json").read_text()) == SOURCE
