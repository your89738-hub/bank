"""RPA log monitoring and approved-record queueing (Phase 9, D42).

Read routes are scoped like every other collection: an administrator sees all attempts,
a General User sees attempts for their own approved records (D11). Queue sync is
administrator-only and never contacts banking software; the separate Playwright worker
claims queued attempts. Queue sync is audited as an `rpa` action with non-PII detail.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict

from app.api.deps import get_audit, get_customers, get_rpa
from app.core.permissions import AdminUser, CurrentUser
from app.models.enums import AuditAction, RpaStatus
from app.services.audit import AuditRepository
from app.services.customers import CustomerRepository
from app.services.rpa import QueueSyncResult, RpaService, RpaSummary
from app.services.rpa_logs import RpaLogRow, RpaRepository

router = APIRouter(prefix="/rpa", tags=["rpa"])


class RpaLogPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RpaLogRow]
    total: int
    page: int
    limit: int
    pages: int


def _pages(total: int, limit: int) -> int:
    return 0 if total == 0 else (total + limit - 1) // limit


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


@router.get("/logs", response_model=RpaLogPage)
async def list_rpa_logs(
    user: CurrentUser,
    rpa: Annotated[RpaRepository, Depends(get_rpa)],
    log_status: Annotated[RpaStatus | None, Query(alias="status")] = None,
    customer_id: Annotated[str | None, Query(max_length=64)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> RpaLogPage:
    rows, total = await rpa.list_logs(
        user,
        status=log_status,
        customer_id=customer_id,
        page=page,
        limit=limit,
    )
    return RpaLogPage(
        items=rows,
        total=total,
        page=page,
        limit=limit,
        pages=_pages(total, limit),
    )


@router.get("/summary", response_model=RpaSummary)
async def read_rpa_summary(
    user: CurrentUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    rpa: Annotated[RpaRepository, Depends(get_rpa)],
) -> RpaSummary:
    return await RpaService(customers, rpa).summary(user)


@router.post("/sync", response_model=QueueSyncResult)
async def sync_rpa_queue(
    request: Request,
    admin: AdminUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    rpa: Annotated[RpaRepository, Depends(get_rpa)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> QueueSyncResult:
    """Queue approved records without a log and failed attempts whose retry is due."""
    service = RpaService(customers, rpa)
    try:
        result = await service.sync_approved()
    except Exception as error:  # audited then mapped to a stable 500
        await audit.record(
            action=AuditAction.RPA,
            entity="rpa_logs",
            actor_id=admin.id,
            actor_role=admin.role,
            detail={
                "operation": "queue_sync",
                "result": "failed",
                "error_type": type(error).__name__,
            },
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The RPA queue could not be synchronised",
        ) from error

    await audit.record(
        action=AuditAction.RPA,
        entity="rpa_logs",
        actor_id=admin.id,
        actor_role=admin.role,
        detail={
            "operation": "queue_sync",
            "result": "success",
            "scanned": result.scanned,
            "queued": result.queued,
            "retries": result.retries,
            "skipped": result.skipped,
        },
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return result
