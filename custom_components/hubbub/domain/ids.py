"""ULID generation and validation.

ULIDs are 26 characters of Crockford base32: 48 bits of millisecond timestamp
followed by 80 random bits. They sort by creation time and can be generated
offline on any device without coordination.
"""

from __future__ import annotations

import re
import secrets
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


def new_ulid(timestamp_ms: int | None = None) -> str:
    """Return a new ULID."""
    if timestamp_ms is None:
        timestamp_ms = time.time_ns() // 1_000_000
    value = (timestamp_ms & ((1 << 48) - 1)) << 80 | secrets.randbits(80)
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def is_ulid(value: object) -> bool:
    """Return True if value is a syntactically valid ULID."""
    return isinstance(value, str) and _ULID_RE.fullmatch(value) is not None
