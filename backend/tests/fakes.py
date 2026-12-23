"""In-memory stand-ins for the repositories, so route tests need no database.

Each fake mirrors the public surface of the real repository closely enough that a route
cannot tell the difference. Behaviour that belongs to the database (encryption, indexes)
is *not* simulated; masking is, because the API contract depends on it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from copy import deepcopy
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import Any

from app.core.masking import (
    mask_address,
    mask_name,
    mask_nrc,
    mask_phone,
    mask_text,
)
from app.core.storage import LocalStorage, StagedFile, StorageBackend, StoredBlob
from app.models.enums import (
    AccountType,
    AuditAction,
    Branch,
    PipelineStage,
    RecordStatus,
    RpaStatus,
    StageState,
    UserRole,
)
from app.models.fields import EXTENDED_FIELDS, FIELD_ORDER, MASK_KINDS
from app.services.audit import AuditEvent
from app.services.customers import (
    ApprovedCustomer,
    CustomerExistsError,
    CustomerRow,
    new_customer_id,
)
from app.services.extractions import ExtractionRow
from app.services.forms import MAX_FORM_PAGES, FormFile, FormPageRow, FormRow
from app.services.report_repository import ExtractionData, ProcessingData, UserLabel
from app.services.rpa_logs import RpaLogRow, RpaRepository
from app.services.training_pool import TrainingPoolRepository
from app.services.users import UserPublic, UserRecord, normalise_email
from app.services.verifications import FieldChangeRow, VerificationRow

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

    async def names_for(self, user_ids: Iterable[str]) -> dict[str, str]:
        wanted = set(user_ids)
        return {
            record.id: record.full_name
            for record in self.records.values()
            if record.id in wanted
        }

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

    async def restore_account(
        self,
        user_id: str,
        *,
        full_name: str,
        role: UserRole,
        branch: Branch | None,
        is_active: bool,
    ) -> UserPublic | None:
        record = self.records.get(user_id)
        if record is None:
            return None
        if user_id in self.deleted:
            self.deleted.remove(user_id)
        restored = UserRecord.model_validate(
            {
                **record.model_dump(),
                "full_name": full_name,
                "role": role,
                "branch": branch,
                "is_active": is_active,
                "token_version": record.token_version + 1,
            }
        )
        self.records[user_id] = restored
        return restored.to_public()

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
    initial_deposit: int | None = 50_000,
    status: RecordStatus = RecordStatus.APPROVED,
    created_by: str = OWNER_ID,
    created_at: datetime | None = None,
    **extended: Any,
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
        **{field: None for field in EXTENDED_FIELDS},
        **extended,
        "status": status.value,
        "created_by": created_by,
        "created_at": created_at or datetime.now(UTC),
    }


_CUSTOMER_MASKERS = {
    "name": mask_name,
    "nrc": mask_nrc,
    "phone": mask_phone,
    "address": mask_address,
    "text": mask_text,
}


def _display_date(value: Any) -> Any:
    from datetime import date as date_type

    if value is None or isinstance(value, date_type):
        return value
    try:
        return date_type.fromisoformat(str(value))
    except ValueError:
        return str(value)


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
        shown = dict(document)
        if masked:
            for field, kind in MASK_KINDS.items():
                value = shown.get(field)
                if value is not None:
                    shown[field] = _CUSTOMER_MASKERS[kind](str(value))
        values: dict[str, Any] = {}
        for field in FIELD_ORDER:
            value = shown.get(field)
            if field == "date_of_birth":
                value = _display_date(document.get("date_of_birth"))
            elif field in {"form_date", "minor_date_of_birth"}:
                value = _display_date(value)
            values[field] = value
        if values.get("initial_deposit") is not None:
            values["initial_deposit"] = int(values["initial_deposit"])
        return CustomerRow(
            id=document["_id"],
            customer_id=document["customer_id"],
            form_id=document["form_id"],
            **values,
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

    async def create_verified(
        self, *, viewer: UserPublic, form_id: str, fields
    ) -> CustomerRow:
        if any(
            d["form_id"] == form_id and not d.get("deleted_at")
            for d in self.documents
        ):
            raise CustomerExistsError(form_id)
        document = {
            "_id": next_id(),
            "customer_id": new_customer_id(),
            "form_id": form_id,
            **fields.model_dump(mode="json"),
            "status": RecordStatus.APPROVED.value,
            "created_by": viewer.id,
            "created_at": datetime.now(UTC),
        }
        self.documents.append(document)
        return self._row(document, viewer, reveal=True)

    @staticmethod
    def _approved(document: dict) -> ApprovedCustomer:
        from datetime import date

        return ApprovedCustomer(
            customer_id=document["customer_id"],
            form_id=document["form_id"],
            owner_id=document["created_by"],
            full_name=document["full_name"],
            nrc_number=document["nrc_number"],
            date_of_birth=(
                date.fromisoformat(document["date_of_birth"])
                if isinstance(document["date_of_birth"], str)
                else document["date_of_birth"]
            ),
            phone_number=document["phone_number"],
            address=document["address"],
            branch=Branch(document["branch"]),
            account_type=AccountType(document["account_type"]),
            initial_deposit=(
                None
                if document.get("initial_deposit") is None
                else int(document["initial_deposit"])
            ),
        )

    async def list_approved_for_rpa(self, *, limit: int = 1000) -> list[ApprovedCustomer]:
        approved = [
            document
            for document in self.documents
            if not document.get("deleted_at")
            and document.get("status") == RecordStatus.APPROVED.value
        ]
        approved.sort(key=lambda document: document["created_at"])
        return [self._approved(document) for document in approved[:limit]]

    async def get_approved_for_rpa(self, customer_id: str) -> ApprovedCustomer | None:
        for document in self.documents:
            if (
                document["customer_id"] == customer_id
                and not document.get("deleted_at")
                and document.get("status") == RecordStatus.APPROVED.value
            ):
                return self._approved(document)
        return None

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


class FakeStorage(StorageBackend):
    """Real staging on disk (so size/hash checks run) with blobs held in memory."""

    def __init__(self, root: Path) -> None:
        self._disk = LocalStorage(root)
        self.bucket = "test-bucket"
        self.blobs: dict[str, bytes] = {}

    async def stage(self, chunks: AsyncIterator[bytes], *, max_bytes: int) -> StagedFile:
        return await self._disk.stage(chunks, max_bytes=max_bytes)

    async def commit(self, staged: StagedFile, key: str) -> StoredBlob:
        self.blobs[key] = staged.path.read_bytes()
        await self._disk.discard(staged)
        return StoredBlob(key=key, sha256=staged.sha256, size_bytes=staged.size)

    async def discard(self, staged: StagedFile) -> None:
        await self._disk.discard(staged)

    async def stream(self, key: str) -> AsyncIterator[bytes]:
        data = self.blobs[key]
        for start in range(0, len(data), 65_536):
            yield data[start : start + 65_536]

    async def delete(self, key: str) -> None:
        self.blobs.pop(key, None)

    async def exists(self, key: str) -> bool:
        return key in self.blobs


class _FakeCursor:
    def __init__(self, documents: list[dict]) -> None:
        self._documents = documents

    def sort(self, key: str, direction: int) -> _FakeCursor:
        self._documents.sort(key=lambda d: d.get(key), reverse=direction < 0)
        return self

    def skip(self, count: int) -> _FakeCursor:
        self._documents = self._documents[count:]
        return self

    def limit(self, count: int) -> _FakeCursor:
        self._documents = self._documents[:count]
        return self

    async def to_list(self, length: int | None = None) -> list[dict]:
        del length
        return [deepcopy(document) for document in self._documents]


class FakeTrainingCollection:
    """Minimal async collection covering the D50 repository's Mongo operations."""

    def __init__(self) -> None:
        self.docs: list[dict] = []

    @staticmethod
    def _matches(document: dict, query: dict) -> bool:
        for key, expected in query.items():
            value = document.get(key)
            if isinstance(expected, dict):
                if "$gt" in expected and not (value is not None and value > expected["$gt"]):
                    return False
                if "$lte" in expected and not (value is not None and value <= expected["$lte"]):
                    return False
            elif value != expected:
                return False
        return True

    async def insert_one(self, document: dict):
        stored = deepcopy(document)
        stored["_id"] = next_id()
        self.docs.append(stored)

        class _Result:
            inserted_id = stored["_id"]

        return _Result()

    def find(self, query: dict, projection: dict | None = None) -> _FakeCursor:
        matched = []
        for document in self.docs:
            if self._matches(document, query):
                item = deepcopy(document)
                if projection:
                    keep = {key for key, flag in projection.items() if flag}
                    item = {key: item.get(key) for key in keep if key in item}
                matched.append(item)
        return _FakeCursor(matched)

    async def find_one(self, query: dict) -> dict | None:
        for document in self.docs:
            if self._matches(document, query):
                return deepcopy(document)
        return None

    async def count_documents(self, query: dict) -> int:
        return sum(1 for document in self.docs if self._matches(document, query))

    async def update_one(self, query: dict, update: dict):
        matched = 0
        modified = 0
        for document in self.docs:
            if self._matches(document, query):
                matched += 1
                document.update(update.get("$set", {}))
                modified += 1
                break

        class _Result:
            pass

        result = _Result()
        result.matched_count = matched
        result.modified_count = modified
        return result

    async def delete_many(self, query: dict):
        before = len(self.docs)
        self.docs[:] = [d for d in self.docs if not self._matches(d, query)]

        class _Result:
            pass

        result = _Result()
        result.deleted_count = before - len(self.docs)
        return result


