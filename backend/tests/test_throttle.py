"""Login throttle: in-process fallback, Redis sharing and fail-safe behaviour (D33/D44/D45)."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import pytest

from app.core.throttle import (
    REDIS_KEY_PREFIX,
    LoginThrottle,
    TooManyAttempts,
)

KEY = "clerk@example.com|203.0.113.10"


def run(coro):
    return asyncio.run(coro)


class FakeRedis:
    """Minimal async sorted-set client mirroring the calls `LoginThrottle` makes."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sets: dict[str, dict[str, float]] = {}
        self.expiries: dict[str, int] = {}
        self.calls: list[str] = []
        self.closed = False

    def _maybe_fail(self, name: str) -> None:
        self.calls.append(name)
        if self.fail:
            raise ConnectionError("redis is down")

    async def zremrangebyscore(self, name: str, low: Any, high: float) -> int:
        self._maybe_fail("zremrangebyscore")
        entries = self.sets.setdefault(name, {})
        removed = [member for member, score in entries.items() if score <= high]
        for member in removed:
            del entries[member]
        return len(removed)

    async def zcard(self, name: str) -> int:
        self._maybe_fail("zcard")
        return len(self.sets.get(name, {}))

    async def zadd(self, name: str, mapping: dict[str, float]) -> int:
        self._maybe_fail("zadd")
        self.sets.setdefault(name, {}).update(mapping)
        return len(mapping)

    async def expire(self, name: str, seconds: int) -> bool:
        self._maybe_fail("expire")
        self.expiries[name] = seconds
        return True

    async def delete(self, *names: str) -> int:
        self._maybe_fail("delete")
        removed = 0
        for name in names:
            removed += 1 if self.sets.pop(name, None) is not None else 0
        return removed

    async def scan_iter(self, *, match: str | None = None, count: int | None = None):
        self._maybe_fail("scan_iter")
        prefix = (match or "").rstrip("*")
        for name in list(self.sets):
            if name.startswith(prefix):
                yield name

    def _prune(self, name: str, cutoff: float) -> None:
        entries = self.sets.get(name)
        if not entries:
            return
        for member in [m for m, score in entries.items() if score <= cutoff]:
            del entries[member]
        if not entries:
            self.sets.pop(name, None)

    async def eval(self, script: str, numkeys: int, *args: Any) -> int:
        """Emulate the two Lua scripts in `app.core.throttle` against the fake sets."""
        self._maybe_fail("eval")
        keys = list(args[:numkeys])
        argv = list(args[numkeys:])
        if "ZADD" in script:
            now = float(argv[0])
            cutoff = float(argv[1])
            window = int(float(argv[2]))
            max_failures = int(float(argv[3]))
            member = str(argv[4])
            for key in keys:
                self._prune(key, cutoff)
                if len(self.sets.get(key, {})) >= max_failures:
                    return 0
            for key in keys:
                self.sets.setdefault(key, {})[member] = now
                self.expiries[key] = window
            return 1
        if "ZREM" in script:
            member = str(argv[0])
            for key in keys:
                entries = self.sets.get(key)
                if not entries:
                    continue
                entries.pop(member, None)
                if not entries:
                    self.sets.pop(key, None)
                    self.expiries.pop(key, None)
            return 1
        raise AssertionError("unexpected script")

    async def aclose(self) -> None:
        self.closed = True


def make_throttle(
    client: FakeRedis | None = None,
    *,
    max_failures: int = 5,
    window_seconds: int = 900,
    clock: Any = None,
    monotonic: Any = None,
    **kwargs: Any,
) -> LoginThrottle:
    return LoginThrottle(
        max_failures=max_failures,
        window_seconds=window_seconds,
        client=client,
        clock=clock or (lambda: 1_000.0),
        monotonic=monotonic or (lambda: 100.0),
        **kwargs,
    )


