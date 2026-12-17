"""RPA worker orchestration: claim, re-check approval, submit, log (Phase 9, D42).

The worker has one hard guard at execution time: after claiming a queued attempt it
re-reads the customer with `get_approved_for_rpa`, which filters to live `approved`
rows only. A record that was soft-deleted, missing or somehow not approved is failed
without ever reaching the banking portal. Error messages stored in `rpa_logs` contain
only the exception class name, never customer data, credentials or portal URLs.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

from app.models.enums import AuditAction, PipelineStage, RpaStatus, StageState
from app.services.audit import AuditRepository
from app.services.customers import ApprovedCustomer, CustomerRepository
from app.services.forms import FormRepository
from app.services.rpa_logs import RpaLogRow, RpaRepository


class BankPortal(Protocol):
    """What the worker needs from a banking-software adapter."""

    def submit(self, customer: ApprovedCustomer) -> None:
        """Enter one approved customer record. Raise on any failure."""


class RpaWorker:
    def __init__(
        self,
        rpa: RpaRepository,
        customers: CustomerRepository,
        portal: BankPortal,
        *,
        forms: FormRepository | None = None,
        audit: AuditRepository | None = None,
        worker_id: str = "rpa-worker",
    ) -> None:
        self._rpa = rpa
        self._customers = customers
        self._portal = portal
        self._forms = forms
        self._audit_repo = audit
        self._worker_id = worker_id

    async def _record_audit(
        self, *, log: RpaLogRow, status: RpaStatus, error_type: str | None = None
    ) -> None:
        if self._audit_repo is None:
            return
        await self._audit_repo.record(
            action=AuditAction.RPA,
            entity="rpa_logs",
            entity_id=log.id,
            detail={
                "result": status.value,
                "customer_id": log.customer_id,
                "form_id": log.form_id,
                "attempt": log.attempt,
                "worker_id": self._worker_id,
                **({"error_type": error_type} if error_type else {}),
            },
        )

    async def _finish(
        self,
        log: RpaLogRow,
        status: RpaStatus,
        message: str,
        *,
        error_type: str | None = None,
    ) -> RpaLogRow:
        finished = await self._rpa.finish(log.id, status, message)
        result = finished or log.model_copy(
            update={"status": status, "message": message}
        )
        if self._forms is not None:
            await self._forms.finish_stage(
                log.form_id,
                PipelineStage.RPA,
                state=(
                    StageState.DONE if status is RpaStatus.SUCCEEDED else StageState.FAILED
                ),
                message=message[:500],
            )
        await self._record_audit(log=result, status=status, error_type=error_type)
        return result

    async def process_next(self) -> RpaLogRow | None:
        """Claim and process one queued attempt, or return None when the queue is empty."""
        claimed = await self._rpa.claim_next()
        if claimed is None:
            return None

        if self._forms is not None:
            await self._forms.start_stage(claimed.form_id, PipelineStage.RPA)

        customer = await self._customers.get_approved_for_rpa(claimed.customer_id)
        if customer is None:
            return await self._finish(
                claimed,
                RpaStatus.FAILED,
                "Approved customer record was not found",
                error_type="CustomerNotApproved",
            )

        try:
            await asyncio.to_thread(self._portal.submit, customer)
        except Exception as exc:  # noqa: BLE001 - every portal failure must be logged
            error_type = type(exc).__name__
            return await self._finish(
                claimed,
                RpaStatus.FAILED,
                f"Bank portal submission failed ({error_type})",
                error_type=error_type,
            )

        return await self._finish(
            claimed, RpaStatus.SUCCEEDED, "Submitted to banking software"
        )

    async def run(self, *, limit: int = 10) -> list[RpaLogRow]:
        """Process up to `limit` queued attempts."""
        processed: list[RpaLogRow] = []
        for _ in range(max(0, limit)):
            result = await self.process_next()
            if result is None:
                break
            processed.append(result)
        return processed


__all__ = ["BankPortal", "RpaWorker"]
