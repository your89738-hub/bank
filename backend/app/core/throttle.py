"""Failed-login throttle.

A small in-process guard against password guessing. It is deliberately simple: the
production deployment runs more than one worker, so Phase 10 replaces the store with
Redis (already in `infra/docker-compose.yml`) — the interface stays the same.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict


class TooManyAttempts(Exception):
    """The caller exceeded the allowed failures inside the window."""


class FailureThrottle:
    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        if max_failures < 1:
            raise ValueError("max_failures must be at least 1")
        self._max_failures = max_failures
        self._window = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self._window
        return [stamp for stamp in self._failures[key] if stamp >= cutoff]

    def check(self, key: str) -> None:
        with self._lock:
            recent = self._recent(key)
            if recent:
                self._failures[key] = recent
            else:
                self._failures.pop(key, None)
            if len(recent) >= self._max_failures:
                raise TooManyAttempts(key)

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._failures[key] = [*self._recent(key), time.monotonic()]

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


login_throttle = FailureThrottle()
