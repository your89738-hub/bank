"""Password hashing and token tests. No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    TokenExpired,
    TokenInvalid,
    create_access_token,
    decode_access_token,
    hash_password,
    password_needs_rehash,
    spend_dummy_verification,
    validate_password,
    verify_password,
)


def test_password_round_trip() -> None:
    hashed = hash_password("correct-horse-2026")

    assert hashed != "correct-horse-2026"
    assert hashed.startswith("$argon2")
    assert verify_password("correct-horse-2026", hashed) is True
    assert verify_password("wrong-password-2026", hashed) is False


def test_same_password_hashes_differently() -> None:
    """Argon2 salts every hash, so two users never share a stored value."""
    assert hash_password("same-password-2026") != hash_password("same-password-2026")


def test_password_policy() -> None:
    with pytest.raises(ValueError, match="at least"):
        validate_password("short1")
    with pytest.raises(ValueError, match="letters and digits"):
        validate_password("letters-only-password")
    validate_password("openflow-2026-secret")


def test_invalid_hash_is_not_accepted() -> None:
    assert verify_password("anything-2026", "not-a-hash") is False


def test_dummy_verification_does_not_raise() -> None:
    spend_dummy_verification("whatever-2026")


def test_hash_does_not_need_rehash() -> None:
    assert password_needs_rehash(hash_password("openflow-2026-secret")) is False


def test_garbage_hash_needs_rehash() -> None:
    assert password_needs_rehash("not-a-hash") is True


def test_token_round_trip() -> None:
    issued = create_access_token(user_id="507f1f77bcf86cd799439011", role="admin", token_version=3)

    payload = decode_access_token(issued.token)

    assert payload.user_id == "507f1f77bcf86cd799439011"
    assert payload.role == "admin"
    assert payload.token_version == 3
    assert issued.expires_in == 15 * 60


def test_expired_token_is_rejected() -> None:
    issued = create_access_token(
        user_id="507f1f77bcf86cd799439011",
        role="user",
        token_version=0,
        now=datetime.now(UTC) - timedelta(hours=2),
    )

    with pytest.raises(TokenExpired):
        decode_access_token(issued.token)


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = jwt.encode(
        {"sub": "507f1f77bcf86cd799439011", "role": "admin", "ver": 0, "exp": 9999999999,
         "iat": 1},
        "a-different-key",
        algorithm="HS256",
    )

    with pytest.raises(TokenInvalid):
        decode_access_token(forged)


def test_token_missing_claims_is_rejected() -> None:
    incomplete = jwt.encode({"sub": "abc"}, settings.jwt_secret, algorithm="HS256")

    with pytest.raises(TokenInvalid):
        decode_access_token(incomplete)


def test_nonsense_token_is_rejected() -> None:
    with pytest.raises(TokenInvalid):
        decode_access_token("not.a.token")
