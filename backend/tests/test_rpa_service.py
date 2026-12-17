"""RPA queue policy: approved-only, exponential retry and max attempts (D42)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.models.enums import RecordStatus, RpaStatus
from app.services.rpa import RpaService
from tests.fakes import FakeCustomerRepository, FakeRpaRepository, make_customer


def make_customers() -> FakeCustomerRepository:
    return FakeCustomerRepository(
        make_customer(customer_id="CUS-APPROVED", form_id="FRM-APPROVED"),
        make_customer(
            customer_id="CUS-DRAFT",
            form_id="FRM-DRAFT",
            status=RecordStatus.DRAFT,
        ),
        make_customer(
            customer_id="CUS-REJECTED",
            form_id="FRM-REJECTED",
            status=RecordStatus.REJECTED,
        ),
        make_customer(customer_id="CUS-DELETED", form_id="FRM-DELETED"),
    )


def test_sync_queues_only_live_approved_customers() -> None:
    async def scenario():
        customers = make_customers()
        customers.documents[-1]["deleted_at"] = datetime.now(UTC)
        rpa = FakeRpaRepository()
        result = await RpaService(customers, rpa).sync_approved()
        return result, rpa

    result, rpa = asyncio.run(scenario())

    assert result.scanned == 1
    assert result.queued == 1
    assert [row.customer_id for row in rpa.rows] == ["CUS-APPROVED"]
    assert rpa.rows[0].status is RpaStatus.QUEUED
    assert rpa.rows[0].attempt == 1
    assert rpa.rows[0].owner_id == "507f1f77bcf86cd799439011"


def test_sync_is_idempotent_for_queued_or_succeeded_attempts() -> None:
    async def scenario():
        customers = FakeCustomerRepository(
            make_customer(customer_id="CUS-1", form_id="FRM-1")
        )
        rpa = FakeRpaRepository()
        service = RpaService(customers, rpa)
        first = await service.sync_approved()
        second = await service.sync_approved()
        await rpa.claim_next()
        await rpa.finish(rpa.rows[0].id, RpaStatus.SUCCEEDED, "done")
        third = await service.sync_approved()
        return first, second, third, rpa

    first, second, third, rpa = asyncio.run(scenario())

    assert (first.queued, first.skipped) == (1, 0)
    assert (second.queued, second.skipped) == (0, 1)
    assert (third.queued, third.retries, third.skipped) == (0, 0, 1)
    assert len(rpa.rows) == 1


def test_failed_attempt_retries_after_backoff_then_stops_at_max() -> None:
    async def scenario():
        customers = FakeCustomerRepository(
            make_customer(customer_id="CUS-1", form_id="FRM-1")
        )
        rpa = FakeRpaRepository()
        service = RpaService(customers, rpa, max_attempts=3, backoff_seconds=300)
        now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

        await service.sync_approved(now=now)
        await rpa.claim_next()
        await rpa.finish(rpa.rows[0].id, RpaStatus.FAILED, "boom")
        finished = rpa.rows[0].finished_at
        assert finished is not None

        early = await service.sync_approved(now=finished + timedelta(seconds=299))
        due = await service.sync_approved(now=finished + timedelta(seconds=300))
        assert (early.retries, due.retries) == (0, 1)
        assert rpa.rows[-1].attempt == 2

        await rpa.claim_next()
        await rpa.finish(rpa.rows[-1].id, RpaStatus.FAILED, "boom again")
        second_finished = rpa.rows[-1].finished_at
        assert second_finished is not None
        # Exponential backoff: attempt 2 waits 600 seconds.
        assert (
            await service.sync_approved(now=second_finished + timedelta(seconds=599))
        ).retries == 0
        assert (
            await service.sync_approved(now=second_finished + timedelta(seconds=600))
        ).retries == 1
        assert rpa.rows[-1].attempt == 3

        await rpa.claim_next()
        await rpa.finish(rpa.rows[-1].id, RpaStatus.FAILED, "third failure")
        final = await service.sync_approved(now=datetime.now(UTC) + timedelta(days=1))
        assert final.retries == 0
        assert final.skipped == 1
        assert len(rpa.rows) == 3
        return True

    assert asyncio.run(scenario())


def test_summary_is_scoped_to_the_viewer() -> None:
    async def scenario():
        customers = make_customers()
        rpa = FakeRpaRepository()
        await rpa.enqueue(
            customer_id="CUS-APPROVED",
            form_id="FRM-APPROVED",
            owner_id="507f1f77bcf86cd799439011",
        )
        await rpa.enqueue(
            customer_id="CUS-OTHER",
            form_id="FRM-OTHER",
            owner_id="507f1f77bcf86cd799439013",
        )
        service = RpaService(customers, rpa)
        from tests.fakes import make_admin, make_user

        owner = await service.summary(make_user().to_public())
        admin = await service.summary(make_admin().to_public())
        return owner, admin

    owner, admin = asyncio.run(scenario())

    assert owner.total == 1
    assert admin.total == 2


def test_recover_stale_running_fails_stuck_attempts() -> None:
    async def scenario():
        rpa = FakeRpaRepository()
        service = RpaService(FakeCustomerRepository(), rpa, backoff_seconds=0)
        await rpa.enqueue(customer_id="CUS-1", form_id="FRM-1", owner_id=None)
        await rpa.claim_next()
        stale = rpa.rows[0].model_copy(
            update={"started_at": datetime.now(UTC) - timedelta(hours=2)}
        )
        rpa._replace(stale, updated_at=datetime.now(UTC))
        recovered = await service.recover_stale(
            stale_after_seconds=3600, now=datetime.now(UTC)
        )
        return recovered, rpa.rows[0].status

    recovered, status = asyncio.run(scenario())

    assert recovered == 1
    assert status is RpaStatus.FAILED
