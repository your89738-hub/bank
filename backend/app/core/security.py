"""Password hashing and access tokens (§4, Phase 3).

Passwords are hashed with Argon2id. Tokens are short-lived JWTs carrying the user id,
the role and a version number. Bumping `users.token_version` invalidates every token
already issued to that user — that is how logout revokes a session without keeping a
token blacklist.
"""

from __future__ import annotations

import contextlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 200

_hasher = PasswordHasher()

# Verified when the account does not exist, so a failed login takes the same time
# whether or not the email is registered.
_DUMMY_HASH = _hasher.hash("openflow-timing-equaliser")


class TokenError(Exception):
    """Base class for token failures."""


class TokenExpired(TokenError):
    """The token was valid but has expired."""


class TokenInvalid(TokenError):
    """The token is malformed, unsigned, signed with another key, or missing claims."""


@dataclass(frozen=True, slots=True)
class AccessToken:
    token: str
    expires_in: int


@dataclass(frozen=True, slots=True)
class TokenPayload:
    user_id: str
    role: str
    token_version: int
    issued_at: datetime
    expires_at: datetime


def hash_password(password: str) -> str:
    validate_password(password)
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def spend_dummy_verification(password: str) -> None:
    """Burn one hash verification so timing does not reveal whether an email exists."""
    with contextlib.suppress(Exception):
        _hasher.verify(_DUMMY_HASH, password)


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def validate_password(password: str) -> None:
    """Length plus a letters-and-digits rule. Called on every new password."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"password must be at most {MAX_PASSWORD_LENGTH} characters")
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise ValueError("password must contain both letters and digits")


def create_access_token(
    *,
    user_id: str,
    role: str,
    token_version: int,
    now: datetime | None = None,
) -> AccessToken:
    settings.require_jwt_secret()
    issued_at = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.access_token_minutes)
    expires_at = issued_at + lifetime

    payload = {
        "sub": user_id,
        "role": role,
        "ver": token_version,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return AccessToken(token=token, expires_in=int(lifetime.total_seconds()))


def decode_access_token(token: str) -> TokenPayload:
    settings.require_jwt_secret()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "role", "ver", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpired("token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenInvalid("token is not valid") from exc

    try:
        return TokenPayload(
            user_id=str(payload["sub"]),
            role=str(payload["role"]),
            token_version=int(payload["ver"]),
            issued_at=datetime.fromtimestamp(int(payload["iat"]), UTC),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), UTC),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise TokenInvalid("token payload is incomplete") from exc
