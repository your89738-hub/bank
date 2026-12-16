"""Dashboard summary (§4.2, D11).

One endpoint serves both dashboards. An administrator gets organisation-wide numbers plus
the account totals; a General User gets the same shape restricted to the rows they created,
with `users` left empty because they have no access to account management (D11, D22).

The numbers are counted in MongoDB rather than in the browser, so the response stays the
same size as the data grows to the 300 forms/day design target.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.enums import Branch, RecordStatus
from app.services.customers import CustomerRepository
from app.services.users import UserPublic, UserRepository

# The four branches keep Myanmar time. `created_at` is stored in UTC, so "today" is
# measured from local midnight and converted back for the query.
LOCAL_TZ = timezone(timedelta(hours=6, minutes=30), "Asia/Yangon")


def start_of_local_day(now: datetime | None = None) -> datetime:
    """UTC instant of the most recent local midnight."""
    local = (now or datetime.now(UTC)).astimezone(LOCAL_TZ)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(UTC)


class BranchTally(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch: Branch
    count: int


class UserTally(BaseModel):
    """Account totals. Admin-only; a General User never receives this block (D22)."""

    model_config = ConfigDict(extra="forbid")

    total: int
    active: int
    admins: int
    general_users: int


class DashboardSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["admin", "user"]
    total_customers: int
    customers_today: int
    pending_customers: int
    approved_customers: int
    rejected_customers: int
    branches: list[BranchTally]
    users: UserTally | None = None


class DashboardService:
    def __init__(
        self, customers: CustomerRepository, users: UserRepository
    ) -> None:
        self._customers = customers
        self._users = users

    async def summary(self, viewer: UserPublic) -> DashboardSummary:
        today = start_of_local_day()
        total = await self._customers.count(viewer)
        today_count = await self._customers.count_created_since(viewer, today)
        pending = await self._customers.count(viewer, status=RecordStatus.DRAFT)
        approved = await self._customers.count(viewer, status=RecordStatus.APPROVED)
        rejected = await self._customers.count(viewer, status=RecordStatus.REJECTED)
        branches = await self._branch_tallies(viewer)

        return DashboardSummary(
            scope="admin" if viewer.is_admin else "user",
            total_customers=total,
            customers_today=today_count,
            pending_customers=pending,
            approved_customers=approved,
            rejected_customers=rejected,
            branches=branches,
            users=await self._user_tally() if viewer.is_admin else None,
        )

    async def _branch_tallies(self, viewer: UserPublic) -> list[BranchTally]:
        """Every branch is listed, including the ones with no records yet."""
        counted = dict(await self._customers.count_by_branch(viewer))
        tallies = [
            BranchTally(branch=branch, count=counted.get(branch.value, 0))
            for branch in Branch
        ]
        return sorted(tallies, key=lambda tally: (-tally.count, tally.branch.value))

    async def _user_tally(self) -> UserTally:
        by_role = await self._users.count_by_role()
        return UserTally(
            total=sum(by_role.values()),
            active=await self._users.count_accounts(is_active=True),
            admins=by_role.get("admin", 0),
            general_users=by_role.get("user", 0),
        )
