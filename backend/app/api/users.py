"""Account management, administrator only (§4.2, D22).

There is no public registration: accounts exist because an administrator created them or
because `scripts/create-admin.py` created the first one.

Guard rails, all enforced here in the backend (D11 — the dashboard only reflects rules):

- an administrator cannot demote or deactivate themselves;
- the last administrator cannot be demoted, deactivated or deleted, so the system never
  ends up with nobody able to manage accounts;
- a General User always belongs to a branch, because the branch of an uploaded form comes
  from the uploader's profile, not from the form (D13);
- every change is written to `audit_logs` (§8).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.deps import get_audit, get_users
from app.core.permissions import AdminUser
from app.core.security import hash_password
from app.models.enums import AuditAction, Branch, UserRole
from app.services.audit import AuditRepository
from app.services.users import UserPublic, UserRepository

router = APIRouter(prefix="/users", tags=["users"])

MIN_PASSWORD_LENGTH = 12


class UserPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UserPublic]
    total: int
    page: int
    limit: int
    pages: int


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    role: UserRole = UserRole.USER
    branch: Branch | None = None
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class UserUpdate(BaseModel):
    """Partial update. Unset fields are left alone; `branch: null` clears the branch."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: UserRole | None = None
    branch: Branch | None = None
    is_active: bool | None = None


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


def _pages(total: int, limit: int) -> int:
    return 0 if total == 0 else (total + limit - 1) // limit


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


def _hashed(password: str) -> str:
    """`hash_password` applies the letters+digits rule and raises `ValueError`."""
    try:
        return hash_password(password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


async def _restore_if_no_active_admin(
    users: UserRepository,
    *,
    user_id: str,
    full_name: str,
    role: UserRole,
    branch: Branch | None,
    is_active: bool,
) -> None:
    """Converge after a concurrent last-admin change (D45).

    The mutation has already happened; if no active administrator is left, the target is
    restored to its previous state and the request fails with 409.
    """
    remaining = await users.count_accounts(role=UserRole.ADMIN, is_active=True)
    if remaining > 0:
        return
    await users.restore_account(
        user_id,
        full_name=full_name,
        role=role,
        branch=branch,
        is_active=is_active,
    )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="The last administrator cannot be changed or removed",
    )


@router.get("", response_model=UserPage)
async def list_users(
    _: AdminUser,
    users: Annotated[UserRepository, Depends(get_users)],
    search: Annotated[str | None, Query(max_length=60)] = None,
    role: UserRole | None = None,
    branch: Branch | None = None,
    is_active: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> UserPage:
    accounts, total = await users.list_accounts(
        search=search,
        role=role,
        branch=branch,
        is_active=is_active,
        page=page,
        limit=limit,
    )
    return UserPage(
        items=accounts, total=total, page=page, limit=limit, pages=_pages(total, limit)
    )


@router.post("", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    request: Request,
    admin: AdminUser,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> UserPublic:
    if payload.role is UserRole.USER and payload.branch is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A General User must be assigned a branch",
        )
    if await users.find_by_email(str(payload.email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That email is already registered",
        )

    created = await users.create(
        email=str(payload.email),
        password_hash=_hashed(payload.password),
        full_name=payload.full_name,
        role=payload.role,
        branch=payload.branch,
    )
    await audit.record(
        action=AuditAction.USER_MANAGE,
        entity="users",
        actor_id=admin.id,
        actor_role=admin.role,
        entity_id=created.id,
        detail={"operation": "create", "role": created.role.value},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return created


@router.patch("/{user_id}", response_model=UserPublic)
async def update_user(
    user_id: str,
    payload: UserUpdate,
    request: Request,
    admin: AdminUser,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> UserPublic:
    existing = await users.find_by_id(user_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No change was supplied",
        )
    for field in ("full_name", "role", "is_active"):
        if field in changes and changes[field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field} cannot be null",
            )

    if user_id == admin.id and (
        ("role" in changes and changes["role"] is not existing.role)
        or ("is_active" in changes and changes["is_active"] is False)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot demote or deactivate your own account",
        )

    resulting_role = changes.get("role", existing.role)
    resulting_branch = changes.get("branch", existing.branch)
    resulting_active = changes.get("is_active", existing.is_active)
    if resulting_role is UserRole.USER and resulting_branch is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A General User must be assigned a branch",
        )

    flat = {
        key: (value.value if isinstance(value, (UserRole, Branch)) else value)
        for key, value in changes.items()
    }
    updated = await users.update_account(user_id, flat)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    loses_active_admin = (
        existing.role is UserRole.ADMIN
        and existing.is_active
        and (resulting_role is not UserRole.ADMIN or resulting_active is False)
    )
    if loses_active_admin:
        await _restore_if_no_active_admin(
            users,
            user_id=user_id,
            full_name=existing.full_name,
            role=existing.role,
            branch=existing.branch,
            is_active=existing.is_active,
        )

    await audit.record(
        action=AuditAction.USER_MANAGE,
        entity="users",
        actor_id=admin.id,
        actor_role=admin.role,
        entity_id=user_id,
        detail={"operation": "update", "fields": sorted(changes)},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return updated


@router.post("/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    user_id: str,
    payload: PasswordReset,
    request: Request,
    admin: AdminUser,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    """Administrator reset. The account's existing sessions stop working."""
    if not await users.set_password(user_id, _hashed(payload.password)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    await audit.record(
        action=AuditAction.USER_MANAGE,
        entity="users",
        actor_id=admin.id,
        actor_role=admin.role,
        entity_id=user_id,
        detail={"operation": "password_reset"},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    request: Request,
    admin: AdminUser,
    users: Annotated[UserRepository, Depends(get_users)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    """Soft delete: the account is closed, the document stays (§4.3)."""
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot delete your own account",
        )
    existing = await users.find_by_id(user_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if not await users.soft_delete(user_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if existing.role is UserRole.ADMIN and existing.is_active:
        await _restore_if_no_active_admin(
            users,
            user_id=user_id,
            full_name=existing.full_name,
            role=existing.role,
            branch=existing.branch,
            is_active=existing.is_active,
        )

    await audit.record(
        action=AuditAction.USER_MANAGE,
        entity="users",
        actor_id=admin.id,
        actor_role=admin.role,
        entity_id=user_id,
        detail={"operation": "delete"},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
