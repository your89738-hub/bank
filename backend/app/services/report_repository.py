"""Read-only, PII-minimised projections for A3 reports (Phase 10, D43).

Reports never load customer PII: projections contain only timestamps, branch/status
enums, confidence numbers, validation booleans and verification *field names*. Account
labels (name/email) are loaded only for the administrator-only User Activity Report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import settings

BANK_FORMS = "bank_forms"
EXTRACTED_DATA = "extracted_data"
CUSTOMERS = "customers"
VERIFICATION_LOGS = "verification_logs"
RPA_LOGS = "rpa_logs"
AUDIT_LOGS = "audit_logs"
USERS = "users"


@dataclass(frozen=True)
class UserLabel:
    id: str
    email: str
    full_name: str
    role: str
    branch: str | None
    is_active: bool
    deleted: bool = False


@dataclass
class ProcessingData:
    forms: list[dict[str, Any]] = field(default_factory=list)
    extractions: list[dict[str, Any]] = field(default_factory=list)
    customers: list[dict[str, Any]] = field(default_factory=list)
    verifications: list[dict[str, Any]] = field(default_factory=list)
    rpa_logs: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ExtractionData:
    # Each attempt carries `created_at`, `passed` and `confidence` (numbers only).
    attempts: list[dict[str, Any]] = field(default_factory=list)
    # Each approval carries `created_at` and the changed `fields` names only.
    approvals: list[dict[str, Any]] = field(default_factory=list)


class ReportRowLimitError(Exception):
    """A report query matched more rows than the configured bound (D45)."""


class ReportRepository:
    def __init__(
        self, database: AsyncDatabase, *, max_rows: int | None = None
    ) -> None:
        self._forms = database[BANK_FORMS]
        self._extractions = database[EXTRACTED_DATA]
        self._customers = database[CUSTOMERS]
        self._verifications = database[VERIFICATION_LOGS]
        self._rpa = database[RPA_LOGS]
        self._audit = database[AUDIT_LOGS]
        self._users = database[USERS]
        limit = settings.report_max_rows if max_rows is None else max_rows
        self._max_rows = max(1, limit)

    async def _between(
        self,
        collection: Any,
        start: datetime,
        end: datetime,
        projection: dict[str, Any],
        extra: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {
            "deleted_at": None,
            "created_at": {"$gte": start, "$lt": end},
        }
        if extra:
            query.update(extra)
        cursor = collection.find(query, projection=projection)
        rows = await cursor.to_list(length=self._max_rows + 1)
        if len(rows) > self._max_rows:
            raise ReportRowLimitError("report query exceeded the configured row limit")
        return rows

    async def processing_data(self, start: datetime, end: datetime) -> ProcessingData:
        forms = await self._between(
            self._forms,
            start,
            end,
            {"_id": 0, "created_at": 1, "branch": 1},
        )
        extractions = await self._between(
            self._extractions,
            start,
            end,
            {"_id": 0, "created_at": 1},
        )
        customers = await self._between(
            self._customers,
            start,
            end,
            {"_id": 0, "created_at": 1, "branch": 1},
        )
        verifications = await self._between(
            self._verifications,
            start,
            end,
            {"_id": 0, "created_at": 1, "action": 1},
        )
        rpa_logs = await self._between(
            self._rpa,
            start,
            end,
            {"_id": 0, "created_at": 1, "status": 1},
        )
        return ProcessingData(
            forms=forms,
            extractions=extractions,
            customers=customers,
            verifications=verifications,
            rpa_logs=rpa_logs,
        )

    async def extraction_data(self, start: datetime, end: datetime) -> ExtractionData:
        attempts_raw = await self._between(
            self._extractions,
            start,
            end,
            {
                "_id": 0,
                "created_at": 1,
                "validation.passed": 1,
                "confidence": 1,
            },
        )
        attempts = [
            {
                "created_at": document["created_at"],
                "passed": bool(
                    (document.get("validation") or {}).get("passed", False)
                ),
                "confidence": dict(document.get("confidence") or {}),
            }
            for document in attempts_raw
        ]
        # Only the field names of verification changes are projected: previous/corrected
        # values are never read by reporting code.
        approval_docs = await self._between(
            self._verifications,
            start,
            end,
            {"_id": 0, "created_at": 1, "action": 1, "changes.field": 1},
            extra={"action": "approve"},
        )
        approvals = [
            {
                "created_at": document["created_at"],
                "fields": [
                    str(change["field"])
                    for change in (document.get("changes") or [])
                    if isinstance(change, dict) and "field" in change
                ],
            }
            for document in approval_docs
        ]
        return ExtractionData(attempts=attempts, approvals=approvals)

    async def audit_activity(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        pipeline: list[dict[str, Any]] = [
            {
                "$match": {
                    "deleted_at": None,
                    "created_at": {"$gte": start, "$lt": end},
                }
            },
            {
                "$group": {
                    "_id": {"actor_id": "$actor_id", "action": "$action"},
                    "count": {"$sum": 1},
                    "last_at": {"$max": "$created_at"},
                }
            },
            {"$limit": self._max_rows + 1},
        ]
        cursor = await self._audit.aggregate(pipeline)
        rows: list[dict[str, Any]] = []
        async for result in cursor:
            key = result.get("_id") or {}
            rows.append(
                {
                    "actor_id": key.get("actor_id"),
                    "action": key.get("action"),
                    "count": int(result.get("count", 0)),
                    "last_at": result.get("last_at"),
                }
            )
        if len(rows) > self._max_rows:
            raise ReportRowLimitError("report query exceeded the configured row limit")
        return rows

    async def user_labels(self) -> list[UserLabel]:
        cursor = self._users.find(
            {},
            projection={
                "_id": 1,
                "email": 1,
                "full_name": 1,
                "role": 1,
                "branch": 1,
                "is_active": 1,
                "deleted_at": 1,
            },
        ).limit(self._max_rows + 1)
        labels: list[UserLabel] = []
        async for document in cursor:
            labels.append(
                UserLabel(
                    id=str(document["_id"]),
                    email=str(document.get("email", "")),
                    full_name=str(document.get("full_name", "")),
                    role=str(document.get("role", "user")),
                    branch=document.get("branch"),
                    is_active=bool(document.get("is_active", True)),
                    deleted=document.get("deleted_at") is not None,
                )
            )
        if len(labels) > self._max_rows:
            raise ReportRowLimitError("report query exceeded the configured row limit")
        return labels

    async def rpa_rows(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return await self._between(
            self._rpa,
            start,
            end,
            {
                "_id": 0,
                "customer_id": 1,
                "form_id": 1,
                "status": 1,
                "attempt": 1,
                "message": 1,
                "created_at": 1,
                "started_at": 1,
                "finished_at": 1,
            },
        )


__all__ = [
    "ExtractionData",
    "ProcessingData",
    "ReportRepository",
    "ReportRowLimitError",
    "UserLabel",
]
