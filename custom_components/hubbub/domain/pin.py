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


def pin_parameters(stored: str | None) -> tuple[str, int] | None:
    """(salt as hex, iterations) of a stored hash, for a device that derives it itself."""
    try:
        scheme, iterations, salt, digest = (stored or "").split("$")
        if scheme != "pbkdf2_sha256" or len(bytes.fromhex(digest)) != 32:
            return None
        bytes.fromhex(salt)
        return salt, int(iterations)
    except ValueError:
        return None


def display_proof(stored: str, nonce: str, member_id: str, tag: str) -> str | None:
    """What an ESP32 display sends to show that the member's PIN was typed there.

    A display reaches Hubbub only through Home Assistant's event bus, which
    integrations can listen to and the recorder writes to its database, so
    the PIN itself must not be in the event. The display derives the stored
    hash from the typed PIN (same salt, same PBKDF2) and sends an HMAC over a
    number Hubbub chose for this one try. That keeps the PIN out of logs,
    traces and the database, and a recorded event cannot be sent again.

    It is not more than that: whoever can read the event can try all PINs
    against it, as they could against the stored hash. The guard is what
    protects a PIN, here as on the wall tablet.
    """
    try:
        _scheme, _iterations, _salt, digest = stored.split("$")
        key = bytes.fromhex(digest)
    except ValueError:
        return None
    message = f"{nonce}|{member_id}|{tag}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def display_request(
    stored: str, session: str, counter: int, action: str, fields: list[str]
) -> str | None:
    """What a display sends with each task or event it adds after the PIN.

    Signed with the same key as ``display_proof``, which the display keeps
    for its two minutes instead of the PIN: an event on the bus names a
    display, but any ESPHome device can name any display, so the signature
    is what shows the request comes from where the PIN was typed. The counter
    rises with every request, so none can be sent twice. Each field goes in
    with its length in bytes, so no two different requests read the same.
    """
    try:
        _scheme, _iterations, _salt, digest = stored.split("$")
        key = bytes.fromhex(digest)
    except ValueError:
        return None
    message = f"{session}|{counter}|{action}" + "".join(
        f"|{len(field.encode())}:{field}" for field in fields
    )
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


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
