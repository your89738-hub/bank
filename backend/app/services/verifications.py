"""Human verification events (A§5 step 8, A§6 `verification_logs`).

Each decision appends one document with the corrected fields. Change values for the
sensitive fields (`full_name`, `nrc_number`, `date_of_birth`, `phone_number`, `address`)
and the free-text note are encrypted with the Phase 3 cipher before insert, with the
field and direction bound as AAD, so the log never stores new PII in plaintext either
(D32, D34, D45).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase

from app.core.crypto import get_cipher, is_encrypted

VERIFICATION_LOGS = "verification_logs"
SENSITIVE_CHANGE_FIELDS = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
)
NOTE_AAD = "verification.note"


class FieldChangeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    previous: Any = None
    corrected: Any = None


class VerificationRow(BaseModel):
    """One human decision as returned to the API."""

    model_config = ConfigDict(extra="forbid")

    id: str
    form_id: str
    customer_id: str | None
    actor_id: str
    action: str
    changes: list[FieldChangeRow]
    note: str | None
    created_at: datetime


def _change_aad(field: str, direction: str) -> str:
    return f"verification.{field}.{direction}"


def encrypt_note(note: str | None) -> str | None:
    """Encrypt a verifier's free-text note; `None` stays `None`."""
    if note is None:
        return None
    return get_cipher().encrypt(NOTE_AAD, note)


def decrypt_note(note: str | None) -> str | None:
    """Decrypt a note; legacy plaintext notes pass through unchanged."""
    if not is_encrypted(note):
        return note
    return get_cipher().decrypt(NOTE_AAD, note)


def encrypt_changes(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Encrypt sensitive change values; field names stay readable for queries/audit."""
    cipher = get_cipher()
    encrypted: list[dict[str, Any]] = []
    for change in changes:
        field = str(change["field"])
        item: dict[str, Any] = {
            "field": field,
            "previous": change.get("previous"),
            "corrected": change.get("corrected"),
        }
        if field in SENSITIVE_CHANGE_FIELDS:
            for direction in ("previous", "corrected"):
                value = item[direction]
                if isinstance(value, str):
                    item[direction] = cipher.encrypt(
                        _change_aad(field, direction), value
                    )
        encrypted.append(item)
    return encrypted


def decrypt_changes(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reverse `encrypt_changes`; plaintext legacy values pass through."""
    cipher = get_cipher()
    decrypted: list[dict[str, Any]] = []
    for change in changes:
        field = str(change["field"])
        item: dict[str, Any] = {
            "field": field,
            "previous": change.get("previous"),
            "corrected": change.get("corrected"),
        }
        if field in SENSITIVE_CHANGE_FIELDS:
            for direction in ("previous", "corrected"):
                value = item[direction]
                if is_encrypted(value):
                    item[direction] = cipher.decrypt(
                        _change_aad(field, direction), value
                    )
        decrypted.append(item)
    return decrypted


class VerificationRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[VERIFICATION_LOGS]

    @staticmethod
    def _to_row(document: dict) -> VerificationRow:
        changes = decrypt_changes(list(document.get("changes") or []))
        return VerificationRow(
            id=str(document["_id"]),
            form_id=document["form_id"],
            customer_id=document.get("customer_id"),
            actor_id=document["actor_id"],
            action=document["action"],
            changes=[FieldChangeRow(**change) for change in changes],
            note=decrypt_note(document.get("note")),
            created_at=document["created_at"],
        )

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
        now = datetime.now(UTC)
        document: dict[str, Any] = {
            "form_id": form_id,
            "customer_id": customer_id,
            "actor_id": actor_id,
            "action": action,
            "changes": encrypt_changes(changes),
            "note": encrypt_note(note),
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        result = await self._collection.insert_one(document)
        return self._to_row({**document, "_id": result.inserted_id})


__all__ = [
    "NOTE_AAD",
    "SENSITIVE_CHANGE_FIELDS",
    "VERIFICATION_LOGS",
    "FieldChangeRow",
    "VerificationRepository",
    "VerificationRow",
    "decrypt_changes",
    "decrypt_note",
    "encrypt_changes",
    "encrypt_note",
]
