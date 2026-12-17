"""Stored extraction attempts (§6 `extracted_data`, Phase 7).

Each run appends one document keyed by `(form_id, attempt)` so re-runs are history, not
overwrites (D31). Sensitive fields (`full_name`, `nrc_number`, `date_of_birth`,
`phone_number`, `address`) and the NRC digit groups are encrypted with the Phase 3 cipher
before insert and decrypted on read (D32, D34, D45).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.core.crypto import get_cipher, is_encrypted
from app.models.customer import ExtractedFields, FieldConfidence
from app.models.extraction import NrcDigits, ValidationReport
from app.services.engine import EngineContractError

EXTRACTED_DATA = "extracted_data"
SENSITIVE_FIELDS = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
)
SENSITIVE_NRC_DIGIT_KEYS = ("township", "serial")


class ExtractionRow(BaseModel):
    """One extraction attempt as returned to the API."""

    model_config = ConfigDict(extra="forbid")

    id: str
    form_id: str
    fields: ExtractedFields
    confidence: FieldConfidence
    nrc_digits: NrcDigits
    warnings: list[str]
    validation: ValidationReport
    template_version: str
    engine_version: str
    attempt: int
    image: dict[str, Any]
    field_boxes: dict[str, Any]
    timings_ms: dict[str, float]
    created_at: datetime


def encrypt_extraction(
    fields: dict[str, Any], nrc_digits: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Encrypt the sensitive stored values; field names are bound as AAD."""
    cipher = get_cipher()
    encrypted_fields = dict(fields)
    for field in SENSITIVE_FIELDS:
        if field not in fields:
            continue  # keep partial helper inputs partial
        value = fields.get(field)
        encrypted_fields[field] = (
            cipher.encrypt_or_none(field, value) if isinstance(value, str) else None
        )
    encrypted_nrc = dict(nrc_digits)
    for key in SENSITIVE_NRC_DIGIT_KEYS:
        value = nrc_digits.get(key)
        encrypted_nrc[key] = (
            cipher.encrypt_or_none(f"nrc_digits.{key}", value)
            if isinstance(value, str)
            else None
        )
    return encrypted_fields, encrypted_nrc


def decrypt_extraction(
    fields: dict[str, Any], nrc_digits: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reverse `encrypt_extraction`; plaintext legacy values pass through unchanged."""
    cipher = get_cipher()
    decrypted_fields = dict(fields)
    for field in SENSITIVE_FIELDS:
        value = decrypted_fields.get(field)
        if is_encrypted(value):
            decrypted_fields[field] = cipher.decrypt(field, value)
    decrypted_nrc = dict(nrc_digits)
    for key in SENSITIVE_NRC_DIGIT_KEYS:
        value = decrypted_nrc.get(key)
        if is_encrypted(value):
            decrypted_nrc[key] = cipher.decrypt(f"nrc_digits.{key}", value)
    return decrypted_fields, decrypted_nrc


class ExtractionRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[EXTRACTED_DATA]

    @staticmethod
    def _to_row(document: dict) -> ExtractionRow:
        encrypted_fields = document.get("fields") or {}
        encrypted_nrc = document.get("nrc_digits") or {}
        fields_payload, nrc_payload = decrypt_extraction(encrypted_fields, encrypted_nrc)
        try:
            fields = ExtractedFields.model_validate(fields_payload)
            confidence = FieldConfidence.model_validate(document.get("confidence") or {})
            nrc_digits = NrcDigits.model_validate(nrc_payload)
            validation = ValidationReport.model_validate(document.get("validation") or {})
        except ValidationError as exc:
            raise EngineContractError("stored extraction document is invalid") from exc
        return ExtractionRow(
            id=str(document["_id"]),
            form_id=document["form_id"],
            fields=fields,
            confidence=confidence,
            nrc_digits=nrc_digits,
            warnings=[str(item) for item in document.get("warnings") or []],
            validation=validation,
            template_version=document["template_version"],
            engine_version=document["engine_version"],
            attempt=int(document["attempt"]),
            image=dict(document.get("image") or {}),
            field_boxes=dict(document.get("field_boxes") or {}),
            timings_ms={
                str(key): float(value)
                for key, value in (document.get("timings_ms") or {}).items()
            },
            created_at=document["created_at"],
        )

    async def _next_attempt(self, form_id: str) -> int:
        latest = await self._collection.find_one(
            {"form_id": form_id},
            projection={"attempt": True},
            sort=[("attempt", -1)],
        )
        return 1 if latest is None else int(latest.get("attempt", 0)) + 1

    async def save(
        self,
        *,
        form_id: str,
        fields: ExtractedFields,
        confidence: FieldConfidence,
        nrc_digits: NrcDigits,
        warnings: list[str],
        validation: ValidationReport,
        template_version: str,
        engine_version: str,
        image: dict[str, Any],
        field_boxes: dict[str, Any],
        timings_ms: dict[str, float],
    ) -> ExtractionRow:
        now = datetime.now(UTC)
        fields_payload = fields.model_dump(mode="json")
        encrypted_fields, encrypted_nrc = encrypt_extraction(
            fields_payload, nrc_digits.model_dump(mode="json")
        )
        base = {
            "form_id": form_id,
            "fields": encrypted_fields,
            "confidence": confidence.model_dump(mode="json"),
            "nrc_digits": encrypted_nrc,
            "warnings": list(warnings),
            "validation": validation.model_dump(mode="json"),
            "template_version": template_version,
            "engine_version": engine_version,
            "image": image,
            "field_boxes": field_boxes,
            "timings_ms": timings_ms,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        attempt = await self._next_attempt(form_id)
        # A parallel run may take the next attempt first; `uq_form_attempt` then fires.
        for _ in range(5):
            document = {**base, "attempt": attempt}
            try:
                result = await self._collection.insert_one(document)
            except DuplicateKeyError:
                attempt = await self._next_attempt(form_id)
                continue
            return self._to_row({**document, "_id": result.inserted_id})
        raise RuntimeError("could not allocate an extraction attempt")

    async def latest(self, form_id: str) -> ExtractionRow | None:
        document = await self._collection.find_one(
            {"form_id": form_id, "deleted_at": None},
            sort=[("attempt", -1)],
        )
        return None if document is None else self._to_row(document)


__all__ = [
    "EXTRACTED_DATA",
    "ExtractionRepository",
    "ExtractionRow",
    "decrypt_extraction",
    "encrypt_extraction",
]
