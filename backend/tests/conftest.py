"""Test fixtures.

Settings that are secrets in production get deterministic test values, so the suite runs
without `backend/.env` and never touches Atlas.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Iterator

import pytest

from app.core.config import settings
from app.core.crypto import get_cipher
from app.core.throttle import login_throttle

TEST_JWT_SECRET = "test-only-secret-value-not-used-anywhere-else"
TEST_RAW_KEY = b"openflow-test-key-32-bytes-long!"  # exactly 32 bytes
TEST_ENCRYPTION_KEY = base64.b64encode(TEST_RAW_KEY).decode()


@pytest.fixture(autouse=True)
def test_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(settings, "jwt_secret", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "access_token_minutes", 15)
    monkeypatch.setattr(settings, "field_encryption_key", TEST_ENCRYPTION_KEY)
    asyncio.run(login_throttle.clear())
    get_cipher.cache_clear()
    yield
    get_cipher.cache_clear()
