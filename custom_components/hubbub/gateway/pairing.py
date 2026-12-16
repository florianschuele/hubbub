"""Pairing windows (DESIGN.md 7.4).

An admin opens a window in the HA panel; only then does ``/pair`` exist. The
QR code carries a 128-bit one-time secret, the panel also shows a short code
for typing in. The phone never sends either: it proves that it knows one by
an HMAC over its public key, and Home Assistant answers with a proof of its
own. Whoever terminates TLS in front of Home Assistant (a tunnel provider)
sees the proof, but cannot pair a key of their own with it. The short code
is stretched with PBKDF2 first, so that it cannot be guessed from a proof
within the window, and allows only a few wrong attempts; after them only the
QR code works.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import secrets

from .signature import b64url_encode, constant_time_equal

WINDOW_DURATION = timedelta(minutes=10)
# A phone that paired but was not confirmed by then is removed.
PENDING_FOR = timedelta(minutes=30)
MAX_CODE_ATTEMPTS = 5
CODE_ITERATIONS = 100_000
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0/O, 1/I/L


def _short_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def pairing_key(credential: str, via: str, public_key: bytes) -> bytes:
    """The key both sides derive from the credential (slow for the short code).

    ``public_key`` is the phone's SPKI DER; it salts the code so that work
    spent on one phone's proof is useless for another.
    """
    if via == "code":
        salt = b"hubbub-code\0" + public_key
        return hashlib.pbkdf2_hmac("sha256", credential.encode(), salt, CODE_ITERATIONS)
    return credential.encode()


def phone_proof(key: bytes, public_key: bytes) -> str:
    """What the phone sends instead of the credential."""
    return b64url_encode(hmac.digest(key, b"hubbub-pair\0" + public_key, "sha256"))


def server_proof(key: bytes, device_id: str, public_key: bytes) -> str:
    """What Home Assistant answers, so the phone knows it paired with the right one."""
    message = b"hubbub-server\0" + device_id.encode() + b"\0" + public_key
    return b64url_encode(hmac.digest(key, message, "sha256"))


@dataclass
class PairingWindow:
    """One open pairing window for one member."""

    member_id: str
    secret: str
    code: str
    expires_at: datetime
    attempts_left: int = MAX_CODE_ATTEMPTS  # for the code; the QR code has no limit

    def credential(self, via: str) -> str | None:
        """The secret or the code, if that way of pairing is still open."""
        if via == "secret":
            return self.secret
        if via == "code" and self.attempts_left > 0:
            return self.code
        return None

    def check(self, proof: str, key: bytes, public_key: bytes) -> bool:
        """Whether the phone's proof matches."""
        return constant_time_equal(proof, phone_proof(key, public_key))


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
        if window is not None and window.expires_at <= self._now():
            self.window = None
            return None
        return window
