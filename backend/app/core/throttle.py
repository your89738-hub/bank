"""Failed-login throttle (Phase 10, D33/D44; hardened in D45).

A sliding-window guard against password guessing. Callers reserve every key (for example
one key per email and one per source IP) *before* checking a password: reservation is
atomic and counts as a failure unless the caller explicitly resets/releases it after a
successful verification. That closes the check-then-record race between concurrent
requests. A reservation token identifies the entries to release on success.

When `OPENFLOW_REDIS_URL` is set and the optional `redis` package is installed, the
reservation is a Lua script over all sorted-set keys, so every backend worker sees the
same counters atomically. Keys are hashed before they reach Redis, so an email address is
never stored there.

The in-process store is always kept as a fail-safe: if Redis is missing, slow or down,
login still works and is still throttled per worker, and Redis is retried after a short
cooldown. Local keys are hashed too and the store is bounded (`max_keys`, LRU eviction)
so spoofed emails cannot grow memory without limit.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from app.core.config import settings

REDIS_KEY_PREFIX = "openflow:login:failures:"
DEFAULT_RETRY_COOLDOWN_SECONDS = 30.0
DEFAULT_MAX_KEYS = 10_000

# Atomically prune every key, reject when any key is already at the limit, otherwise
# add the same reservation member to every key. Returns 1 when reserved, 0 when blocked.
RESERVE_SCRIPT = """
local now = tonumber(ARGV[1])
local cutoff = tonumber(ARGV[2])
local window = tonumber(ARGV[3])
local max_failures = tonumber(ARGV[4])
local member = ARGV[5]
for i = 1, #KEYS do
  redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', cutoff)
  local count = redis.call('ZCARD', KEYS[i])
  if count >= max_failures then
    return 0
  end
end
for i = 1, #KEYS do
  redis.call('ZADD', KEYS[i], now, member)
  redis.call('EXPIRE', KEYS[i], window)
end
return 1
"""

# Remove only this reservation's member from each key; earlier failures stay counted.
RELEASE_SCRIPT = """
for i = 1, #KEYS do
  redis.call('ZREM', KEYS[i], ARGV[1])
end
return 1
"""


class TooManyAttempts(Exception):
    """The caller exceeded the allowed failures inside the window."""


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class _LocalStore:
    """Bounded in-process sliding window, used alone or as the Redis fail-safe."""

    def __init__(
        self,
        max_failures: int,
        window_seconds: int,
        clock: Callable[[], float],
        *,
        max_keys: int = DEFAULT_MAX_KEYS,
    ) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._max_keys = max_keys
        self._entries: OrderedDict[str, list[tuple[float, str]]] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._entries)

    def _recent(self, key: str, now: float) -> list[tuple[float, str]]:
        cutoff = now - self._window
        entries = self._entries.get(key)
        if not entries:
            return []
        recent = [entry for entry in entries if entry[0] >= cutoff]
        if recent:
            self._entries[key] = recent
            self._entries.move_to_end(key)
        else:
            self._entries.pop(key, None)
        return recent

    def _store(self, key: str, entries: list[tuple[float, str]]) -> None:
        if key not in self._entries and len(self._entries) >= self._max_keys:
            self._entries.popitem(last=False)
        self._entries[key] = entries
        self._entries.move_to_end(key)

    def _append(self, key: str, now: float, token: str) -> None:
        recent = self._recent(key, now)
        self._store(key, [*recent, (now, token)])

    def check(self, key: str) -> None:
        with self._lock:
            recent = self._recent(_hash_key(key), self._clock())
            if len(recent) >= self._max_failures:
                raise TooManyAttempts(key)

    def reserve(self, keys: Iterable[str]) -> str:
        unique = list(dict.fromkeys(keys))
        with self._lock:
            now = self._clock()
            hashed = [_hash_key(key) for key in unique]
            for original, key in zip(unique, hashed, strict=True):
                if len(self._recent(key, now)) >= self._max_failures:
                    raise TooManyAttempts(original)
            token = secrets.token_hex(8)
            for key in hashed:
                self._append(key, now, token)
            return token

    def release(self, keys: Iterable[str], token: str) -> None:
        unique = list(dict.fromkeys(keys))
        with self._lock:
            for key in unique:
                hashed = _hash_key(key)
                entries = self._entries.get(hashed)
                if not entries:
                    continue
                remaining = [entry for entry in entries if entry[1] != token]
                if remaining:
                    self._store(hashed, remaining)
                else:
                    self._entries.pop(hashed, None)

    def record_failure(self, key: str) -> str:
        token = secrets.token_hex(8)
        with self._lock:
            self._append(_hash_key(key), self._clock(), token)
        return token

    def reset(self, key: str) -> None:
        with self._lock:
            self._entries.pop(_hash_key(key), None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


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
        max_keys: int = DEFAULT_MAX_KEYS,
    ) -> None:
        if max_failures < 1:
            raise ValueError("max_failures must be at least 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._monotonic = monotonic
        self._local = _LocalStore(
            max_failures, window_seconds, clock, max_keys=max_keys
        )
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

    @property
    def local_key_count(self) -> int:
        return self._local.size

    def _redis_key(self, key: str) -> str:
        return f"{self._prefix}{_hash_key(key)}"

    def _redis_names(self, keys: Iterable[str]) -> list[str]:
        return [self._redis_key(key) for key in keys]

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

    async def _redis_reserve(
        self, client: Any, names: list[str], now: float, token: str
    ) -> bool:
        cutoff = now - self._window
        result = await client.eval(
            RESERVE_SCRIPT,
            len(names),
            *names,
            f"{now:.6f}",
            f"{cutoff:.6f}",
            str(self._window),
            str(self._max_failures),
            token,
        )
        return bool(int(result or 0))

    async def _redis_release(
        self, client: Any, names: list[str], token: str
    ) -> None:
        await client.eval(RELEASE_SCRIPT, len(names), *names, token)

    async def reserve(self, keys: Iterable[str]) -> str:
        """Atomically reserve one failure slot in every key and return a release token."""
        unique = list(dict.fromkeys(str(key) for key in keys))
        if not unique:
            return ""
        token = self._local.reserve(unique)
        now = self._clock()
        names = self._redis_names(unique)
        ok, allowed = await self._run_redis(
            lambda client: self._redis_reserve(client, names, now, token)
        )
        if ok and not allowed:
            self._local.release(unique, token)
            raise TooManyAttempts(unique[0])
        return token

    async def release(self, keys: Iterable[str], token: str) -> None:
        """Undo one reservation (used after a successful verification)."""
        unique = list(dict.fromkeys(str(key) for key in keys))
        if not unique or not token:
            return
        self._local.release(unique, token)
        names = self._redis_names(unique)
        await self._run_redis(lambda client: self._redis_release(client, names, token))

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
        ok, keys = await self._run_redis(self._redis_scan_keys)
        if ok and keys:
            await self._run_redis(lambda client: client.delete(*keys))

    async def _redis_scan_keys(self, client: Any) -> list[Any]:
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
    max_keys=settings.login_max_keys,
)
