"""Pairing windows (DESIGN.md 7.4).

An admin opens a window in the HA panel; only then does ``/pair`` exist. The
QR code carries a 128-bit one-time secret. The short code for manual entry is
weaker, so a window allows only a few wrong attempts before it closes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import secrets

from .signature import b64url_encode, constant_time_equal

WINDOW_DURATION = timedelta(minutes=10)
MAX_CODE_ATTEMPTS = 5
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0/O, 1/I/L


def _short_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def normalize_code(value: str) -> str:
    """Accept codes typed in lower case, without dash or with spaces."""
    raw = "".join(ch for ch in value.upper() if ch.isalnum())
    return f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else raw


@dataclass
class PairingWindow:
    """One open pairing window for one member."""

    member_id: str
    secret: str
    code: str
    expires_at: datetime
    attempts_left: int = MAX_CODE_ATTEMPTS

    def match(self, secret: str | None, code: str | None) -> str | None:
        """Return the credential that matched, or None (counts code attempts)."""
        if secret is not None:
            return secret if constant_time_equal(secret, self.secret) else None
        if code is not None:
            self.attempts_left -= 1
            normalized = normalize_code(code)
            return normalized if constant_time_equal(normalized, self.code) else None
        return None


class Pairing:
    """At most one open window at a time."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        """Start closed."""
        self._now = now
        self.window: PairingWindow | None = None

    def open(self, member_id: str) -> PairingWindow:
        """Open a fresh window, replacing any previous one."""
        self.window = PairingWindow(
            member_id=member_id,
            secret=b64url_encode(secrets.token_bytes(16)),
            code=_short_code(),
            expires_at=self._now() + WINDOW_DURATION,
        )
        return self.window

    def close(self) -> None:
        """Close the window."""
        self.window = None

    def current(self) -> PairingWindow | None:
        """The open window, if any and not expired or exhausted."""
        window = self.window
        if window is not None and (window.expires_at <= self._now() or window.attempts_left <= 0):
            self.window = None
            return None
        return window
