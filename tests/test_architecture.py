"""Import rules that keep the layers apart (DESIGN.md, sections 9.2 and 10.1)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "custom_components" / "hubbub"

# layer -> import prefixes it must never use
FORBIDDEN = {
    "domain": ("homeassistant", "custom_components.hubbub", "aiohttp"),
}


def imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative: resolve against the package
                rel = path.relative_to(PACKAGE).parent.parts
                base = rel[: len(rel) - node.level + 1]
                names.append(".".join(("custom_components", "hubbub", *base, node.module or "")))
            else:
                names.append(node.module or "")
    return names


@pytest.mark.parametrize("layer", sorted(FORBIDDEN))
def test_layer_imports(layer: str) -> None:
    allowed_self = f"custom_components.hubbub.{layer}"
    offenders = []
    for path in (PACKAGE / layer).rglob("*.py"):
        for name in imports(path):
            if name.startswith(allowed_self):
                continue
            if name.startswith(FORBIDDEN[layer]):
                offenders.append(f"{path.relative_to(PACKAGE)}: {name}")
    assert not offenders, offenders
