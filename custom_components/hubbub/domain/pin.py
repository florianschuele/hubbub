"""PINs for the wall tablet: hashing, and a guard against guessing.

A 4 to 8 digit PIN has at most 10^8 values, so the hash alone does not stop
someone who has a copy of the store; it only avoids keeping PINs in plain
text. What protects a PIN is the guard: after a few wrong tries the member is
locked for a while, and the lock grows with every further failure.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import hmac
import re
import secrets
import time

_PIN_RE = re.compile(r"^[0-9]{4,8}$")
_ITERATIONS = 60_000
MAX_FAILURES = 5
LOCK_SECONDS = 60.0
MAX_LOCK_SECONDS = 3600.0


def valid_pin(pin: object) -> bool:
    """Whether ``pin`` is 4 to 8 digits."""
    return isinstance(pin, str) and _PIN_RE.fullmatch(pin) is not None


def hash_pin(pin: str) -> str:
    """Hash a PIN for storage (slow on purpose: run it in an executor)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    """Check a PIN against a stored hash (slow on purpose)."""
    try:
        scheme, iterations, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", pin.encode(), bytes.fromhex(salt), int(iterations)
        )
    except ValueError:
        return False
    return hmac.compare_digest(candidate.hex(), digest)


class PinGuard:
    """Counts wrong PINs per member and locks the member for a while."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start with no failures."""
        self._clock = clock
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}

    def retry_after(self, member_id: str) -> float:
        """Seconds until the member may try again (0 if not locked)."""
        return max(0.0, self._locked_until.get(member_id, 0.0) - self._clock())

    def failed(self, member_id: str) -> float:
        """Record a wrong PIN; return how long the member is now locked (0: not)."""
        count = self._failures.get(member_id, 0) + 1
        self._failures[member_id] = count
        if count < MAX_FAILURES:
            return 0.0
        lock = min(MAX_LOCK_SECONDS, LOCK_SECONDS * 2 ** (count - MAX_FAILURES))
        self._locked_until[member_id] = self._clock() + lock
        return float(lock)

    def succeeded(self, member_id: str) -> None:
        """Forget earlier failures."""
        self._failures.pop(member_id, None)
        self._locked_until.pop(member_id, None)
