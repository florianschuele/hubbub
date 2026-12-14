"""Import rules that keep the layers apart (DESIGN.md, sections 9.2 and 10.1)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "custom_components" / "hubbub"

# layer -> import prefixes it must never use
FORBIDDEN = {
    "domain": ("homeassistant", "custom_components.hubbub", "aiohttp"),
    # The gateway may use the domain layer, aiohttp and cryptography, nothing of HA.
    "gateway": (
        "homeassistant",
        "custom_components.hubbub.__init__",
        "custom_components.hubbub.websocket_api",
        "custom_components.hubbub.remote_access",
        "custom_components.hubbub.storage",
        "custom_components.hubbub.selfcheck",
        "custom_components.hubbub.const",
    ),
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
    allowed_other = ("custom_components.hubbub.domain",) if layer == "gateway" else ()
    offenders = []
    for path in (PACKAGE / layer).rglob("*.py"):
        for name in imports(path):
            if name.startswith(allowed_self) or name.startswith(allowed_other):
                continue
            if layer == "gateway" and name.startswith("custom_components.hubbub"):
                offenders.append(f"{path.relative_to(PACKAGE)}: {name}")
                continue
            if name.startswith(FORBIDDEN[layer]):
                offenders.append(f"{path.relative_to(PACKAGE)}: {name}")
    assert not offenders, offenders


def test_gateway_cannot_reach_hass() -> None:
    """No name `hass`, no `request.app` / `config_dict` (where aiohttp keeps hass)."""
    offenders = []
    for path in (PACKAGE / "gateway").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Name) and node.id in ("hass", "KEY_HASS"):
                offenders.append(f"{path.name}:{node.lineno} name {node.id}")
            if isinstance(node, ast.Attribute) and node.attr in ("app", "config_dict", "hass"):
                offenders.append(f"{path.name}:{node.lineno} attribute .{node.attr}")
            if isinstance(node, ast.arg) and node.arg == "hass":
                offenders.append(f"{path.name}:{node.lineno} parameter hass")
    assert not offenders, offenders