def test_local_throttle_blocks_after_limit_expires_and_resets() -> None:
    now = {"value": 1_000.0}
    throttle = make_throttle(clock=lambda: now["value"], window_seconds=60)

    for _ in range(5):
        run(throttle.check(KEY))
        run(throttle.record_failure(KEY))

    with pytest.raises(TooManyAttempts):
        run(throttle.check(KEY))

    now["value"] += 61
    run(throttle.check(KEY))  # window has slid past all failures

    run(throttle.record_failure(KEY))
    run(throttle.reset(KEY))
    run(throttle.check(KEY))


def test_invalid_limits_are_rejected() -> None:
    with pytest.raises(ValueError):
        LoginThrottle(max_failures=0)
    with pytest.raises(ValueError):
        LoginThrottle(window_seconds=0)


def test_redis_counter_is_shared_between_workers_and_keys_are_hashed() -> None:
    redis = FakeRedis()
    first = make_throttle(redis, max_failures=5)
    second = make_throttle(redis, max_failures=5)

    for _ in range(3):
        run(first.record_failure(KEY))
    for _ in range(2):
        run(second.record_failure(KEY))

    with pytest.raises(TooManyAttempts):
        run(first.check(KEY))
    with pytest.raises(TooManyAttempts):
        run(second.check(KEY))

    stored = list(redis.sets)
    assert len(stored) == 1
    assert stored[0].startswith(REDIS_KEY_PREFIX)
    assert "clerk" not in stored[0]
    assert "203.0.113.10" not in stored[0]
    assert redis.expiries[stored[0]] == 900


def test_successful_reset_clears_redis_counter() -> None:
    redis = FakeRedis()
    throttle = make_throttle(redis)

    run(throttle.record_failure(KEY))
    run(throttle.record_failure(KEY))
    run(throttle.check(KEY))
    run(throttle.reset(KEY))

    assert redis.sets == {}
    assert redis.calls.count("delete") >= 1


def test_clear_removes_redis_keys_with_the_throttle_prefix() -> None:
    redis = FakeRedis()
    throttle = make_throttle(redis)
    run(throttle.record_failure(KEY))
    run(throttle.record_failure("other@example.com|198.51.100.7"))
    redis.sets["unrelated:key"] = {"member": 1.0}

    run(throttle.clear())

    assert list(redis.sets) == ["unrelated:key"]


def test_redis_failure_falls_back_to_local_and_respects_cooldown() -> None:
    now = {"value": 100.0}
    redis = FakeRedis(fail=True)
    throttle = make_throttle(
        redis,
        clock=lambda: 2_000.0,
        monotonic=lambda: now["value"],
        failure_cooldown_seconds=30.0,
    )

    for _ in range(5):
        run(throttle.record_failure(KEY))

    with pytest.raises(TooManyAttempts):
        run(throttle.check(KEY))

    # The first failure disabled Redis for the cooldown; later calls did not hit it.
    assert redis.calls == ["zremrangebyscore"]

    # After the cooldown, Redis is tried again (and fails again, still without raising).
    now["value"] += 31
    run(throttle.record_failure(KEY))
    assert len(redis.calls) == 2


def test_redis_timeout_falls_back_without_blocking_login() -> None:
    class SlowRedis(FakeRedis):
        async def zcard(self, name: str) -> int:
            await asyncio.sleep(1)
            return 0

    throttle = make_throttle(SlowRedis(), timeout_seconds=0.05)

    run(throttle.check(KEY))  # returns instead of waiting a second
    run(throttle.record_failure(KEY))
    run(throttle.check(KEY))


def test_missing_redis_package_falls_back_to_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "redis.asyncio", None)
    throttle = LoginThrottle(redis_url="redis://127.0.0.1:6379/0")

    for _ in range(5):
        run(throttle.record_failure(KEY))

    with pytest.raises(TooManyAttempts):
        run(throttle.check(KEY))


