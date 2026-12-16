"""Audit trail, administrator only (§4.2, §8).

The trail is append-only, so this router has no write routes: entries are written by the
code that performs the action. It exists so the administrator can answer "who did what,
and when" without opening the database.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.api.deps import get_audit
from app.core.permissions import AdminUser
from app.models.enums import AuditAction
from app.services.audit import AuditEvent, AuditRepository

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuditEvent]
    total: int
    page: int
    limit: int
    pages: int


def _pages(total: int, limit: int) -> int:
    return 0 if total == 0 else (total + limit - 1) // limit


@router.get("", response_model=AuditPage)
async def list_audit_events(
    _: AdminUser,
    audit: Annotated[AuditRepository, Depends(get_audit)],
    action: AuditAction | None = None,
    actor_id: Annotated[str | None, Query(max_length=24)] = None,
    entity: Annotated[str | None, Query(max_length=40)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AuditPage:
    events, total = await audit.list_events(
        action=action, actor_id=actor_id, entity=entity, page=page, limit=limit
    )
    return AuditPage(
        items=events, total=total, page=page, limit=limit, pages=_pages(total, limit)
    )
