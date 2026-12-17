"""Authentication routes: login, logout and the caller's own profile (Phase 3).

Deliberate choices:

- A wrong email and a wrong password return the same 401, so the endpoint cannot be used
  to discover registered addresses.
- A missing account still pays for one password verification, so response time does not
  leak the same fact.
- Logout bumps `users.token_version`, which invalidates every token already issued to
  that account without keeping a token blacklist.
- Every attempt is written to `audit_logs` (§4.3, §8).
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.deps import get_audit, get_users
from app.core.permissions import CurrentUser
from app.core.security import (
    create_access_token,
    hash_password,
    password_needs_rehash,
    spend_dummy_verification,
    verify_password,
)
from app.core.throttle import TooManyAttempts, login_throttle
from app.models.enums import AuditAction
from app.services.audit import AuditRepository
from app.services.users import UserPublic, UserRepository, normalise_email

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserPublic


class AccessTokenResponse(BaseModel):
    """A replacement token, issued after a password change."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


def _client_ip(request: Request) -> str | None:
    if request.client is None:
        return None
    return request.client.host


def _client_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _email_hash(email: str) -> str:
    """Short deterministic digest for audit details; never store the raw address."""
    return hashlib.sha256(email.encode("utf-8")).hexdigest()[:16]


def _login_keys(email: str, ip: str | None) -> list[str]:
    return [f"email:{email}", f"ip:{ip or 'unknown'}"]


def _password_keys(user_id: str, ip: str | None) -> list[str]:
    return [f"password:{user_id}", f"password-ip:{ip or 'unknown'}"]


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> TokenResponse:
    email = normalise_email(str(payload.email))
    ip = _client_ip(request)
    email_key, ip_key = _login_keys(email, ip)
    email_hash = _email_hash(email)

    # Reserve before password verification. Every key is checked and incremented
    # atomically, so concurrent guesses cannot slip past the limit; the reservation is
    # kept on failure and released/reset only after a successful sign-in.
    try:
        reservation = await login_throttle.reserve([email_key, ip_key])
    except TooManyAttempts as exc:
        await audit.record(
            action=AuditAction.LOGIN,
            entity="users",
            detail={"result": "throttled", "email_hash": email_hash},
            ip_address=ip,
            user_agent=_client_agent(request),
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
        ) from exc

    record = await users.find_by_email(email)

    if record is None:
        spend_dummy_verification(payload.password)
        await audit.record(
            action=AuditAction.LOGIN,
            entity="users",
            detail={"result": "unknown_account", "email_hash": email_hash},
            ip_address=ip,
            user_agent=_client_agent(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not verify_password(payload.password, record.password_hash) or not record.is_active:
        await audit.record(
            action=AuditAction.LOGIN,
            entity="users",
            actor_id=record.id,
            actor_role=record.role,
            entity_id=record.id,
            detail={"result": "bad_credentials"},
            ip_address=ip,
            user_agent=_client_agent(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if password_needs_rehash(record.password_hash):
        await users.update_password_hash(record.id, hash_password(payload.password))

    token = create_access_token(
        user_id=record.id,
        role=record.role.value,
        token_version=record.token_version,
    )
    await users.touch_last_login(record.id)
    await login_throttle.reset(email_key)
    await login_throttle.release([ip_key], reservation)
    await audit.record(
        action=AuditAction.LOGIN,
        entity="users",
        actor_id=record.id,
        actor_role=record.role,
        entity_id=record.id,
        detail={"result": "success"},
        ip_address=ip,
        user_agent=_client_agent(request),
    )

    return TokenResponse(
        access_token=token.token,
        expires_in=token.expires_in,
        user=record.to_public(),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    user: CurrentUser,
    request: Request,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    await users.bump_token_version(user.id)
    await audit.record(
        action=AuditAction.LOGOUT,
        entity="users",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=user.id,
        ip_address=_client_ip(request),
        user_agent=_client_agent(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserPublic)
async def read_me(user: CurrentUser) -> UserPublic:
    return user


@router.post("/password", response_model=AccessTokenResponse)
async def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    user: CurrentUser,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> AccessTokenResponse:
    """Change the caller's own password.

    Every token issued before the change stops working, because the password change bumps
    `token_version` like a logout does. A fresh token is returned so the session that made
    the change stays signed in.
    """
    ip = _client_ip(request)
    password_key, ip_key = _password_keys(user.id, ip)
    try:
        reservation = await login_throttle.reserve([password_key, ip_key])
    except TooManyAttempts as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
        ) from exc

    record = await users.find_by_id(user.id)
    if record is None or not verify_password(
        payload.current_password, record.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    # The current password was correct, so this was not a guessing failure.
    await login_throttle.reset(password_key)
    await login_throttle.release([ip_key], reservation)

    try:
        new_hash = hash_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    version = await users.change_password(user.id, new_hash)
    token = create_access_token(
        user_id=user.id, role=user.role.value, token_version=version
    )
    await audit.record(
        action=AuditAction.USER_MANAGE,
        entity="users",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=user.id,
        detail={"operation": "password_change", "self": True},
        ip_address=_client_ip(request),
        user_agent=_client_agent(request),
    )
    return AccessTokenResponse(
        access_token=token.token, expires_in=token.expires_in
    )
