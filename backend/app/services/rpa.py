"""RPA queue policy, retry backoff and scoped summary (Phase 9, D42).

Only live approved customer records are ever considered. Queueing is separate from
approval: Phase 8 never calls this service, and a draft or rejected record can never
produce a queued attempt. A failed attempt is retried by appending the next numbered
attempt after an exponential backoff, while the attempt count stays below the configured
maximum. Each attempt has its own immutable `rpa_logs` document.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.config import settings
from app.models.enums import RpaStatus
from app.services.customers import CustomerRepository
from app.services.rpa_logs import RpaLogRow, RpaRepository
from app.services.users import UserPublic


class RpaSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["admin", "user"]
    total: int
    queued: int
    running: int
    succeeded: int
    failed: int
    success_rate: float | None = None


class QueueSyncResult(BaseModel):
    """Outcome of one queue scan. No banking software is contacted here."""

    model_config = ConfigDict(extra="forbid")

    scanned: int
    queued: int
    retries: int
    skipped: int


def as_utc(moment: datetime) -> datetime:
    """PyMongo returns naive UTC datetimes by default; comparisons stay timezone-safe."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def retry_due(
    latest: RpaLogRow,
    now: datetime,
    *,
    max_attempts: int,
    backoff_seconds: int,
) -> bool:
    """Whether a failed attempt is eligible for the next attempt at `now`."""
    if latest.status is not RpaStatus.FAILED:
        return False
    if latest.attempt >= max_attempts:
        return False
    if backoff_seconds <= 0:
        return True
    anchor = as_utc(latest.finished_at or latest.created_at)
    delay = backoff_seconds * (2 ** (latest.attempt - 1))
    return anchor + timedelta(seconds=delay) <= as_utc(now)


class RpaService:
    def __init__(
        self,
        customers: CustomerRepository,
        rpa: RpaRepository,
        *,
        max_attempts: int | None = None,
        backoff_seconds: int | None = None,
    ) -> None:
        self._customers = customers
        self._rpa = rpa
        self._max_attempts = max(1, max_attempts or settings.rpa_max_attempts)
        self._backoff_seconds = max(
            0,
            settings.rpa_retry_backoff_seconds
            if backoff_seconds is None
            else backoff_seconds,
        )

    async def sync_approved(self, *, now: datetime | None = None) -> QueueSyncResult:
        """Queue approved records without a log, plus failed attempts due for retry."""
        moment = as_utc(now or datetime.now(UTC))
        approved = await self._customers.list_approved_for_rpa()
        latest_by_customer = await self._rpa.latest_for_customers(
            [customer.customer_id for customer in approved]
        )
        queued = 0
        retries = 0
        skipped = 0

        for customer in approved:
            latest = latest_by_customer.get(customer.customer_id)
            if latest is None:
                created = await self._rpa.enqueue(
                    customer_id=customer.customer_id,
                    form_id=customer.form_id,
                    owner_id=customer.owner_id,
                    attempt=1,
                )
                if created is not None:
                    queued += 1
                else:
                    skipped += 1
                continue

            if retry_due(
                latest,
                moment,
                max_attempts=self._max_attempts,
                backoff_seconds=self._backoff_seconds,
            ):
                created = await self._rpa.enqueue(
                    customer_id=customer.customer_id,
                    form_id=customer.form_id,
                    owner_id=customer.owner_id,
                    attempt=latest.attempt + 1,
                )
                if created is not None:
                    retries += 1
                else:
                    skipped += 1
            else:
                skipped += 1

        return QueueSyncResult(
            scanned=len(approved), queued=queued, retries=retries, skipped=skipped
        )

    async def summary(self, viewer: UserPublic) -> RpaSummary:
        counts = await self._rpa.counts(viewer)
        queued = counts.get(RpaStatus.QUEUED.value, 0)
        running = counts.get(RpaStatus.RUNNING.value, 0)
        succeeded = counts.get(RpaStatus.SUCCEEDED.value, 0)
        failed = counts.get(RpaStatus.FAILED.value, 0)
        finished = succeeded + failed
        return RpaSummary(
            scope="admin" if viewer.is_admin else "user",
            total=queued + running + succeeded + failed,
            queued=queued,
            running=running,
            succeeded=succeeded,
            failed=failed,
            success_rate=(round(succeeded / finished, 4) if finished else None),
        )

    async def recover_stale(
        self, *, stale_after_seconds: int | None = None, now: datetime | None = None
    ) -> int:
        """Fail attempts whose worker disappeared; policy will retry them when due."""
        seconds = max(
            1,
            stale_after_seconds
            if stale_after_seconds is not None
            else max(900, self._backoff_seconds * 3),
        )
        moment = as_utc(now or datetime.now(UTC))
        return await self._rpa.recover_stale_running(moment - timedelta(seconds=seconds))


__all__ = [
    "QueueSyncResult",
    "RpaService",
    "RpaSummary",
    "as_utc",
    "retry_due",
]
