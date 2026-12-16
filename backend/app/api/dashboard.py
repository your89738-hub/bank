"""Dashboard summary route (§4.2, D11).

One route, two shapes: an administrator sees the whole organisation, a General User sees
their own records and no account totals. The split is decided by `users.role`, never by
the browser (D11, D22).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_customers, get_users
from app.core.permissions import CurrentUser
from app.services.customers import CustomerRepository
from app.services.dashboard import DashboardService, DashboardSummary
from app.services.users import UserRepository

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
async def read_summary(
    user: CurrentUser,
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    users: Annotated[UserRepository, Depends(get_users)],
) -> DashboardSummary:
    return await DashboardService(customers, users).summary(user)
