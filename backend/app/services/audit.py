"""Audit trail (§4.3, §8). Append-only: entries are created, never edited.

A failed write here is not swallowed — §8 makes the record mandatory, and every caller
already depends on the same database, so there is no availability gain in ignoring it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.models.enums import AuditAction, UserRole

AUDIT_LOGS = "audit_logs"


class AuditRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[AUDIT_LOGS]

    async def record(
        self,
        *,
        action: AuditAction,
        entity: str,
        actor_id: str | None = None,
        actor_role: UserRole | None = None,
        entity_id: str | None = None,
        detail: dict[str, Any] | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        await self._collection.insert_one(
            {
                "actor_id": actor_id,
                "actor_role": None if actor_role is None else actor_role.value,
                "action": action.value,
                "entity": entity,
                "entity_id": entity_id,
                "detail": detail or {},
                "ip_address": ip_address,
                "user_agent": None if user_agent is None else user_agent[:250],
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
        )
