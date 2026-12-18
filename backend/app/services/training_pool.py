"""Consent-gated local training pool (D50).

Unlike the other collections, `training_samples` is an explicit hard-delete exception to
D31: expiry, owner consent withdrawal and administrator erasure delete rows. Labels and
crop bytes are encrypted with type/field-bound AAD (`FieldCipher.encrypt_bytes`); only
approved, non-expired samples are ever exported for local offline tooling. No sample,
label or crop is ever sent to an external service or written to the audit trail.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.core.config import settings
from app.core.crypto import get_cipher
from app.models.enums import TrainingSampleStatus
from app.models.fields import FIELD_KEYS, HANDWRITING_FIELDS

TRAINING_SAMPLES = "training_samples"
ALLOWED_KINDS = frozenset({"digit", "checkbox", "handwriting"})
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_LABEL_LENGTH = 300


class TrainingSampleError(Exception):
    """Base error for the training pool."""


class TrainingSampleValidationError(TrainingSampleError):
    """A candidate sample failed field/kind/label/crop validation."""


class TrainingSampleNotFoundError(TrainingSampleError):
    """The sample does not exist."""


class TrainingSampleConflictError(TrainingSampleError):
    """The sample was already reviewed."""


class TrainingSampleRow(BaseModel):
    """PII-free metadata returned by list/review/stats/API surfaces."""

    model_config = ConfigDict(extra="forbid")

    id: str
    sample_id: str
    form_id: str
    owner_id: str
    field: str
    kind: str
    status: TrainingSampleStatus
    expires_at: datetime
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime


@dataclass(frozen=True)
class ExportedSample:
    """Decrypted approved sample used only in-process by the admin ZIP export."""

    sample_id: str
    form_id: str
    field: str
    kind: str
    label: str
    crop_png: bytes


def new_sample_id() -> str:
    return "SMP-" + secrets.token_hex(8).upper()


def _label_context(field: str) -> str:
    return f"training.label.{field}"


def _crop_context(field: str) -> str:
    return f"training.crop.{field}"


def encrypt_label(field: str, label: str) -> str:
    return get_cipher().encrypt_bytes(_label_context(field), label.encode("utf-8"))


def decrypt_label(field: str, value: str) -> str:
    return get_cipher().decrypt_bytes(_label_context(field), value).decode("utf-8")


def encrypt_crop(field: str, crop_png: bytes) -> str:
    return get_cipher().encrypt_bytes(_crop_context(field), crop_png)


def decrypt_crop(field: str, value: str) -> bytes:
    return get_cipher().decrypt_bytes(_crop_context(field), value)


def validate_candidate(candidate: Any) -> dict[str, Any]:
    """Validate one engine capture candidate; raise on any malformed field."""
    if not isinstance(candidate, dict):
        raise TrainingSampleValidationError("training candidate must be an object")
    field = candidate.get("field")
    kind = candidate.get("kind")
    label = candidate.get("label")
    crop = candidate.get("crop_png")
    if not isinstance(field, str) or not field.strip() or len(field) > 80:
        raise TrainingSampleValidationError("training candidate field is invalid")
    if kind not in ALLOWED_KINDS:
        raise TrainingSampleValidationError("training candidate kind is invalid")
    if kind == "handwriting":
        if field not in HANDWRITING_FIELDS:
            raise TrainingSampleValidationError(
                "handwriting samples are only accepted for D51 text fields"
            )
    elif field not in FIELD_KEYS:
        raise TrainingSampleValidationError("training candidate field is unknown")
    if not isinstance(label, str) or not label.strip():
        raise TrainingSampleValidationError("training candidate label is empty")
    if len(label) > MAX_LABEL_LENGTH:
        raise TrainingSampleValidationError("training candidate label is too long")
    if kind == "digit" and not (len(label) == 1 and label.isdigit()):
        raise TrainingSampleValidationError("digit sample label must be one digit")
    if not isinstance(crop, (bytes, bytearray, memoryview)):
        raise TrainingSampleValidationError("training candidate crop must be PNG bytes")
    data = bytes(crop)
    if not data:
        raise TrainingSampleValidationError("training candidate crop is empty")
    if len(data) > settings.training_max_crop_bytes:
        raise TrainingSampleValidationError("training candidate crop exceeds the size cap")
    if not data.startswith(PNG_SIGNATURE):
        raise TrainingSampleValidationError("training candidate crop must be a PNG")
    return {"field": field, "kind": kind, "label": label, "crop_png": data}


class TrainingPoolRepository:
    """Mongo-backed local training pool with pure validation/encryption helpers."""

    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[TRAINING_SAMPLES]

    @staticmethod
    def _to_row(document: dict[str, Any]) -> TrainingSampleRow:
        return TrainingSampleRow(
            id=str(document["_id"]),
            sample_id=document["sample_id"],
            form_id=document["form_id"],
            owner_id=document["owner_id"],
            field=document["field"],
            kind=document["kind"],
            status=document["status"],
            expires_at=document["expires_at"],
            reviewer_id=document.get("reviewer_id"),
            reviewed_at=document.get("reviewed_at"),
            created_at=document["created_at"],
        )

    async def add_candidates(
        self,
        *,
        owner_id: str,
        form_id: str,
        candidates: list[dict[str, Any]],
        now: datetime | None = None,
    ) -> list[TrainingSampleRow]:
        """Validate and store pending encrypted samples, skipping duplicate cells."""
        checked = [validate_candidate(candidate) for candidate in candidates]
        if not checked:
            return []
        limit = max(1, settings.training_max_samples_per_form)
        moment = now or datetime.now(UTC)
        expires_at = moment + timedelta(days=max(1, settings.training_retention_days))
        existing = await self._collection.find(
            {"form_id": form_id}, {"field": True, "kind": True}
        ).to_list(length=None)
        seen = {(str(row.get("field")), str(row.get("kind"))) for row in existing}
        stored: list[TrainingSampleRow] = []
        for item in checked:
            if len(stored) >= limit:
                break
            key = (item["field"], item["kind"])
            if key in seen:
                continue
            seen.add(key)
            document: dict[str, Any] = {
                "sample_id": new_sample_id(),
                "form_id": form_id,
                "owner_id": owner_id,
                "field": item["field"],
                "kind": item["kind"],
                "label_encrypted": encrypt_label(item["field"], item["label"]),
                "crop_encrypted": encrypt_crop(item["field"], item["crop_png"]),
                "crop_size_bytes": len(item["crop_png"]),
                "status": TrainingSampleStatus.PENDING.value,
                "reviewer_id": None,
                "reviewed_at": None,
                "expires_at": expires_at,
                "created_at": moment,
                "updated_at": moment,
                "deleted_at": None,
            }
            try:
                result = await self._collection.insert_one(document)
            except DuplicateKeyError:
                continue
            stored.append(self._to_row({**document, "_id": result.inserted_id}))
        return stored

    async def withdraw_for_form(self, owner_id: str, form_id: str) -> int:
        """Owner consent withdrawal: hard-delete every sample for that owned form."""
        result = await self._collection.delete_many(
            {"owner_id": owner_id, "form_id": form_id}
        )
        return int(result.deleted_count)

    async def erase_form(self, form_id: str) -> int:
        """Administrator erasure: hard-delete every sample for a form."""
        result = await self._collection.delete_many({"form_id": form_id})
        return int(result.deleted_count)

    async def purge_expired(self, now: datetime | None = None) -> int:
        moment = now or datetime.now(UTC)
        result = await self._collection.delete_many({"expires_at": {"$lte": moment}})
        return int(result.deleted_count)

    async def list_samples(
        self,
        *,
        status: TrainingSampleStatus | None = None,
        page: int = 1,
        limit: int = 20,
        now: datetime | None = None,
    ) -> tuple[list[TrainingSampleRow], int]:
        moment = now or datetime.now(UTC)
        await self.purge_expired(moment)
        query: dict[str, Any] = {"expires_at": {"$gt": moment}}
        if status is not None:
            query["status"] = status.value
        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_row(document) for document in documents], total

    async def stats(self, now: datetime | None = None) -> dict[str, Any]:
        moment = now or datetime.now(UTC)
        documents = await self._collection.find({}).to_list(length=None)
        counts = {status.value: 0 for status in TrainingSampleStatus}
        by_kind: dict[str, int] = {kind: 0 for kind in sorted(ALLOWED_KINDS)}
        expired = 0
        total_bytes = 0
        for document in documents:
            if document["expires_at"] <= moment:
                expired += 1
                continue
            counts[str(document["status"])] = counts.get(str(document["status"]), 0) + 1
            kind = str(document["kind"])
            by_kind[kind] = by_kind.get(kind, 0) + 1
            total_bytes += int(document.get("crop_size_bytes", 0))
        return {
            "total": sum(counts.values()),
            "pending": counts[TrainingSampleStatus.PENDING.value],
            "approved": counts[TrainingSampleStatus.APPROVED.value],
            "rejected": counts[TrainingSampleStatus.REJECTED.value],
            "expired": expired,
            "by_kind": by_kind,
            "crop_bytes": total_bytes,
            "retention_days": settings.training_retention_days,
            "capture_enabled": settings.training_capture_enabled,
        }

    async def review(
        self,
        sample_id: str,
        *,
        reviewer_id: str,
        decision: TrainingSampleStatus,
        now: datetime | None = None,
    ) -> TrainingSampleRow:
        if decision not in {
            TrainingSampleStatus.APPROVED,
            TrainingSampleStatus.REJECTED,
        }:
            raise TrainingSampleValidationError("review decision must approve or reject")
        document = await self._collection.find_one({"sample_id": sample_id})
        if document is None:
            raise TrainingSampleNotFoundError(sample_id)
        if document["status"] != TrainingSampleStatus.PENDING.value:
            raise TrainingSampleConflictError("training sample was already reviewed")
        moment = now or datetime.now(UTC)
        await self._collection.update_one(
            {"sample_id": sample_id, "status": TrainingSampleStatus.PENDING.value},
            {
                "$set": {
                    "status": decision.value,
                    "reviewer_id": reviewer_id,
                    "reviewed_at": moment,
                    "updated_at": moment,
                }
            },
        )
        updated = await self._collection.find_one({"sample_id": sample_id})
        if updated is None:  # pragma: no cover - concurrent hard delete
            raise TrainingSampleNotFoundError(sample_id)
        return self._to_row(updated)

    async def export_approved(self, now: datetime | None = None) -> list[ExportedSample]:
        """Decrypt only approved, non-expired samples for local offline tooling."""
        moment = now or datetime.now(UTC)
        await self.purge_expired(moment)
        documents = (
            await self._collection.find(
                {
                    "status": TrainingSampleStatus.APPROVED.value,
                    "expires_at": {"$gt": moment},
                }
            )
            .sort("created_at", 1)
            .to_list(length=None)
        )
        exported: list[ExportedSample] = []
        for document in documents:
            field = str(document["field"])
            exported.append(
                ExportedSample(
                    sample_id=str(document["sample_id"]),
                    form_id=str(document["form_id"]),
                    field=field,
                    kind=str(document["kind"]),
                    label=decrypt_label(field, str(document["label_encrypted"])),
                    crop_png=decrypt_crop(field, str(document["crop_encrypted"])),
                )
            )
        return exported


__all__ = [
    "ALLOWED_KINDS",
    "TRAINING_SAMPLES",
    "ExportedSample",
    "TrainingPoolRepository",
    "TrainingSampleConflictError",
    "TrainingSampleError",
    "TrainingSampleNotFoundError",
    "TrainingSampleRow",
    "TrainingSampleValidationError",
    "decrypt_crop",
    "decrypt_label",
    "encrypt_crop",
    "encrypt_label",
    "new_sample_id",
    "validate_candidate",
]
