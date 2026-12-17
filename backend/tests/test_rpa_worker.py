"""RPA worker: claim, approved-only guard, portal call and sanitised failures (D42)."""

from __future__ import annotations

import asyncio

from app.models.enums import AuditAction, PipelineStage, RecordStatus, RpaStatus, StageState
from app.services.rpa_worker import RpaWorker
from tests.fakes import (
    FakeAuditRepository,
    FakeCustomerRepository,
    FakeFormRepository,
    FakeRpaRepository,
    make_customer,
    make_form,
)


class FakePortal:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.submitted = []

    def submit(self, customer) -> None:
        if self.error is not None:
            raise self.error
        self.submitted.append(customer)


def build_worker(*, error: Exception | None = None, customer_doc: dict | None = None):
    form = make_form(form_id="FRM-1")
    customers = FakeCustomerRepository(
        customer_doc or make_customer(customer_id="CUS-1", form_id="FRM-1")
    )
    forms = FakeFormRepository(form)
    audit = FakeAuditRepository()
    rpa = FakeRpaRepository()
    portal = FakePortal(error)
    worker = RpaWorker(
        rpa,
        customers,
        portal,
        forms=forms,
        audit=audit,
        worker_id="test-worker",
    )
    return worker, rpa, forms, audit, portal


def test_worker_submits_approved_customer_and_records_success() -> None:
    async def scenario():
        worker, rpa, forms, audit, portal = build_worker()
        await rpa.enqueue(
            customer_id="CUS-1", form_id="FRM-1", owner_id="507f1f77bcf86cd799439011"
        )
        result = await worker.process_next()
        return result, rpa, forms, audit, portal

    result, rpa, forms, audit, portal = asyncio.run(scenario())

    assert result is not None
    assert result.status is RpaStatus.SUCCEEDED
    assert result.started_at is not None
    assert result.finished_at is not None
    assert len(portal.submitted) == 1
    submitted = portal.submitted[0]
    assert submitted.customer_id == "CUS-1"
    assert submitted.full_name == "Aung Aung"
    assert submitted.nrc_number == "12/ABC(N)123456"
    assert rpa.rows[0].status is RpaStatus.SUCCEEDED
    assert forms.stages[("FRM-1", PipelineStage.RPA.value)] == (
        StageState.DONE,
        "Submitted to banking software",
    )
    assert audit.actions() == [AuditAction.RPA.value]
    assert audit.events[0]["detail"]["result"] == "succeeded"
    assert audit.events[0]["detail"]["worker_id"] == "test-worker"


def test_worker_fails_without_calling_portal_when_customer_is_not_approved() -> None:
    async def scenario():
        worker, rpa, forms, audit, portal = build_worker(
            customer_doc=make_customer(
                customer_id="CUS-1", form_id="FRM-1", status=RecordStatus.DRAFT
            )
        )
        await rpa.enqueue(
            customer_id="CUS-1", form_id="FRM-1", owner_id="507f1f77bcf86cd799439011"
        )
        result = await worker.process_next()
        return result, rpa, forms, audit, portal

    result, rpa, forms, audit, portal = asyncio.run(scenario())

    assert result is not None
    assert result.status is RpaStatus.FAILED
    assert portal.submitted == []
    assert rpa.rows[0].message == "Approved customer record was not found"
    assert forms.stages[("FRM-1", PipelineStage.RPA.value)][0] is StageState.FAILED
    assert audit.events[0]["detail"]["result"] == "failed"


def test_worker_failure_message_contains_no_secret_or_pii() -> None:
    async def scenario():
        worker, rpa, _forms, audit, _portal = build_worker(
            error=RuntimeError(
                "login failed password=super-secret phone=09771234567"
            )
        )
        await rpa.enqueue(
            customer_id="CUS-1", form_id="FRM-1", owner_id="507f1f77bcf86cd799439011"
        )
        result = await worker.process_next()
        return result, audit

    result, audit = asyncio.run(scenario())

    assert result is not None
    assert result.status is RpaStatus.FAILED
    assert result.message == "Bank portal submission failed (RuntimeError)"
    assert "super-secret" not in (result.message or "")
    assert "09771234567" not in (result.message or "")
    detail = audit.events[0]["detail"]
    assert detail["error_type"] == "RuntimeError"
    assert "super-secret" not in str(detail)


def test_worker_returns_none_when_queue_is_empty() -> None:
    async def scenario():
        worker, _, _, _, portal = build_worker()
        return await worker.process_next(), portal.submitted

    result, submitted = asyncio.run(scenario())

    assert result is None
    assert submitted == []


def test_worker_processes_up_to_limit() -> None:
    async def scenario():
        customers = FakeCustomerRepository(
            make_customer(customer_id="CUS-1", form_id="FRM-1"),
            make_customer(customer_id="CUS-2", form_id="FRM-2"),
            make_customer(customer_id="CUS-3", form_id="FRM-3"),
        )
        rpa = FakeRpaRepository()
        portal = FakePortal()
        worker = RpaWorker(rpa, customers, portal)
        for index in range(3):
            await rpa.enqueue(
                customer_id=f"CUS-{index + 1}",
                form_id=f"FRM-{index + 1}",
                owner_id="507f1f77bcf86cd799439011",
            )
        return await worker.run(limit=2), rpa, portal

    processed, rpa, portal = asyncio.run(scenario())

    assert len(processed) == 2
    assert len(portal.submitted) == 2
    assert sum(row.status is RpaStatus.QUEUED for row in rpa.rows) == 1
