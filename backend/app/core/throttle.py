"""Failed-login throttle (Phase 10, D33/D44).

A sliding-window guard against password guessing. When `OPENFLOW_REDIS_URL` is set and
the optional `redis` package is installed, failures are also recorded in a Redis sorted
set so every backend worker sees the same counter. The key is hashed before it reaches
Redis, so an email address is never stored there.

The in-process store is always kept as a fail-safe: if Redis is missing, slow or down,
login still works and is still throttled per worker, and Redis is retried after a short
cooldown instead of adding latency to every sign-in.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import secrets
import threading
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.config import settings

REDIS_KEY_PREFIX = "openflow:login:failures:"
DEFAULT_RETRY_COOLDOWN_SECONDS = 30.0


class TooManyAttempts(Exception):
    """The caller exceeded the allowed failures inside the window."""


class _LocalStore:
    """In-process sliding window, used alone or as the Redis fail-safe."""

    def __init__(
        self,
        max_failures: int,
        window_seconds: int,
        clock: Callable[[], float],
    ) -> None:
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        cutoff = now - self._window
        return [stamp for stamp in self._failures[key] if stamp >= cutoff]

    def check(self, key: str) -> None:
        with self._lock:
            recent = self._recent(key, self._clock())
            if recent:
                self._failures[key] = recent
            else:
                self._failures.pop(key, None)
            if len(recent) >= self._max_failures:
                raise TooManyAttempts(key)

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            self._failures[key] = [*self._recent(key, now), now]

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


class LoginThrottle:
    def __init__(
        self,
        *,
        max_failures: int = 5,
        window_seconds: int = 900,
        redis_url: str = "",
        timeout_seconds: float = 0.5,
        failure_cooldown_seconds: float = DEFAULT_RETRY_COOLDOWN_SECONDS,
        client: Any | None = None,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        prefix: str = REDIS_KEY_PREFIX,
    ) -> None:
        if max_failures < 1:
            raise ValueError("max_failures must be at least 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._monotonic = monotonic
        self._local = _LocalStore(max_failures, window_seconds, clock)
        self._redis_url = redis_url.strip()
        self._timeout = max(0.05, float(timeout_seconds))
        self._cooldown = max(0.0, float(failure_cooldown_seconds))
        self._prefix = prefix
        self._client = client
        self._owns_client = client is None
        self._redis_disabled_until = 0.0

    @property
    def max_failures(self) -> int:
        return self._max_failures

    @property
    def window_seconds(self) -> int:
        return self._window

    @property
    def redis_configured(self) -> bool:
        return bool(self._redis_url) or self._client is not None

    def _redis_key(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{self._prefix}{digest}"

    def _disable_redis(self) -> None:
        self._redis_disabled_until = self._monotonic() + self._cooldown

    def _cooldown_active(self) -> bool:
        return self._monotonic() < self._redis_disabled_until

    async def _get_client(self) -> Any | None:
        if not self.redis_configured or self._cooldown_active():
            return None
        if self._client is not None:
            return self._client
        try:
            from redis.asyncio import Redis
        except ImportError:
            self._disable_redis()
            return None
        try:
            self._client = Redis.from_url(
                self._redis_url,
                socket_timeout=self._timeout,
                socket_connect_timeout=self._timeout,
                decode_responses=False,
            )
        except Exception:  # noqa: BLE001 - fall back to the in-process store
            self._disable_redis()
            return None
        return self._client

    async def _run_redis(
        self,
        operation: Callable[[Any], Awaitable[Any]],
    ) -> tuple[bool, Any]:
        client = await self._get_client()
        if client is None:
            return False, None
        try:
            value = await asyncio.wait_for(operation(client), timeout=self._timeout)
        except Exception:  # noqa: BLE001 - Redis failure must never block sign-in
            self._disable_redis()
            return False, None
        return True, value

    async def _redis_check(self, client: Any, key: str, now: float) -> int:
        name = self._redis_key(key)
        cutoff = now - self._window
        await client.zremrangebyscore(name, "-inf", cutoff)
        count = await client.zcard(name)
        return int(count or 0)

    async def _redis_record(self, client: Any, key: str, now: float) -> None:
        name = self._redis_key(key)
        cutoff = now - self._window
        member = f"{now:.6f}:{secrets.token_hex(4)}"
        await client.zremrangebyscore(name, "-inf", cutoff)
        await client.zadd(name, {member: now})
        await client.expire(name, self._window)

    async def check(self, key: str) -> None:
        self._local.check(key)
        now = self._clock()
        ok, count = await self._run_redis(lambda client: self._redis_check(client, key, now))
        if ok and int(count or 0) >= self._max_failures:
            raise TooManyAttempts(key)

    async def record_failure(self, key: str) -> None:
        self._local.record_failure(key)
        now = self._clock()
        await self._run_redis(lambda client: self._redis_record(client, key, now))

    async def reset(self, key: str) -> None:
        self._local.reset(key)
        await self._run_redis(lambda client: client.delete(self._redis_key(key)))

    async def clear(self) -> None:
        self._local.clear()
        ok, keys = await self._run_redis(self._redis_keys)
        if ok and keys:
            await self._run_redis(lambda client: client.delete(*keys))

    async def _redis_keys(self, client: Any) -> list[Any]:
        return [key async for key in client.scan_iter(match=f"{self._prefix}*", count=100)]

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        if client is None or not self._owns_client:
            return
        for name in ("aclose", "close"):
            closer = getattr(client, name, None)
            if closer is None:
                continue
            try:
                result = closer()
                if inspect.isawaitable(result):
                    await result
            except Exception:  # noqa: BLE001, S110 - shutdown must continue
                pass
            break


login_throttle = LoginThrottle(
    max_failures=settings.login_max_failures,
    window_seconds=settings.login_window_seconds,
    redis_url=settings.redis_url,
    timeout_seconds=settings.redis_timeout_seconds,
)
