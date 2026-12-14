"""Sessions on the wall tablet.

The tablet is shared: whoever is logged in to Home Assistant there, the
person acting is the one who tapped their avatar (and typed their PIN, if they
have one). Unlocking returns a short-lived token bound to the HA user that
unlocked; operations sent with it act as that member on the tablet
(``Role.DISPLAY``). The session ends after a short idle time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import secrets
import time

from .domain.pin import PinGuard

SESSION_IDLE_SECONDS = 120.0
MAX_SESSIONS = 50


@dataclass
class WallSession:
    """One unlocked member on one tablet."""

    member_id: str
    user_id: str
    expires: float


class WallSessions:
    """Open wall sessions and the PIN guard."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start empty."""
        self._clock = clock
        self._sessions: dict[str, WallSession] = {}
        self.guard = PinGuard(clock)

    def open(self, member_id: str, user_id: str) -> str:
        """Open a session and return its token."""
        self._expire()
        if len(self._sessions) >= MAX_SESSIONS:
            oldest = min(self._sessions, key=lambda t: self._sessions[t].expires)
            del self._sessions[oldest]
        token = secrets.token_urlsafe(24)
        self._sessions[token] = WallSession(
            member_id, user_id, self._clock() + SESSION_IDLE_SECONDS
        )
        return token

    def use(self, token: str, user_id: str) -> str | None:
        """Return the member of a live session (and extend it), or None."""
        self._expire()
        session = self._sessions.get(token)
        if session is None or session.user_id != user_id:
            return None
        session.expires = self._clock() + SESSION_IDLE_SECONDS
        return session.member_id

    def close(self, token: str) -> None:
        """End a session."""
        self._sessions.pop(token, None)

    def close_member(self, member_id: str) -> None:
        """End all sessions of a member (PIN changed, member deleted)."""
        for token in [t for t, s in self._sessions.items() if s.member_id == member_id]:
            del self._sessions[token]

    def _expire(self) -> None:
        now = self._clock()
        for token in [t for t, s in self._sessions.items() if s.expires <= now]:
            del self._sessions[token]