class FakeTrainingDatabase:
    def __init__(self) -> None:
        self.collection = FakeTrainingCollection()

    def __getitem__(self, name: str) -> FakeTrainingCollection:
        assert name == "training_samples"
        return self.collection


def make_training_pool() -> TrainingPoolRepository:
    """Real D50 repository over an in-memory collection."""
    return TrainingPoolRepository(FakeTrainingDatabase())  # type: ignore[arg-type]


def make_form(
    *,
    form_id: str = "FRM-2026-ABC123",
    owner_id: str = OWNER_ID,
    branch: Branch = Branch.MEIKTILA,
    original_filename: str = "scan.png",
    content_type: str = "image/png",
    size_bytes: int = 1024,
    status: RecordStatus = RecordStatus.DRAFT,
    sha256: str = "a" * 64,
    object_key: str | None = None,
    created_at: datetime | None = None,
    training_consent: bool = False,
) -> dict:
    return {
        "_id": next_id(),
        "form_id": form_id,
        "owner_id": owner_id,
        "branch": branch.value,
        "original_filename": original_filename,
        "content_type": content_type,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "bucket": "test-bucket",
        "object_key": object_key or f"forms/{owner_id}/{sha256}.png",
        "status": status.value,
        "training_consent": training_consent,
        "created_at": created_at or datetime.now(UTC),
    }


