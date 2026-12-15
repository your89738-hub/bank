"""In-memory stand-ins for the repositories, so route tests need no database."""

from __future__ import annotations

from datetime import UTC, datetime

from app.models.enums import Branch, UserRole
from app.services.users import UserRecord, normalise_email

OWNER_ID = "507f1f77bcf86cd799439011"
ADMIN_ID = "507f1f77bcf86cd799439012"
PASSWORD = "openflow-2026-secret"


def make_user(
    *,
    user_id: str = OWNER_ID,
    email: str = "clerk@example.com",
    role: UserRole = UserRole.USER,
    is_active: bool = True,
    token_version: int = 0,
    password_hash: str | None = None,
) -> UserRecord:
    from app.core.security import hash_password

    return UserRecord(
        id=user_id,
        email=email,
        full_name="Daw Hla",
        role=role,
        branch=Branch.MEIKTILA,
        is_active=is_active,
        created_at=datetime.now(UTC),
        password_hash=password_hash or hash_password(PASSWORD),
        token_version=token_version,
    )


def make_admin(**kwargs) -> UserRecord:
    return make_user(
        user_id=ADMIN_ID, email="admin@example.com", role=UserRole.ADMIN, **kwargs
    )


class FakeUserRepository:
    """Same surface as `app.services.users.UserRepository`."""

    def __init__(self, *records: UserRecord) -> None:
        self.records: dict[str, UserRecord] = {record.id: record for record in records}
        self.last_login_updates: list[str] = []
        self.password_updates: list[tuple[str, str]] = []

    async def find_by_email(self, email: str) -> UserRecord | None:
        wanted = normalise_email(email)
        for record in self.records.values():
            if record.email.lower() == wanted:
                return record
        return None

    async def find_by_id(self, user_id: str) -> UserRecord | None:
        return self.records.get(user_id)

    async def touch_last_login(self, user_id: str) -> None:
        self.last_login_updates.append(user_id)

    async def update_password_hash(self, user_id: str, password_hash: str) -> None:
        self.password_updates.append((user_id, password_hash))
        record = self.records.get(user_id)
        if record is not None:
            self.records[user_id] = record.model_copy(
                update={"password_hash": password_hash}
            )

    async def bump_token_version(self, user_id: str) -> int:
        record = self.records.get(user_id)
        if record is None:
            return 0
        updated = record.token_version + 1
        self.records[user_id] = record.model_copy(update={"token_version": updated})
        return updated


class FakeAuditRepository:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def record(self, **kwargs) -> None:
        self.events.append(kwargs)

    def actions(self) -> list[str]:
        return [event["action"].value for event in self.events]

    def results(self) -> list[str]:
        return [event.get("detail", {}).get("result") for event in self.events]
