"""Token-bucket rate limiting and lockouts, kept in memory."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import time


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    """Allow ``rate`` requests per ``per`` seconds per key, with bursts up to ``burst``."""

    def __init__(
        self,
        rate: float,
        per: float,
        burst: float,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        """Configure the limiter."""
        self._refill = rate / per
        self._burst = burst
        self._clock = clock
        self._max_keys = max_keys
        self._buckets: dict[str, _Bucket] = {}

    def allow(self, key: str, cost: float = 1) -> bool:
        """Take ``cost`` tokens if available."""
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_keys:
                self._evict(now)
            bucket = self._buckets[key] = _Bucket(self._burst, now)
        bucket.tokens = min(self._burst, bucket.tokens + (now - bucket.updated) * self._refill)
        bucket.updated = now
        if bucket.tokens >= cost:
            bucket.tokens -= cost
            return True
        return False

    def _evict(self, now: float) -> None:
        full = [
            k
            for k, b in self._buckets.items()
            if b.tokens + (now - b.updated) * self._refill >= self._burst
        ]
        for key in full or list(self._buckets)[: self._max_keys // 10]:
            del self._buckets[key]


class Lockout:
    """Lock a key out after too many failures within a period."""

    def __init__(
        self,
        max_failures: int,
        period: float,
        duration: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Configure the lockout."""
        self._max = max_failures
        self._period = period
        self._duration = duration
        self._clock = clock
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}

    def locked(self, key: str) -> bool:
        """Is the key locked right now?"""
        until = self._locked_until.get(key)
        if until is None:
            return False
        if until <= self._clock():
            del self._locked_until[key]
            return False
        return True

    def fail(self, key: str) -> bool:
        """Record a failure; return True if this failure triggered a lockout."""
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if t > now - self._period]
        recent.append(now)
        if len(recent) >= self._max:
            self._failures.pop(key, None)
            if len(self._locked_until) > 10_000:
                self._locked_until = {k: t for k, t in self._locked_until.items() if t > now}
            self._locked_until[key] = now + self._duration
            return True
        self._failures[key] = recent
        if len(self._failures) > 10_000:
            self._failures = {k: v for k, v in self._failures.items() if v[-1] > now - self._period}
        return False
