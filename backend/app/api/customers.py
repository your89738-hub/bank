"""Customer records: list, detail and soft delete (§6.1, D10, D11).

Listing is scoped in the repository, not filtered here: an administrator receives every
row, a General User only the rows they created. Lists mask the personal fields of records
the viewer did not create; opening a single record reveals it because only an owner or an
administrator can reach it at all (§4.3, D35).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict

from app.api.deps import get_audit, get_customers
from app.core.permissions import CurrentUser
from app.models.enums import AuditAction, Branch, RecordStatus
from app.services.audit import AuditRepository
from app.services.customers import CustomerRepository, CustomerRow

router = APIRouter(prefix="/customers", tags=["customers"])


class CustomerPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CustomerRow]
    total: int
    page: int
    limit: int
    pages: int


def _pages(total: int, limit: int) -> int:
    return 0 if total == 0 else (total + limit - 1) // limit


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


@router.get("", response_model=CustomerPage)
async def list_customers(
    user: CurrentUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    search: Annotated[str | None, Query(max_length=60)] = None,
    branch: Branch | None = None,
    record_status: Annotated[RecordStatus | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> CustomerPage:
    rows, total = await customers.list_rows(
        user,
        search=search,
        branch=branch,
        status=record_status,
        page=page,
        limit=limit,
    )
    return CustomerPage(
        items=rows, total=total, page=page, limit=limit, pages=_pages(total, limit)
    )


@router.get("/{record_id}", response_model=CustomerRow)
async def read_customer(
    record_id: str,
    user: CurrentUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
) -> CustomerRow:
    """One record with its real values. A General User can only reach their own."""
    row = await customers.get_row(user, record_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Customer record not found"
        )
    return row


@router.delete("/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_customer(
    record_id: str,
    request: Request,
    user: CurrentUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    """Soft delete only: `deleted_at` is set and the document stays (§4.3)."""
    deleted = await customers.soft_delete(user, record_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Customer record not found"
        )
    await audit.record(
        action=AuditAction.DELETE,
        entity="customers",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=record_id,
        detail={"operation": "soft_delete"},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