class FakeFormRepository:
    """Same surface as `app.services.forms.FormRepository`."""

    def __init__(self, *documents: dict) -> None:
        self.documents: list[dict] = list(documents)
        self.received: list[str] = []
        self.stages: dict[tuple[str, str], tuple[StageState, str | None]] = {}
        self.stage_history: list[tuple[str, str, str, str | None]] = []

    def _visible(self, viewer: UserPublic) -> list[dict]:
        if viewer.is_admin:
            return list(self.documents)
        return [d for d in self.documents if d["owner_id"] == viewer.id]

    @staticmethod
    def _row(document: dict) -> FormRow:
        pages = [
            FormPageRow(
                index=0,
                original_filename=document["original_filename"],
                content_type=document["content_type"],
                size_bytes=document["size_bytes"],
                created_at=document["created_at"],
            )
        ]
        for offset, page in enumerate(document.get("pages") or [], start=1):
            pages.append(
                FormPageRow(
                    index=offset,
                    original_filename=page["original_filename"],
                    content_type=page["content_type"],
                    size_bytes=page["size_bytes"],
                    created_at=page["created_at"],
                )
            )
        return FormRow(
            id=document["_id"],
            form_id=document["form_id"],
            branch=document["branch"],
            original_filename=document["original_filename"],
            content_type=document["content_type"],
            size_bytes=document["size_bytes"],
            status=document["status"],
            owner_id=document["owner_id"],
            created_at=document["created_at"],
            training_consent=bool(document.get("training_consent", False)),
            pages=pages,
            page_count=len(pages),
        )

    async def find_duplicate(self, owner_id: str, sha256: str) -> FormRow | None:
        for document in self.documents:
            if document["owner_id"] == owner_id and document["sha256"] == sha256:
                return self._row(document)
        return None

    async def create(
        self,
        *,
        viewer: UserPublic,
        branch: Branch,
        form_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        bucket: str,
        object_key: str,
        training_consent: bool = False,
    ) -> tuple[FormRow, bool]:
        existing = await self.find_duplicate(viewer.id, sha256)
        if existing is not None:
            return existing.model_copy(update={"duplicate": True}), True
        document = {
            "_id": next_id(),
            "form_id": form_id,
            "owner_id": viewer.id,
            "branch": branch.value,
            "original_filename": original_filename,
            "content_type": content_type,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "bucket": bucket,
            "object_key": object_key,
            "status": RecordStatus.DRAFT.value,
            "training_consent": bool(training_consent),
            "created_at": datetime.now(UTC),
        }
        self.documents.append(document)
        return self._row(document), False

    async def mark_received(self, form_id: str, *, message: str | None = None) -> None:
        self.received.append(form_id)

    async def start_stage(
        self, form_id: str, stage: PipelineStage, *, message: str | None = None
    ) -> None:
        self.stages[(form_id, stage.value)] = (StageState.RUNNING, message)
        self.stage_history.append((form_id, stage.value, StageState.RUNNING.value, message))

    async def finish_stage(
        self,
        form_id: str,
        stage: PipelineStage,
        *,
        state: StageState = StageState.DONE,
        message: str | None = None,
    ) -> None:
        self.stages[(form_id, stage.value)] = (state, message)
        self.stage_history.append((form_id, stage.value, state.value, message))

    async def set_status(
        self,
        form_id: str,
        status: RecordStatus,
        *,
        expected: RecordStatus | None = None,
    ) -> bool:
        for document in self.documents:
            if document["form_id"] == form_id:
                if expected is not None and document["status"] != expected.value:
                    return False
                document["status"] = status.value
                return True
        return False

    async def list_rows(
        self,
        viewer: UserPublic,
        *,
        search: str | None = None,
        branch: Branch | None = None,
        status: RecordStatus | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[FormRow], int]:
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
                if needle in r["form_id"].lower()
                or needle in r["original_filename"].lower()
            ]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        window = rows[(page - 1) * limit : page * limit]
        return [self._row(row) for row in window], len(rows)

    async def get_row(self, viewer: UserPublic, form_id: str) -> FormRow | None:
        for document in self._visible(viewer):
            if document["form_id"] == form_id:
                return self._row(document)
        return None

    async def get_file(self, viewer: UserPublic, form_id: str) -> FormFile | None:
        for document in self._visible(viewer):
            if document["form_id"] == form_id:
                return FormFile(
                    key=document["object_key"],
                    content_type=document["content_type"],
                    filename=document["original_filename"],
                    size_bytes=document["size_bytes"],
                )
        return None

    async def append_page(
        self,
        *,
        viewer: UserPublic,
        form_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        object_key: str,
        now: datetime | None = None,
    ) -> FormRow | None:
        for document in self._visible(viewer):
            if document["form_id"] != form_id:
                continue
            if document["status"] != RecordStatus.DRAFT.value:
                return None
            pages = document.setdefault("pages", [])
            if len(pages) >= MAX_FORM_PAGES - 1:
                return None
            if document["sha256"] == sha256 or any(
                page["sha256"] == sha256 for page in pages
            ):
                return None
            pages.append(
                {
                    "original_filename": original_filename,
                    "content_type": content_type,
                    "size_bytes": size_bytes,
                    "sha256": sha256,
                    "object_key": object_key,
                    "created_at": now or datetime.now(UTC),
                }
            )
            return self._row(document)
        return None

    async def page_has_sha(self, form_id: str, sha256: str) -> bool:
        for document in self.documents:
            if document["form_id"] != form_id:
                continue
            if document["sha256"] == sha256:
                return True
            return any(page["sha256"] == sha256 for page in document.get("pages") or [])
        return False

    async def get_page_file(
        self, viewer: UserPublic, form_id: str, page_index: int
    ) -> FormFile | None:
        if page_index < 0:
            return None
        for document in self._visible(viewer):
            if document["form_id"] != form_id:
                continue
            if page_index == 0:
                return FormFile(
                    key=document["object_key"],
                    content_type=document["content_type"],
                    filename=document["original_filename"],
                    size_bytes=document["size_bytes"],
                )
            pages = document.get("pages") or []
            if page_index > len(pages):
                return None
            page = pages[page_index - 1]
            return FormFile(
                key=page["object_key"],
                content_type=page["content_type"],
                filename=page["original_filename"],
                size_bytes=page["size_bytes"],
            )
        return None

    async def withdraw_training_consent(self, viewer: UserPublic, form_id: str) -> bool:
        for document in self._visible(viewer):
            if document["form_id"] == form_id:
                document["training_consent"] = False
                return True
        return False

    async def soft_delete(self, viewer: UserPublic, form_id: str) -> bool:
        for document in self._visible(viewer):
            if document["form_id"] == form_id:
                self.documents.remove(document)
                return True
        return False


