"""RPA execution logs (A6 `rpa_logs`, Phase 9, D42).

Each attempt is one immutable-in-meaning document keyed by `(customer_id, attempt)`.
Queue transitions are conditional updates, so two workers cannot claim the same queued
row. Reads are owner-scoped: an administrator sees every attempt, a General User only
the attempts for records they created (D11).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pydantic import BaseModel, ConfigDict
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.models.enums import RpaStatus
from app.services.users import UserPublic

RPA_LOGS = "rpa_logs"
MESSAGE_LIMIT = 1000


class RpaLogRow(BaseModel):
    """One RPA attempt as returned by the API and the worker."""

    model_config = ConfigDict(extra="forbid")

    id: str
    customer_id: str
    form_id: str
    owner_id: str | None = None
    status: RpaStatus
    attempt: int
    message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class RpaRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[RPA_LOGS]

    def _scope(self, viewer: UserPublic) -> dict:
        query: dict = {"deleted_at": None}
        if not viewer.is_admin:
            query["owner_id"] = viewer.id
        return query

    @staticmethod
    def _to_row(document: dict) -> RpaLogRow:
        return RpaLogRow(
            id=str(document["_id"]),
            customer_id=document["customer_id"],
            form_id=document["form_id"],
            owner_id=document.get("owner_id"),
            status=document["status"],
            attempt=int(document.get("attempt", 1)),
            message=document.get("message"),
            started_at=document.get("started_at"),
            finished_at=document.get("finished_at"),
            created_at=document["created_at"],
        )

    async def list_logs(
        self,
        viewer: UserPublic,
        *,
        status: RpaStatus | None = None,
        customer_id: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[RpaLogRow], int]:
        query = self._scope(viewer)
        if status is not None:
            query["status"] = status.value
        if customer_id:
            query["customer_id"] = customer_id

        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_row(document) for document in documents], total

    async def counts(self, viewer: UserPublic) -> dict[str, int]:
        """Count attempts by status inside the viewer's scope."""
        pipeline: list[dict[str, Any]] = [
            {"$match": self._scope(viewer)},
            {"$group": {"_id": "$status", "n": {"$sum": 1}}},
        ]
        cursor = await self._collection.aggregate(pipeline)
        return {
            str(row["_id"]): int(row["n"])
            async for row in cursor
            if row.get("_id") is not None
        }

    async def latest_for_customer(self, customer_id: str) -> RpaLogRow | None:
        document = await self._collection.find_one(
            {"customer_id": customer_id, "deleted_at": None},
            sort=[("attempt", -1)],
        )
        return None if document is None else self._to_row(document)

    async def latest_for_customers(
        self, customer_ids: list[str]
    ) -> dict[str, RpaLogRow]:
        """Latest attempt per customer, one query for queue synchronisation."""
        if not customer_ids:
            return {}
        pipeline: list[dict[str, Any]] = [
            {
                "$match": {
                    "customer_id": {"$in": customer_ids},
                    "deleted_at": None,
                }
            },
            {"$sort": {"attempt": -1}},
            {"$group": {"_id": "$customer_id", "doc": {"$first": "$$ROOT"}}},
        ]
        cursor = await self._collection.aggregate(pipeline)
        latest: dict[str, RpaLogRow] = {}
        async for row in cursor:
            latest[str(row["_id"])] = self._to_row(row["doc"])
        return latest

    async def enqueue(
        self,
        *,
        customer_id: str,
        form_id: str,
        owner_id: str | None,
        attempt: int = 1,
    ) -> RpaLogRow | None:
        """Insert a queued attempt; a duplicate `(customer, attempt)` returns None."""
        now = datetime.now(UTC)
        document: dict[str, Any] = {
            "customer_id": customer_id,
            "form_id": form_id,
            "owner_id": owner_id,
            "status": RpaStatus.QUEUED.value,
            "attempt": attempt,
            "message": None,
            "started_at": None,
            "finished_at": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        try:
            result = await self._collection.insert_one(document)
        except DuplicateKeyError:
            return None
        return self._to_row({**document, "_id": result.inserted_id})

    async def claim_next(self) -> RpaLogRow | None:
        """Atomically move the oldest queued attempt to running."""
        now = datetime.now(UTC)
        document = await self._collection.find_one_and_update(
            {"status": RpaStatus.QUEUED.value, "deleted_at": None},
            {
                "$set": {
                    "status": RpaStatus.RUNNING.value,
                    "started_at": now,
                    "finished_at": None,
                    "updated_at": now,
                    "message": None,
                }
            },
            sort=[("created_at", 1), ("attempt", 1)],
            return_document=ReturnDocument.AFTER,
        )
        return None if document is None else self._to_row(document)

    async def recover_stale_running(
        self, older_than: datetime, *, message: str = "Worker stopped before finishing"
    ) -> int:
        """Fail attempts stuck in `running` past the lease, so they can be retried."""
        now = datetime.now(UTC)
        result = await self._collection.update_many(
            {
                "status": RpaStatus.RUNNING.value,
                "deleted_at": None,
                "started_at": {"$lt": older_than},
            },
            {
                "$set": {
                    "status": RpaStatus.FAILED.value,
                    "message": message[:MESSAGE_LIMIT],
                    "finished_at": now,
                    "updated_at": now,
                }
            },
        )
        return int(result.modified_count)

    async def finish(
        self, log_id: str, status: RpaStatus, message: str | None = None
    ) -> RpaLogRow | None:
        """Record the terminal outcome of a claimed attempt (succeeded or failed)."""
        try:
            object_id = ObjectId(log_id)
        except (InvalidId, TypeError):
            return None
        now = datetime.now(UTC)
        document = await self._collection.find_one_and_update(
            {"_id": object_id, "deleted_at": None},
            {
                "$set": {
                    "status": status.value,
                    "message": None if message is None else message[:MESSAGE_LIMIT],
                    "finished_at": now,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return None if document is None else self._to_row(document)


__all__ = ["MESSAGE_LIMIT", "RPA_LOGS", "RpaLogRow", "RpaRepository"]
