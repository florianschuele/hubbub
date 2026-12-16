"""Upgrading saved household data from earlier versions.

The household is saved as one store file per collection plus ``meta``, whose
``version`` says which format the records are in. On load, ``migrate``
brings data of any earlier version up to ``DATA_VERSION``, step by step, and
then gives every record every field the schema knows (fields added to a
collection later are simply empty in older records). Data written by a newer
version is refused rather than loaded: saving it again with older code could
lose what the newer version added.

To change the format: raise ``DATA_VERSION`` and add a step to ``STEPS``
that turns version N into N+1 in place. Adding a field does not need a step.
Steps must be safe to run on data they already changed: if ``meta`` is lost
while the other files remain, the data is read as version 1 again.
Every released version has a fixture in tests/fixtures/upgrade/ that
tests/integration/test_upgrade.py loads.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import copy
from typing import Any

from .schema import COLLECTIONS

# 1: 0.1 to 0.8
# 2: 1.0; members saved before 0.3 get has_pin
DATA_VERSION = 2

Data = dict[str, Any]


class NewerDataError(Exception):
    """Saved data comes from a newer version of Hubbub."""

    def __init__(self, version: int) -> None:
        """Remember the version found."""
        super().__init__(
            f"household data has format {version}, this Hubbub reads up to {DATA_VERSION}"
        )
        self.version = version


def _v1_to_v2(data: Data) -> None:
    # Members saved before 0.3 have no has_pin; derive it from the hash.
    for member in data.get("members", {}).values():
        if "has_pin" not in member and not member.get("deleted"):
            member["has_pin"] = member.get("pin_hash") is not None


STEPS: dict[int, Callable[[Data], None]] = {1: _v1_to_v2}


def version_of(data: Mapping[str, Any]) -> int:
    """The format of saved data; data without metadata is new (current)."""
    meta = data.get("meta")
    if not meta:
        return DATA_VERSION if not any(data.values()) else 1
    version: int = meta.get("version", 1)
    return version


def migrate(data: Mapping[str, Any]) -> Data:
    """Return saved data in the current format (the input is not changed)."""
    result: Data = copy.deepcopy(dict(data))
    version = version_of(result)
    if version > DATA_VERSION:
        raise NewerDataError(version)
    for step in range(version, DATA_VERSION):
        STEPS[step](result)
    if "meta" in result:
        result["meta"]["version"] = DATA_VERSION
    for name, collection in COLLECTIONS.items():
        for record in result.get(name, {}).values():
            if record.get("deleted"):
                continue
            for field in collection.fields:
                record.setdefault(field, None)
    return result
