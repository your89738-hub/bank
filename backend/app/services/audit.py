"""Audit trail (§4.3, §8). Append-only: entries are created, never edited.

A failed write here is not swallowed — §8 makes the record mandatory, and every caller
already depends on the same database, so there is no availability gain in ignoring it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase

from app.models.enums import AuditAction, UserRole

AUDIT_LOGS = "audit_logs"


class AuditEvent(BaseModel):
    """One recorded action, as shown on the admin audit page (§4.2, §8)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    actor_id: str | None
    actor_role: UserRole | None
    action: AuditAction
    entity: str
    entity_id: str | None
    detail: dict[str, Any]
    ip_address: str | None
    user_agent: str | None
    created_at: datetime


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

    # --- reading (Phase 4, admin only) ---------------------------------------------

    async def list_events(
        self,
        *,
        action: AuditAction | None = None,
        actor_id: str | None = None,
        entity: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[AuditEvent], int]:
        query: dict = self._live()
        if action is not None:
            query["action"] = action.value
        if actor_id is not None:
            query["actor_id"] = actor_id
        if entity is not None:
            query["entity"] = entity

        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_event(document) for document in documents], total

    @staticmethod
    def _to_event(document: dict) -> AuditEvent:
        return AuditEvent(
            id=str(document["_id"]),
            actor_id=document.get("actor_id"),
            actor_role=document.get("actor_role"),
            action=document["action"],
            entity=document["entity"],
            entity_id=document.get("entity_id"),
            detail=document.get("detail") or {},
            ip_address=document.get("ip_address"),
            user_agent=document.get("user_agent"),
            created_at=document["created_at"],
        )

    def _live(self) -> dict:
        return {"deleted_at": None}