def test_injected_client_is_not_closed_by_the_throttle() -> None:
    redis = FakeRedis()
    throttle = make_throttle(redis)
    run(throttle.aclose())
    assert redis.closed is False


def test_reserve_blocks_atomically_across_keys_and_release_frees_them() -> None:
    redis = FakeRedis()
    first = make_throttle(redis, max_failures=1)
    second = make_throttle(redis, max_failures=1)

    token = run(first.reserve(["email:a@example.com", "ip:203.0.113.10"]))

    # The second worker sees the shared Redis counters; a failed reservation on
    # ["email", "other-ip"] must not leave the other IP incremented.
    with pytest.raises(TooManyAttempts):
        run(second.reserve(["email:a@example.com", "ip:203.0.113.11"]))
    assert second.local_key_count == 0

    # Releasing the reservation frees both keys.
    run(first.release(["email:a@example.com", "ip:203.0.113.10"], token))
    new_token = run(second.reserve(["email:b@example.com", "ip:203.0.113.11"]))
    assert new_token

    stored = list(redis.sets)
    assert len(stored) == 2
    for name in stored:
        assert name.startswith(REDIS_KEY_PREFIX)
        assert "example.com" not in name
        assert "203.0.113" not in name


def test_release_keeps_earlier_failures_counted() -> None:
    redis = FakeRedis()
    throttle = make_throttle(redis, max_failures=2)

    run(throttle.record_failure(KEY))
    token = run(throttle.reserve([KEY]))
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve([KEY]))

    run(throttle.release([KEY], token))
    # One earlier failure remains on both the local and Redis stores.
    restored = run(throttle.reserve([KEY]))
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve([KEY]))
    assert restored


def test_local_store_is_bounded_and_evicts_oldest_keys() -> None:
    throttle = make_throttle(max_failures=1, max_keys=2)

    run(throttle.reserve(["email:k1@example.com"]))
    run(throttle.reserve(["email:k2@example.com"]))
    run(throttle.reserve(["email:k3@example.com"]))

    assert throttle.local_key_count == 2
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve(["email:k3@example.com"]))
    # The oldest key was evicted, so it can be reserved again without growing memory.
    assert run(throttle.reserve(["email:k1@example.com"]))
    assert throttle.local_key_count == 2

    with pytest.raises(ValueError):
        LoginThrottle(max_keys=0)


def test_redis_failure_reserve_falls_back_to_local_and_respects_cooldown() -> None:
    now = {"value": 100.0}
    redis = FakeRedis(fail=True)
    throttle = make_throttle(
        redis,
        max_failures=2,
        clock=lambda: 2_000.0,
        monotonic=lambda: now["value"],
        failure_cooldown_seconds=30.0,
    )

    run(throttle.reserve(["email:a@example.com"]))
    run(throttle.reserve(["email:a@example.com"]))
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve(["email:a@example.com"]))

    assert redis.calls == ["eval"]

    now["value"] += 31
    run(throttle.reserve(["email:b@example.com"]))
    assert len(redis.calls) == 2


def test_missing_redis_package_reserve_falls_back_to_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "redis.asyncio", None)
    throttle = LoginThrottle(redis_url="redis://127.0.0.1:6379/0", max_failures=1)

    assert run(throttle.reserve(["email:a@example.com"]))
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve(["email:a@example.com"]))


def test_redis_reserve_timeout_falls_back_without_blocking() -> None:
    class SlowEvalRedis(FakeRedis):
        async def eval(self, script: str, numkeys: int, *args: Any) -> int:
            await asyncio.sleep(1)
            return 1

    throttle = make_throttle(SlowEvalRedis(), max_failures=2, timeout_seconds=0.05)

    assert run(throttle.reserve(["email:a@example.com"]))
    assert run(throttle.reserve(["email:a@example.com"]))
    with pytest.raises(TooManyAttempts):
        run(throttle.reserve(["email:a@example.com"]))
