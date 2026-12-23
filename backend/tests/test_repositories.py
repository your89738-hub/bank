"""Repository query contracts against recording collection fakes.

API tests use in-memory repositories; these tests exercise the real MongoDB-facing
repositories without touching a database, checking owner scoping, soft-delete filters,
encryption at rest, duplicate handling and atomic conditional updates (D11, D31, D45).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.crypto import is_encrypted
from app.models.customer import CustomerFields
from app.models.enums import (
    AccountType,
    Branch,
    PipelineStage,
    RecordStatus,
    RpaStatus,
    StageState,
    UserRole,
)
from app.services.customers import (
    CustomerExistsError,
    CustomerRepository,
    decrypt_customer_fields,
    encrypt_customer_fields,
)
from app.services.forms import FormRepository
from app.services.rpa_logs import MESSAGE_LIMIT, RpaRepository
from app.services.users import UserRepository
from tests.fakes import (
    OTHER_ID,
    OWNER_ID,
    make_admin,
    make_customer,
    make_form,
    make_user,
)


class FakeCursor:
    def __init__(
        self,
        docs: list[dict[str, Any]],
        calls: list[tuple[Any, ...]],
    ) -> None:
        self._docs = docs
        self._calls = calls
        self._iter: Any = None

    def sort(self, *args: Any, **kwargs: Any) -> FakeCursor:
        self._calls.append(("sort", args, kwargs))
        return self

    def skip(self, value: int) -> FakeCursor:
        self._calls.append(("skip", value))
        return self

    def limit(self, value: int) -> FakeCursor:
        self._calls.append(("limit", value))
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        self._calls.append(("to_list", length))
        return self._docs if length is None else self._docs[:length]

    def __aiter__(self) -> FakeCursor:
        self._iter = iter(self._docs)
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration from None


class FakeCollection:
    def __init__(
        self,
        *,
        docs: list[dict[str, Any]] | None = None,
        find_one_result: dict[str, Any] | None = None,
        find_one_and_update_result: dict[str, Any] | None = None,
        count: int = 0,
        insert_id: Any | None = None,
        insert_error: Exception | None = None,
        update_matched: int = 1,
        update_modified: int = 1,
        aggregate_rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.docs = docs or []
        self.find_one_result = find_one_result
        self.find_one_and_update_result = find_one_and_update_result
        self.count = count
        self.insert_id = insert_id or ObjectId()
        self.insert_error = insert_error
        self.update_matched = update_matched
        self.update_modified = update_modified
        self.aggregate_rows = aggregate_rows or []
        self.calls: list[tuple[Any, ...]] = []

    async def find_one(self, query: dict, *args: Any, **kwargs: Any) -> dict | None:
        self.calls.append(("find_one", query, kwargs))
        return self.find_one_result

    def find(self, query: dict, *args: Any, **kwargs: Any) -> FakeCursor:
        self.calls.append(("find", query, kwargs))
        return FakeCursor(self.docs, self.calls)

    async def insert_one(self, document: dict) -> Any:
        self.calls.append(("insert_one", dict(document)))
        if self.insert_error is not None:
            raise self.insert_error
        return SimpleNamespace(inserted_id=self.insert_id)

    async def update_one(
        self, query: dict, update: dict, *args: Any, **kwargs: Any
    ) -> Any:
        self.calls.append(("update_one", query, update, kwargs))
        return SimpleNamespace(
            matched_count=self.update_matched,
            modified_count=self.update_modified,
        )

    async def update_many(
        self, query: dict, update: dict, *args: Any, **kwargs: Any
    ) -> Any:
        self.calls.append(("update_many", query, update, kwargs))
        return SimpleNamespace(
            matched_count=self.update_matched,
            modified_count=self.update_modified,
        )

    async def find_one_and_update(
        self, query: dict, update: dict, *args: Any, **kwargs: Any
    ) -> dict | None:
        self.calls.append(("find_one_and_update", query, update, kwargs))
        return self.find_one_and_update_result

    async def count_documents(self, query: dict) -> int:
        self.calls.append(("count_documents", query))
        return self.count

    async def aggregate(self, pipeline: list[dict]) -> FakeCursor:
        self.calls.append(("aggregate", pipeline))
        return FakeCursor(self.aggregate_rows, self.calls)


class FakeDatabase:
    def __init__(self, **collections: FakeCollection) -> None:
        self._collections = collections

    def __getitem__(self, name: str) -> FakeCollection:
        return self._collections[name]


def calls(collection: FakeCollection, name: str) -> list[tuple[Any, ...]]:
    return [call for call in collection.calls if call[0] == name]


def user_doc(record: Any) -> dict[str, Any]:
    return {
        **record.model_dump(mode="json"),
        "_id": ObjectId(record.id),
        "role": record.role.value,
        "branch": None if record.branch is None else record.branch.value,
    }


def customer_fields() -> CustomerFields:
    return CustomerFields(
        full_name="Aung Aung",
        nrc_number="12/ABC(N)123456",
        date_of_birth=date(1990, 5, 4),
        phone_number="09771234567",
        address="No. 12, Meiktila",
        branch=Branch.MEIKTILA,
        account_type=AccountType.SAVINGS,
        initial_deposit=50_000,
    )


def test_customer_repository_enforces_scope_and_list_masking() -> None:
    owner = make_user()
    other = make_user(user_id=OTHER_ID, email="other@example.com")
    admin = make_admin()
    collection = FakeCollection(docs=[make_customer(created_by=owner.id)])
    repository = CustomerRepository(FakeDatabase(customers=collection))  # type: ignore[arg-type]

    rows, total = asyncio.run(
        repository.list_rows(owner, search="FRM*", page=2, limit=5)
    )
    query = calls(collection, "find")[-1][1]

    assert total == 0
    assert query["deleted_at"] is None
    assert query["created_by"] == owner.id
    assert query["$or"][1]["form_id"]["$regex"] == r"FRM\*"
    assert ("skip", 5) in collection.calls
    assert rows[0].masked is False
    assert rows[0].full_name == "Aung Aung"

    rows, _ = asyncio.run(repository.list_rows(other))
    assert rows[0].masked is True
    assert rows[0].full_name != "Aung Aung"
    assert rows[0].phone_number != "09771234567"
    assert calls(collection, "find")[-1][1]["created_by"] == other.id

    rows, _ = asyncio.run(repository.list_rows(admin))
    assert rows[0].masked is True
    assert rows[0].full_name != "Aung Aung"
    assert "created_by" not in calls(collection, "find")[-1][1]


def test_customer_repository_decrypts_owner_rows_but_not_plaintext_leaks() -> None:
    owner = make_user()
    encrypted = encrypt_customer_fields(
        {
            "full_name": "Aung Aung",
            "nrc_number": "12/ABC(N)123456",
            "phone_number": "09771234567",
            "address": "No. 12, Meiktila",
        }
    )
    document = {
        **make_customer(created_by=owner.id),
        **encrypted,
    }
    collection = FakeCollection(find_one_result=document)
    repository = CustomerRepository(FakeDatabase(customers=collection))  # type: ignore[arg-type]

    row = asyncio.run(repository.get_row(owner, document["_id"]))

    assert row is not None
    assert row.full_name == "Aung Aung"
    assert row.nrc_number == "12/ABC(N)123456"
    assert row.masked is False
    assert calls(collection, "find_one")[-1][1]["created_by"] == owner.id

    assert asyncio.run(repository.get_row(owner, "not-an-object-id")) is None


def test_customer_create_verified_encrypts_pii_and_maps_duplicate() -> None:
    owner = make_user()
    collection = FakeCollection()
    repository = CustomerRepository(FakeDatabase(customers=collection))  # type: ignore[arg-type]

    row = asyncio.run(
        repository.create_verified(
            viewer=owner, form_id="FRM-2026-ABC123", fields=customer_fields()
        )
    )
    stored = calls(collection, "insert_one")[0][1]

    assert row.full_name == "Aung Aung"
    assert row.nrc_number == "12/ABC(N)123456"
    assert row.masked is False
    for field in ("full_name", "nrc_number", "date_of_birth", "phone_number", "address"):
        assert is_encrypted(stored[field])
        assert "Aung Aung" not in str(stored[field])
    assert stored["deleted_at"] is None
    assert stored["status"] == RecordStatus.APPROVED.value

    duplicate_collection = FakeCollection(
        insert_error=DuplicateKeyError("duplicate form"),
        find_one_result=make_customer(form_id="FRM-2026-ABC123"),
    )
    duplicate_repo = CustomerRepository(
        FakeDatabase(customers=duplicate_collection)  # type: ignore[arg-type]
    )
    with pytest.raises(CustomerExistsError):
        asyncio.run(
            duplicate_repo.create_verified(
                viewer=owner, form_id="FRM-2026-ABC123", fields=customer_fields()
            )
        )
    assert calls(duplicate_collection, "find_one")[0][1] == {
        "form_id": "FRM-2026-ABC123",
        "deleted_at": None,
    }


def test_customer_rpa_queries_and_soft_delete_are_approved_and_scoped() -> None:
    owner = make_user()
    other = make_user(user_id=OTHER_ID, email="other@example.com")
    document = make_customer(created_by=owner.id)
    collection = FakeCollection(docs=[document], find_one_result=document)
    repository = CustomerRepository(FakeDatabase(customers=collection))  # type: ignore[arg-type]

    approved = asyncio.run(repository.list_approved_for_rpa(limit=3))
    find_query = calls(collection, "find")[-1][1]
    assert approved[0].customer_id == "CUS-000001"
    assert find_query == {
        "deleted_at": None,
        "status": RecordStatus.APPROVED.value,
    }
    assert ("sort", ("created_at", 1), {}) in collection.calls
    assert ("limit", 3) in collection.calls

    assert asyncio.run(repository.get_approved_for_rpa("CUS-000001")) is not None
    assert calls(collection, "find_one")[-1][1] == {
        "customer_id": "CUS-000001",
        "deleted_at": None,
        "status": RecordStatus.APPROVED.value,
    }

    assert asyncio.run(repository.soft_delete(owner, "not-an-object-id")) is False
    assert asyncio.run(repository.soft_delete(owner, document["_id"])) is True
    query, update = calls(collection, "update_one")[0][1:3]
    assert query["created_by"] == owner.id
    assert query["deleted_at"] is None
    assert update["$set"]["deleted_at"] is not None

    collection.update_matched = 0
    assert asyncio.run(repository.soft_delete(other, document["_id"])) is False


def test_customer_repository_counts_scope_and_aggregate() -> None:
    owner = make_user()
    collection = FakeCollection(count=4, aggregate_rows=[{"_id": "Meiktila", "n": 4}])
    repository = CustomerRepository(FakeDatabase(customers=collection))  # type: ignore[arg-type]

    assert asyncio.run(repository.count(owner)) == 4
    assert calls(collection, "count_documents")[-1][1] == {
        "deleted_at": None,
        "created_by": owner.id,
    }
    assert asyncio.run(repository.count(owner, status=RecordStatus.APPROVED)) == 4
    assert asyncio.run(
        repository.count_created_since(owner, datetime(2026, 12, 1, tzinfo=UTC))
    ) == 4
    assert asyncio.run(repository.count_by_branch(owner)) == [("Meiktila", 4)]
    pipeline = calls(collection, "aggregate")[0][1]
    assert pipeline[0]["$match"]["created_by"] == owner.id


def test_user_repository_normalises_lookup_and_create() -> None:
    record = make_user()
    collection = FakeCollection(find_one_result=user_doc(record))
    repository = UserRepository(FakeDatabase(users=collection))  # type: ignore[arg-type]

    found = asyncio.run(repository.find_by_email("  CLERK@Example.COM "))
    query = calls(collection, "find_one")[-1][1]

    assert found is not None
    assert found.email == "clerk@example.com"
    assert found.password_hash == record.password_hash
    assert query == {"deleted_at": None, "email": "clerk@example.com"}

    assert asyncio.run(repository.find_by_id("not-an-object-id")) is None
    assert asyncio.run(repository.find_by_id(owner_id := OWNER_ID)) is not None
    assert calls(collection, "find_one")[-1][1]["_id"] == ObjectId(owner_id)
    assert calls(collection, "find_one")[-1][1]["deleted_at"] is None

    created = asyncio.run(
        repository.create(
            email=" New.User@Example.com ",
            password_hash="hash-value",
            full_name="New User",
            role=UserRole.USER,
            branch=Branch.YANGON,
        )
    )
    stored = calls(collection, "insert_one")[0][1]
    assert stored["email"] == "new.user@example.com"
    assert stored["role"] == UserRole.USER.value
    assert stored["branch"] == Branch.YANGON.value
    assert stored["deleted_at"] is None
    assert created.email == "new.user@example.com"
    assert not hasattr(created, "password_hash")


def test_user_repository_mutations_bump_token_version_and_soft_delete() -> None:
    record = make_user(token_version=2)
    updated = {**user_doc(record), "full_name": "Updated Name", "token_version": 3}
    collection = FakeCollection(
        find_one_and_update_result=updated, update_matched=1, count=1
    )
    repository = UserRepository(FakeDatabase(users=collection))  # type: ignore[arg-type]

    assert asyncio.run(repository.update_account("not-an-object-id", {})) is None
    public = asyncio.run(
        repository.update_account(OWNER_ID, {"full_name": "Updated Name", "role": "user"})
    )
    query, update = calls(collection, "find_one_and_update")[-1][1:3]
    assert public is not None
    assert public.full_name == "Updated Name"
    assert query["deleted_at"] is None
    assert update["$inc"]["token_version"] == 1
    assert update["$set"]["full_name"] == "Updated Name"

    assert asyncio.run(repository.set_password("bad", "hash")) is False
    assert asyncio.run(repository.set_password(OWNER_ID, "new-hash")) is True
    assert calls(collection, "update_one")[-1][2]["$set"]["password_hash"] == "new-hash"

    assert asyncio.run(repository.soft_delete("bad")) is False
    assert asyncio.run(repository.soft_delete(OWNER_ID)) is True
    query, update = calls(collection, "update_one")[-1][1:3]
    assert query["deleted_at"] is None
    assert update["$set"]["is_active"] is False
    assert update["$set"]["deleted_at"] is not None
    assert update["$inc"]["token_version"] == 1

    collection.find_one_and_update_result = {"token_version": 9}
    assert asyncio.run(repository.bump_token_version("bad")) == 0
    assert asyncio.run(repository.bump_token_version(OWNER_ID)) == 9
    assert asyncio.run(repository.change_password(OWNER_ID, "hash-2")) == 9
    assert asyncio.run(repository.change_password("bad", "hash-2")) == 0


def test_user_repository_list_filters_and_aggregate_counts() -> None:
    record = make_user()
    collection = FakeCollection(
        docs=[user_doc(record)],
        count=1,
        aggregate_rows=[{"_id": "admin", "n": 2}, {"_id": "user", "n": 5}],
    )
    repository = UserRepository(FakeDatabase(users=collection))  # type: ignore[arg-type]

    rows, total = asyncio.run(
        repository.list_accounts(
            search="a.b*",
            role=UserRole.ADMIN,
            branch=Branch.YANGON,
            is_active=True,
            page=2,
            limit=10,
        )
    )
    query = calls(collection, "find")[-1][1]
    assert total == 1
    assert rows[0].email == "clerk@example.com"
    assert query["deleted_at"] is None
    assert query["role"] == UserRole.ADMIN.value
    assert query["branch"] == Branch.YANGON.value
    assert query["is_active"] is True
    assert query["$or"][0]["email"]["$regex"] == r"a\.b\*"
    assert ("skip", 10) in collection.calls

    assert asyncio.run(repository.count_by_role()) == {"admin": 2, "user": 5}
    assert asyncio.run(repository.count_accounts(role=UserRole.USER)) == 1

    assert asyncio.run(repository.names_for(["bad"])) == {}
    assert asyncio.run(repository.names_for([OWNER_ID])) == {OWNER_ID: "Daw Hla"}
    names_query = calls(collection, "find")[-1]
    assert names_query[1] == {"_id": {"$in": [ObjectId(OWNER_ID)]}}
    assert names_query[2]["projection"] == {"full_name": True}


def test_form_repository_scope_and_duplicate_race() -> None:
    owner = make_user()
    other = make_user(user_id=OTHER_ID, email="other@example.com")
    form_doc = make_form()
    collection = FakeCollection(docs=[form_doc], find_one_result=form_doc)
    status_collection = FakeCollection()
    repository = FormRepository(
        FakeDatabase(bank_forms=collection, processing_status=status_collection)  # type: ignore[arg-type]
    )

    rows, _ = asyncio.run(repository.list_rows(owner, search="scan.png"))
    assert rows[0].form_id == form_doc["form_id"]
    assert calls(collection, "find")[-1][1]["owner_id"] == owner.id
    assert calls(collection, "find")[-1][1]["$or"][0]["form_id"]["$regex"] == "scan\\.png"

    assert asyncio.run(repository.get_row(other, form_doc["form_id"])) is not None
    admin = make_admin()
    assert asyncio.run(repository.get_row(admin, form_doc["form_id"])) is not None
    assert "owner_id" not in calls(collection, "find_one")[-1][1]

    file_info = asyncio.run(repository.get_file(owner, form_doc["form_id"]))
    assert file_info is not None
    assert file_info.filename == "scan.png"
    assert file_info.key == form_doc["object_key"]

    assert asyncio.run(repository.soft_delete(other, form_doc["form_id"])) is True
    query, update = calls(collection, "update_one")[-1][1:3]
    assert query["owner_id"] == other.id
    assert update["$set"]["deleted_at"] is not None

    duplicate_collection = FakeCollection(
        insert_error=DuplicateKeyError("duplicate upload"), find_one_result=form_doc
    )
    duplicate_repo = FormRepository(
        FakeDatabase(
            bank_forms=duplicate_collection,
            processing_status=status_collection,
        )  # type: ignore[arg-type]
    )
    row, duplicate = asyncio.run(
        duplicate_repo.create(
            viewer=owner,
            branch=Branch.MEIKTILA,
            form_id="FRM-2026-NEW001",
            original_filename="scan.png",
            content_type="image/png",
            size_bytes=1024,
            sha256="a" * 64,
            bucket="bucket",
            object_key="key",
        )
    )
    assert duplicate is True
    assert row.form_id == form_doc["form_id"]
    assert row.duplicate is True
    assert calls(duplicate_collection, "find_one")[0][1] == {
        "owner_id": owner.id,
        "sha256": "a" * 64,
        "deleted_at": None,
    }


def test_form_repository_conditional_status_and_stage_updates() -> None:
    collection = FakeCollection()
    status_collection = FakeCollection()
    repository = FormRepository(
        FakeDatabase(bank_forms=collection, processing_status=status_collection)  # type: ignore[arg-type]
    )

    assert asyncio.run(
        repository.set_status(
            "FRM-1", RecordStatus.APPROVED, expected=RecordStatus.DRAFT
        )
    ) is True
    query, update = calls(collection, "update_one")[-1][1:3]
    assert query == {
        "form_id": "FRM-1",
        "deleted_at": None,
        "status": RecordStatus.DRAFT.value,
    }
    assert update["$set"]["status"] == RecordStatus.APPROVED.value

    collection.update_matched = 0
    assert asyncio.run(repository.set_status("FRM-1", RecordStatus.APPROVED)) is False

    asyncio.run(repository.mark_received("FRM-1", message="received"))
    asyncio.run(
        repository.start_stage("FRM-1", PipelineStage.EXTRACT, message="extracting")
    )
    asyncio.run(
        repository.finish_stage(
            "FRM-1",
            PipelineStage.EXTRACT,
            state=StageState.FAILED,
            message="failed",
        )
    )
    stage_calls = calls(status_collection, "update_one")
    assert len(stage_calls) == 3
    assert stage_calls[0][1] == {
        "form_id": "FRM-1",
        "stage": PipelineStage.UPLOAD.value,
    }
    assert stage_calls[0][3]["upsert"] is True
    assert stage_calls[2][2]["$set"]["state"] == StageState.FAILED.value


def test_rpa_log_repository_enqueue_claim_finish_and_scope() -> None:
    owner = make_user()
    log_doc = {
        "_id": ObjectId(),
        "customer_id": "CUS-1",
        "form_id": "FRM-1",
        "owner_id": owner.id,
        "status": RpaStatus.RUNNING.value,
        "attempt": 1,
        "message": None,
        "started_at": None,
        "finished_at": None,
        "created_at": datetime.now(UTC),
    }
    collection = FakeCollection(
        docs=[log_doc],
        find_one_result=log_doc,
        find_one_and_update_result=log_doc,
        update_modified=2,
        aggregate_rows=[{"_id": RpaStatus.SUCCEEDED.value, "n": 1}],
    )
    repository = RpaRepository(FakeDatabase(rpa_logs=collection))  # type: ignore[arg-type]

    queued = asyncio.run(
        repository.enqueue(
            customer_id="CUS-1", form_id="FRM-1", owner_id=owner.id, attempt=1
        )
    )
    assert queued is not None
    stored = calls(collection, "insert_one")[0][1]
    assert stored["status"] == RpaStatus.QUEUED.value
    assert stored["deleted_at"] is None

    collection.insert_error = DuplicateKeyError("duplicate attempt")
    assert (
        asyncio.run(
            repository.enqueue(
                customer_id="CUS-1", form_id="FRM-1", owner_id=owner.id, attempt=1
            )
        )
        is None
    )

    claimed = asyncio.run(repository.claim_next())
    query, update = calls(collection, "find_one_and_update")[0][1:3]
    assert claimed is not None
    assert query == {"status": RpaStatus.QUEUED.value, "deleted_at": None}
    assert update["$set"]["status"] == RpaStatus.RUNNING.value
    assert calls(collection, "find_one_and_update")[0][3]["sort"] == [
        ("created_at", 1),
        ("attempt", 1),
    ]

    assert asyncio.run(repository.finish("not-an-object-id", RpaStatus.FAILED)) is None
    finished = asyncio.run(
        repository.finish(str(log_doc["_id"]), RpaStatus.FAILED, "x" * (MESSAGE_LIMIT + 50))
    )
    assert finished is not None
    finish_query, finish_update = calls(collection, "find_one_and_update")[-1][1:3]
    assert finish_query["_id"] == log_doc["_id"]
    assert finish_query["deleted_at"] is None
    assert len(finish_update["$set"]["message"]) == MESSAGE_LIMIT

    assert asyncio.run(repository.recover_stale_running(datetime.now(UTC))) == 2
    recover_query, recover_update = calls(collection, "update_many")[0][1:3]
    assert recover_query["status"] == RpaStatus.RUNNING.value
    assert recover_query["deleted_at"] is None
    assert "started_at" in recover_query
    assert recover_update["$set"]["status"] == RpaStatus.FAILED.value

    rows, _ = asyncio.run(
        repository.list_logs(owner, status=RpaStatus.FAILED, customer_id="CUS-1")
    )
    list_query = calls(collection, "find")[-1][1]
    assert rows[0].customer_id == "CUS-1"
    assert list_query["owner_id"] == owner.id
    assert list_query["deleted_at"] is None
    assert list_query["status"] == RpaStatus.FAILED.value
    assert list_query["customer_id"] == "CUS-1"

    assert asyncio.run(repository.counts(owner)) == {RpaStatus.SUCCEEDED.value: 1}
    assert asyncio.run(repository.latest_for_customers([])) == {}
    collection.aggregate_rows = [{"_id": "CUS-1", "doc": log_doc}]
    latest = asyncio.run(repository.latest_for_customers(["CUS-1"]))
    assert latest["CUS-1"].attempt == 1


def test_rpa_log_repository_latest_for_customer_and_admin_scope() -> None:
    admin = make_admin()
    log_doc = {
        "_id": ObjectId(),
        "customer_id": "CUS-1",
        "form_id": "FRM-1",
        "owner_id": OWNER_ID,
        "status": RpaStatus.SUCCEEDED.value,
        "attempt": 2,
        "message": "done",
        "started_at": None,
        "finished_at": None,
        "created_at": datetime.now(UTC),
    }
    collection = FakeCollection(
        docs=[log_doc], find_one_result=log_doc, aggregate_rows=[{"_id": "CUS-1", "doc": log_doc}]
    )
    repository = RpaRepository(FakeDatabase(rpa_logs=collection))  # type: ignore[arg-type]

    latest = asyncio.run(repository.latest_for_customer("CUS-1"))
    assert latest is not None
    assert latest.attempt == 2
    assert calls(collection, "find_one")[-1][1] == {
        "customer_id": "CUS-1",
        "deleted_at": None,
    }

    asyncio.run(repository.list_logs(admin))
    assert "owner_id" not in calls(collection, "find")[-1][1]

    loaded = asyncio.run(repository.latest_for_customers(["CUS-1"]))
    assert loaded["CUS-1"].customer_id == "CUS-1"
    pipeline = calls(collection, "aggregate")[-1][1]
    assert pipeline[0]["$match"]["deleted_at"] is None
    assert pipeline[0]["$match"]["customer_id"] == {"$in": ["CUS-1"]}


def test_encryption_helpers_round_trip_and_leave_legacy_values() -> None:
    encrypted = encrypt_customer_fields(
        {
            "full_name": "Aung Aung",
            "nrc_number": "12/ABC(N)123456",
            "date_of_birth": "1990-05-04",
            "phone_number": "09771234567",
            "address": "No. 12, Meiktila",
            "branch": "Meiktila",
        }
    )

    assert is_encrypted(encrypted["full_name"])
    assert not is_encrypted(encrypted["branch"])
    plain = decrypt_customer_fields(encrypted)
    assert plain["full_name"] == "Aung Aung"
    assert plain["phone_number"] == "09771234567"
    assert decrypt_customer_fields({"full_name": "legacy"})["full_name"] == "legacy"


def test_form_repository_appends_reference_pages_atomically() -> None:
    owner = make_user()
    document = make_form(form_id="FRM-2026-AAAAAA")
    document["pages"] = [
        {
            "original_filename": "page-04.png",
            "content_type": "image/png",
            "size_bytes": 3,
            "sha256": "b" * 64,
            "object_key": "forms/owner/page-04.png",
            "created_at": datetime.now(UTC),
        }
    ]
    collection = FakeCollection(find_one_result=document, update_matched=1)
    repository = FormRepository(
        FakeDatabase(bank_forms=collection, processing_status=FakeCollection())
    )  # type: ignore[arg-type]

    row = asyncio.run(
        repository.append_page(
            viewer=owner,
            form_id="FRM-2026-AAAAAA",
            original_filename="page-05.png",
            content_type="image/png",
            size_bytes=4,
            sha256="c" * 64,
            object_key="forms/owner/page-05.png",
        )
    )

    assert row is not None
    assert row.page_count == 2
    query, update = calls(collection, "update_one")[0][1:3]
    assert query["form_id"] == "FRM-2026-AAAAAA"
    assert query["status"] == RecordStatus.DRAFT.value
    assert query["sha256"] == {"$ne": "c" * 64}
    assert query["pages.sha256"] == {"$ne": "c" * 64}
    assert query["$expr"]["$lt"][1] == 3
    pushed = update["$push"]["pages"]
    assert pushed["sha256"] == "c" * 64

    primary = asyncio.run(repository.get_page_file(owner, "FRM-2026-AAAAAA", 0))
    second = asyncio.run(repository.get_page_file(owner, "FRM-2026-AAAAAA", 1))
    assert primary is not None and primary.key == document["object_key"]
    assert second is not None and second.key == "forms/owner/page-04.png"
    assert asyncio.run(repository.get_page_file(owner, "FRM-2026-AAAAAA", 2)) is None
    assert asyncio.run(repository.get_page_file(owner, "FRM-2026-AAAAAA", -1)) is None

    assert asyncio.run(repository.page_has_sha("FRM-2026-AAAAAA", document["sha256"]))
    assert asyncio.run(repository.page_has_sha("FRM-2026-AAAAAA", "b" * 64))
    assert not asyncio.run(repository.page_has_sha("FRM-2026-AAAAAA", "c" * 64))

    collection.update_matched = 0
    assert (
        asyncio.run(
            repository.append_page(
                viewer=owner,
                form_id="FRM-2026-AAAAAA",
                original_filename="page-05.png",
                content_type="image/png",
                size_bytes=4,
                sha256="c" * 64,
                object_key="forms/owner/page-05.png",
            )
        )
        is None
    )