def make_engine_result(
    *,
    fields: dict[str, Any] | None = None,
    confidence: dict[str, Any] | None = None,
    nrc_digits: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """A valid Phase 6 `extract_form(...).to_dict()` payload for fake-engine tests.

    Defaults to the legacy `v1-provisional` template. Pass
    `template_version="v2-mcb-2026"` to get a real-template-shaped payload where
    `phone_number`/`initial_deposit` and the NRC digit groups are absent.
    """
    template_version = str(overrides.get("template_version", "v1-provisional"))
    provisional = template_version == "v1-provisional"
    base_fields: dict[str, Any] = {key: None for key in FIELD_ORDER}
    base_fields.update(
        {
            "date_of_birth": "1990-05-04",
            "phone_number": "09771234567" if provisional else None,
            "account_type": "Savings",
            "initial_deposit": 50000 if provisional else None,
        }
    )
    base_confidence: dict[str, Any] = {key: None for key in FIELD_ORDER}
    base_confidence.update(
        {
            "nrc_number": 0.92 if provisional else None,
            "date_of_birth": 0.95,
            "phone_number": 0.9 if provisional else None,
            "account_type": 0.96,
            "initial_deposit": 0.93 if provisional else None,
        }
    )
    payload: dict[str, Any] = {
        "engine_version": "openflow-ai-0.7.0",
        "template_id": "openflow-account-opening",
        "template_version": template_version,
        "fields": base_fields,
        "confidence": base_confidence,
        "nrc_digits": (
            {"township": "12", "serial": "123456"}
            if provisional
            else {"township": None, "serial": None}
        ),
        "warnings": [],
        "image": {
            "original_size": [1000, 1414],
            "canonical_size": [1000, 1414],
            "page": {"method": "contour", "confidence": 0.97},
        },
        "field_boxes": {"date_of_birth": {"kind": "date_digits", "box": {"x": 1, "y": 2}}},
        "evidence": {"phone_number": {"digits": "09771234567"}},
        "timings_ms": {"preprocess": 12.5, "extract": 20.0, "total": 32.5},
    }
    if fields:
        payload["fields"] = {**payload["fields"], **fields}
    if confidence:
        payload["confidence"] = {**payload["confidence"], **confidence}
    if nrc_digits is not None:
        payload["nrc_digits"] = {**payload["nrc_digits"], **nrc_digits}
    if warnings is not None:
        payload["warnings"] = list(warnings)
    payload.update(overrides)
    return deepcopy(payload)


class FakeExtractionEngine:
    """Deterministic stand-in for `LocalExtractionEngine`."""

    def __init__(
        self,
        result: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result if result is not None else make_engine_result()
        self.error = error
        self.calls = 0
        self.images: list[bytes] = []
        self.capture_samples: list[dict[str, Any]] = []
        self.capture_error: Exception | None = None
        self.capture_calls: list[dict[str, Any]] = []

    def capture_training_samples(
        self, image: bytes, fields: dict[str, Any]
    ) -> list[dict[str, Any]]:
        self.capture_calls.append({"image": image, "fields": deepcopy(fields)})
        if self.capture_error is not None:
            raise self.capture_error
        return deepcopy(self.capture_samples)

    def extract(self, image: bytes) -> dict[str, Any]:
        self.calls += 1
        self.images.append(image)
        if self.error is not None:
            raise self.error
        return deepcopy(self.result)


class FakeExtractionRepository:
    """Same surface as `app.services.extractions.ExtractionRepository`."""

    def __init__(self) -> None:
        self.rows: list[ExtractionRow] = []
        self.saved: list[dict[str, Any]] = []
        self.error: Exception | None = None

    async def save(self, **kwargs: Any) -> ExtractionRow:
        if self.error is not None:
            raise self.error
        form_id = kwargs["form_id"]
        attempt = (
            max((row.attempt for row in self.rows if row.form_id == form_id), default=0) + 1
        )
        row = ExtractionRow(
            id=next_id(),
            form_id=form_id,
            fields=kwargs["fields"],
            confidence=kwargs["confidence"],
            nrc_digits=kwargs["nrc_digits"],
            warnings=list(kwargs["warnings"]),
            validation=kwargs["validation"],
            template_version=kwargs["template_version"],
            engine_version=kwargs["engine_version"],
            attempt=attempt,
            image=dict(kwargs["image"]),
            field_boxes=dict(kwargs["field_boxes"]),
            timings_ms=dict(kwargs["timings_ms"]),
            created_at=datetime.now(UTC),
        )
        self.rows.append(row)
        self.saved.append(kwargs)
        return row

    async def latest(self, form_id: str) -> ExtractionRow | None:
        candidates = [row for row in self.rows if row.form_id == form_id]
        if not candidates:
            return None
        return max(candidates, key=lambda row: row.attempt)



class FakeRpaRepository(RpaRepository):
    """In-memory `rpa_logs` with the same guard and claim semantics as Mongo."""

    def __init__(self) -> None:
        self.rows: list[RpaLogRow] = []
        self._raw: dict[str, dict[str, Any]] = {}

    def _visible(self, viewer: UserPublic) -> list[dict[str, Any]]:
        rows = [self._raw[row.id] for row in self.rows]
        if viewer.is_admin:
            return rows
        return [row for row in rows if row.get("owner_id") == viewer.id]

    async def list_logs(
        self,
        viewer: UserPublic,
        *,
        status: RpaStatus | None = None,
        customer_id: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[RpaLogRow], int]:
        rows = self._visible(viewer)
        if status is not None:
            rows = [row for row in rows if row["status"] == status.value]
        if customer_id:
            rows = [row for row in rows if row["customer_id"] == customer_id]
        rows.sort(key=lambda row: row["created_at"], reverse=True)
        window = rows[(page - 1) * limit : page * limit]
        return [self._project(row) for row in window], len(rows)

    @staticmethod
    def _project(row: dict[str, Any]) -> RpaLogRow:
        return RpaLogRow(
            id=row["id"],
            customer_id=row["customer_id"],
            form_id=row["form_id"],
            owner_id=row.get("owner_id"),
            status=RpaStatus(row["status"]),
            attempt=int(row.get("attempt", 1)),
            message=row.get("message"),
            started_at=row.get("started_at"),
            finished_at=row.get("finished_at"),
            created_at=row["created_at"],
        )

    async def counts(self, viewer: UserPublic) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self._visible(viewer):
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return counts

    async def latest_for_customer(self, customer_id: str) -> RpaLogRow | None:
        rows = [
            row
            for row in self.rows
            if row.customer_id == customer_id
        ]
        return max(rows, key=lambda row: row.attempt) if rows else None

    async def latest_for_customers(
        self, customer_ids: list[str]
    ) -> dict[str, RpaLogRow]:
        wanted = set(customer_ids)
        latest: dict[str, RpaLogRow] = {}
        for row in self.rows:
            if row.customer_id not in wanted:
                continue
            current = latest.get(row.customer_id)
            if current is None or row.attempt > current.attempt:
                latest[row.customer_id] = row
        return latest

    async def enqueue(
        self,
        *,
        customer_id: str,
        form_id: str,
        owner_id: str | None,
        attempt: int = 1,
    ) -> RpaLogRow | None:
        if any(
            row.customer_id == customer_id and row.attempt == attempt
            for row in self.rows
        ):
            return None
        now = datetime.now(UTC)
        row_id = next_id()
        row = RpaLogRow(
            id=row_id,
            customer_id=customer_id,
            form_id=form_id,
            owner_id=owner_id,
            status=RpaStatus.QUEUED,
            attempt=attempt,
            created_at=now,
        )
        self.rows.append(row)
        self._raw[row_id] = {
            **row.model_dump(mode="json"),
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        return row

    async def claim_next(self) -> RpaLogRow | None:
        queued = [
            row
            for row in self.rows
            if row.status is RpaStatus.QUEUED
        ]
        if not queued:
            return None
        queued.sort(key=lambda row: (row.created_at, row.attempt))
        chosen = queued[0]
        now = datetime.now(UTC)
        updated = chosen.model_copy(
            update={"status": RpaStatus.RUNNING, "started_at": now, "message": None}
        )
        self._replace(updated, updated_at=now)
        return updated

    async def recover_stale_running(
        self, older_than: datetime, *, message: str = "Worker stopped before finishing"
    ) -> int:
        now = datetime.now(UTC)
        recovered = 0
        for row in list(self.rows):
            if (
                row.status is RpaStatus.RUNNING
                and row.started_at is not None
                and row.started_at < older_than
            ):
                updated = row.model_copy(
                    update={
                        "status": RpaStatus.FAILED,
                        "message": message,
                        "finished_at": now,
                    }
                )
                self._replace(updated, updated_at=now)
                recovered += 1
        return recovered

    async def finish(
        self, log_id: str, status: RpaStatus, message: str | None = None
    ) -> RpaLogRow | None:
        for row in self.rows:
            if row.id == log_id:
                now = datetime.now(UTC)
                updated = row.model_copy(
                    update={
                        "status": status,
                        "message": None if message is None else message[:1000],
                        "finished_at": now,
                    }
                )
                self._replace(updated, updated_at=now)
                return updated
        return None

    def _replace(self, updated: RpaLogRow, *, updated_at: datetime) -> None:
        for index, row in enumerate(self.rows):
            if row.id == updated.id:
                self.rows[index] = updated
                break
        self._raw[updated.id] = {
            **updated.model_dump(mode="json"),
            "created_at": updated.created_at,
            "started_at": updated.started_at,
            "finished_at": updated.finished_at,
            "updated_at": updated_at,
            "deleted_at": None,
        }


class FakeVerificationRepository:
    """Same surface as `app.services.verifications.VerificationRepository`."""

    def __init__(self) -> None:
        self.rows: list[VerificationRow] = []
        self.error: Exception | None = None

    async def record(
        self,
        *,
        form_id: str,
        customer_id: str | None,
        actor_id: str,
        action: str,
        changes: list[dict[str, Any]],
        note: str | None = None,
    ) -> VerificationRow:
        if self.error is not None:
            raise self.error
        row = VerificationRow(
            id=next_id(),
            form_id=form_id,
            customer_id=customer_id,
            actor_id=actor_id,
            action=action,
            changes=[FieldChangeRow(**change) for change in changes],
            note=note,
            created_at=datetime.now(UTC),
        )
        self.rows.append(row)
        return row

class FakeReportRepository:
    """In-memory PII-minimised projections for report tests."""

    def __init__(self) -> None:
        self.forms: list[dict[str, Any]] = []
        self.extractions: list[dict[str, Any]] = []
        self.customers: list[dict[str, Any]] = []
        self.verifications: list[dict[str, Any]] = []
        self.rpa_logs: list[dict[str, Any]] = []
        self.attempts: list[dict[str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.audit_rows: list[dict[str, Any]] = []
        self.labels: list[UserLabel] = []

    @staticmethod
    def _between(
        rows: list[dict[str, Any]], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        return [row for row in rows if start <= row["created_at"] < end]

    async def processing_data(self, start: datetime, end: datetime) -> ProcessingData:
        return ProcessingData(
            forms=self._between(self.forms, start, end),
            extractions=self._between(self.extractions, start, end),
            customers=self._between(self.customers, start, end),
            verifications=self._between(self.verifications, start, end),
            rpa_logs=self._between(self.rpa_logs, start, end),
        )

    async def extraction_data(self, start: datetime, end: datetime) -> ExtractionData:
        return ExtractionData(
            attempts=self._between(self.attempts, start, end),
            approvals=self._between(self.approvals, start, end),
        )

    async def audit_activity(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        grouped: dict[tuple[str | None, str], dict[str, Any]] = {}
        for row in self._between(self.audit_rows, start, end):
            key = (row.get("actor_id"), str(row.get("action")))
            bucket = grouped.setdefault(
                key,
                {
                    "actor_id": key[0],
                    "action": key[1],
                    "count": 0,
                    "last_at": row["created_at"],
                },
            )
            bucket["count"] += int(row.get("count", 1))
            bucket["last_at"] = max(bucket["last_at"], row["created_at"])
        return list(grouped.values())

    async def user_labels(self) -> list[UserLabel]:
        return list(self.labels)

    async def rpa_rows(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return self._between(self.rpa_logs, start, end)
