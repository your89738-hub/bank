"""In-memory stand-ins for the repositories, so route tests need no database.

Each fake mirrors the public surface of the real repository closely enough that a route
cannot tell the difference. Behaviour that belongs to the database (encryption, indexes)
is *not* simulated; masking is, because the API contract depends on it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count
from typing import Any

from app.core.masking import mask_address, mask_name, mask_nrc, mask_phone
from app.models.enums import AccountType, AuditAction, Branch, RecordStatus, UserRole
from app.services.audit import AuditEvent
from app.services.customers import CustomerRow
from app.services.users import UserPublic, UserRecord, normalise_email

OWNER_ID = "507f1f77bcf86cd799439011"
ADMIN_ID = "507f1f77bcf86cd799439012"
OTHER_ID = "507f1f77bcf86cd799439013"
PASSWORD = "openflow-2026-secret"

_ids = count(1)


def next_id() -> str:
    return f"507f1f77bcf86cd79943{next(_ids):04d}"


def make_user(
    *,
    user_id: str = OWNER_ID,
    email: str = "clerk@example.com",
    full_name: str = "Daw Hla",
    role: UserRole = UserRole.USER,
    branch: Branch | None = Branch.MEIKTILA,
    is_active: bool = True,
    token_version: int = 0,
    password_hash: str | None = None,
) -> UserRecord:
    from app.core.security import hash_password

    return UserRecord(
        id=user_id,
        email=email,
        full_name=full_name,
        role=role,
        branch=branch,
        is_active=is_active,
        created_at=datetime.now(UTC),
        password_hash=password_hash or hash_password(PASSWORD),
        token_version=token_version,
    )


def make_admin(**kwargs: Any) -> UserRecord:
    kwargs.setdefault("user_id", ADMIN_ID)
    kwargs.setdefault("email", "admin@example.com")
    kwargs.setdefault("full_name", "Admin")
    return make_user(role=UserRole.ADMIN, **kwargs)


class FakeUserRepository:
    """Same surface as `app.services.users.UserRepository`."""

    def __init__(self, *records: UserRecord) -> None:
        self.records: dict[str, UserRecord] = {record.id: record for record in records}
        self.last_login_updates: list[str] = []
        self.password_updates: list[tuple[str, str]] = []
        self.deleted: list[str] = []

    async def find_by_email(self, email: str) -> UserRecord | None:
        wanted = normalise_email(email)
        for record in self._live():
            if record.email.lower() == wanted:
                return record
        return None

    async def find_by_id(self, user_id: str) -> UserRecord | None:
        return self.records.get(user_id)

    def _live(self) -> list[UserRecord]:
        return [record for record in self.records.values() if record.id not in self.deleted]

    async def touch_last_login(self, user_id: str) -> None:
        self.last_login_updates.append(user_id)

    async def update_password_hash(self, user_id: str, password_hash: str) -> None:
        self.password_updates.append((user_id, password_hash))
        record = self.records.get(user_id)
        if record is not None:
            self.records[user_id] = record.model_copy(update={"password_hash": password_hash})

    async def bump_token_version(self, user_id: str) -> int:
        record = self.records.get(user_id)
        if record is None:
            return 0
        updated = record.token_version + 1
        self.records[user_id] = record.model_copy(update={"token_version": updated})
        return updated

    async def change_password(self, user_id: str, password_hash: str) -> int:
        record = self.records.get(user_id)
        if record is None:
            return 0
        updated = record.token_version + 1
        self.records[user_id] = record.model_copy(
            update={"password_hash": password_hash, "token_version": updated}
        )
        return updated

    async def list_accounts(
        self,
        *,
        search: str | None = None,
        role: UserRole | None = None,
        branch: Branch | None = None,
        is_active: bool | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[UserPublic], int]:
        accounts = self._live()
        if role is not None:
            accounts = [a for a in accounts if a.role is role]
        if branch is not None:
            accounts = [a for a in accounts if a.branch is branch]
        if is_active is not None:
            accounts = [a for a in accounts if a.is_active is is_active]
        if search:
            needle = search.strip().lower()
            accounts = [
                a
                for a in accounts
                if needle in a.email.lower() or needle in a.full_name.lower()
            ]
        accounts.sort(key=lambda a: a.created_at, reverse=True)
        window = accounts[(page - 1) * limit : page * limit]
        return [account.to_public() for account in window], len(accounts)

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str,
        role: UserRole,
        branch: Branch | None = None,
    ) -> UserPublic:
        record = UserRecord(
            id=next_id(),
            email=normalise_email(email),
            full_name=full_name,
            role=role,
            branch=branch,
            is_active=True,
            created_at=datetime.now(UTC),
            password_hash=password_hash,
            token_version=0,
        )
        self.records[record.id] = record
        return record.to_public()

    async def update_account(self, user_id: str, changes: dict) -> UserPublic | None:
        record = self.records.get(user_id)
        if record is None or user_id in self.deleted:
            return None
        update = {key: value for key, value in changes.items() if key in type(record).model_fields}
        # `model_copy` skips validation, so rebuild through the model's own validator.
        updated = UserRecord.model_validate(
            {**record.model_dump(), **update, "token_version": record.token_version + 1}
        )
        self.records[user_id] = updated
        return updated.to_public()

    async def set_password(self, user_id: str, password_hash: str) -> bool:
        record = self.records.get(user_id)
        if record is None or user_id in self.deleted:
            return False
        self.records[user_id] = record.model_copy(
            update={
                "password_hash": password_hash,
                "token_version": record.token_version + 1,
            }
        )
        return True

    async def soft_delete(self, user_id: str) -> bool:
        record = self.records.get(user_id)
        if record is None or user_id in self.deleted:
            return False
        self.deleted.append(user_id)
        self.records[user_id] = record.model_copy(
            update={"is_active": False, "token_version": record.token_version + 1}
        )
        return True

    async def count_by_role(self) -> dict[str, int]:
        counts = {"admin": 0, "user": 0}
        for record in self._live():
            counts[record.role.value] += 1
        return counts

    async def count_accounts(
        self, *, role: UserRole | None = None, is_active: bool | None = None
    ) -> int:
        accounts = self._live()
        if role is not None:
            accounts = [a for a in accounts if a.role is role]
        if is_active is not None:
            accounts = [a for a in accounts if a.is_active is is_active]
        return len(accounts)


class FakeAuditRepository:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def record(self, **kwargs: Any) -> None:
        self.events.append({"id": next_id(), "created_at": datetime.now(UTC), **kwargs})

    async def list_events(
        self,
        *,
        action: AuditAction | None = None,
        actor_id: str | None = None,
        entity: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[AuditEvent], int]:
        events = list(reversed(self.events))
        if action is not None:
            events = [e for e in events if e["action"] is action]
        if actor_id is not None:
            events = [e for e in events if e.get("actor_id") == actor_id]
        if entity is not None:
            events = [e for e in events if e.get("entity") == entity]
        window = events[(page - 1) * limit : page * limit]
        return [self._event(event) for event in window], len(events)

    @staticmethod
    def _event(event: dict) -> AuditEvent:
        return AuditEvent(
            id=event["id"],
            actor_id=event.get("actor_id"),
            actor_role=event.get("actor_role"),
            action=event["action"],
            entity=event["entity"],
            entity_id=event.get("entity_id"),
            detail=event.get("detail") or {},
            ip_address=event.get("ip_address"),
            user_agent=event.get("user_agent"),
            created_at=event["created_at"],
        )

    def actions(self) -> list[str]:
        return [event["action"].value for event in self.events]

    def results(self) -> list[str]:
        return [event.get("detail", {}).get("result") for event in self.events]

    def operations(self) -> list[str]:
        return [event.get("detail", {}).get("operation") for event in self.events]


def make_customer(
    *,
    row_id: str = "507f1f77bcf86cd799439021",
    customer_id: str = "CUS-000001",
    form_id: str = "FRM-000001",
    full_name: str = "Aung Aung",
    nrc_number: str = "12/ABC(N)123456",
    date_of_birth: str = "1990-05-04",
    phone_number: str = "09771234567",
    address: str = "No. 12, Meiktila",
    branch: Branch = Branch.MEIKTILA,
    account_type: AccountType = AccountType.SAVINGS,
    initial_deposit: int = 50_000,
    status: RecordStatus = RecordStatus.APPROVED,
    created_by: str = OWNER_ID,
    created_at: datetime | None = None,
) -> dict:
    return {
        "_id": row_id,
        "customer_id": customer_id,
        "form_id": form_id,
        "full_name": full_name,
        "nrc_number": nrc_number,
        "date_of_birth": date_of_birth,
        "phone_number": phone_number,
        "address": address,
        "branch": branch.value,
        "account_type": account_type.value,
        "initial_deposit": initial_deposit,
        "status": status.value,
        "created_by": created_by,
        "created_at": created_at or datetime.now(UTC),
    }


class FakeCustomerRepository:
    """Same surface as `app.services.customers.CustomerRepository`."""

    def __init__(self, *documents: dict) -> None:
        self.documents: list[dict] = list(documents)

    def _visible(self, viewer: UserPublic) -> list[dict]:
        if viewer.is_admin:
            return list(self.documents)
        return [d for d in self.documents if d["created_by"] == viewer.id]

    def _row(self, document: dict, viewer: UserPublic, *, reveal: bool) -> CustomerRow:
        masked = not (reveal or document["created_by"] == viewer.id)
        shown = (
            {
                **document,
                "full_name": mask_name(document["full_name"]),
                "nrc_number": mask_nrc(document["nrc_number"]),
                "phone_number": mask_phone(document["phone_number"]),
                "address": mask_address(document["address"]),
            }
            if masked
            else document
        )
        from datetime import date

        return CustomerRow(
            id=document["_id"],
            customer_id=document["customer_id"],
            form_id=document["form_id"],
            full_name=shown["full_name"],
            nrc_number=shown["nrc_number"],
            date_of_birth=date.fromisoformat(document["date_of_birth"])
            if isinstance(document["date_of_birth"], str)
            else document["date_of_birth"],
            phone_number=shown["phone_number"],
            address=shown["address"],
            branch=document["branch"],
            account_type=document["account_type"],
            initial_deposit=document["initial_deposit"],
            status=document["status"],
            created_by=document["created_by"],
            created_at=document["created_at"],
            masked=masked,
        )

    async def list_rows(
        self,
        viewer: UserPublic,
        *,
        search: str | None = None,
        branch: Branch | None = None,
        status: RecordStatus | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[CustomerRow], int]:
        rows = self._visible(viewer)
        if branch is not None:
            rows = [r for r in rows if r["branch"] == branch.value]
        if status is not None:
            rows = [r for r in rows if r["status"] == status.value]
        if search:
            needle = search.strip().lower()
            rows = [
                r
                for r in rows
                if needle in r["customer_id"].lower() or needle in r["form_id"].lower()
            ]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        window = rows[(page - 1) * limit : page * limit]
        return [self._row(r, viewer, reveal=False) for r in window], len(rows)

    async def get_row(
        self, viewer: UserPublic, record_id: str
    ) -> CustomerRow | None:
        for document in self._visible(viewer):
            if document["_id"] == record_id:
                return self._row(document, viewer, reveal=True)
        return None

    async def soft_delete(self, viewer: UserPublic, record_id: str) -> bool:
        for document in self._visible(viewer):
            if document["_id"] == record_id:
                self.documents.remove(document)
                return True
        return False

    async def count(
        self, viewer: UserPublic, *, status: RecordStatus | None = None
    ) -> int:
        rows = self._visible(viewer)
        if status is not None:
            rows = [r for r in rows if r["status"] == status.value]
        return len(rows)

    async def count_created_since(self, viewer: UserPublic, moment: datetime) -> int:
        return sum(
            1 for r in self._visible(viewer) if r["created_at"] >= moment
        )

    async def count_by_branch(self, viewer: UserPublic) -> list[tuple[str, int]]:
        tallies: dict[str, int] = {}
        for document in self._visible(viewer):
            tallies[document["branch"]] = tallies.get(document["branch"], 0) + 1
        return sorted(tallies.items(), key=lambda item: (-item[1], item[0]))
