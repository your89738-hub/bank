"""Authorization rules (§4, §8): authenticated user, admin-only, owner scope.

The backend enforces permissions; the dashboard only reflects them (D11, D12). A General
User never receives another user's rows because listing queries are filtered by
`owner_scope` rather than checked after the fact.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import get_users
from app.core.security import TokenError, decode_access_token
from app.models.enums import UserRole
from app.services.users import UserPublic, UserRepository

BEARER = HTTPBearer(auto_error=False, description="JWT access token")

UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
    users: Annotated[UserRepository, Depends(get_users)],
) -> UserPublic:
    """Resolve the bearer token to a live account.

    A token stops working when the account is deactivated, soft-deleted, demoted to a
    different role, or when `token_version` moves (logout).
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UNAUTHENTICATED

    try:
        payload = decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await users.find_by_id(payload.user_id)
    if user is None or not user.is_active:
        raise UNAUTHENTICATED
    if user.role.value != payload.role or user.token_version != payload.token_version:
        raise UNAUTHENTICATED
    return user.to_public()


CurrentUser = Annotated[UserPublic, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> UserPublic:
    """Admin-only dependency. `users.role` is the source of the admin bit (D22)."""
    if user.role is not UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator permission is required",
        )
    return user


AdminUser = Annotated[UserPublic, Depends(require_admin)]


def owner_scope(user: UserPublic) -> dict[str, str]:
    """Query filter that limits a listing to the caller's own records (D11, D12).

    Admins see everything; a General User sees only rows they created.
    """
    return {} if user.is_admin else {"created_by": user.id}
