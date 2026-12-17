"""Human verification and approval orchestration (A§5 steps 8-9, D12-D16).

The uploader reviews the latest extraction draft, corrects the eight fields and either
approves (the customer record is encrypted and saved, the form becomes `approved`) or
rejects (no customer record, the form becomes `rejected`). Only the uploader may decide:
an administrator can view the form but never approve a customer record (D12). Branch is
fixed to the uploader's profile (D13). Neither path triggers RPA (Phase 9).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.models.customer import CustomerFields, ExtractedFields
from app.models.enums import PipelineStage, RecordStatus, StageState
from app.services.customers import (
    CustomerExistsError,
    CustomerRepository,
    CustomerRow,
)
from app.services.extractions import ExtractionRepository
from app.services.forms import FormRepository, FormRow
from app.services.users import UserPublic
from app.services.verifications import VerificationRepository, VerificationRow

FIELD_ORDER = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
    "branch",
    "account_type",
    "initial_deposit",
)

Decision = Literal["approve", "reject"]


class VerificationError(Exception):
    """Base class for verification failures mapped to HTTP errors by the route."""


class VerificationNotFoundError(VerificationError):
    """The form does not exist or is outside the viewer's scope."""


class VerificationForbiddenError(VerificationError):
    """The viewer can see the form but is not its uploader (D12)."""


class VerificationConflictError(VerificationError):
    """The form has already been approved or rejected."""


class BranchMismatchError(VerificationError):
    """The submitted branch differs from the uploader's branch (D13)."""


class VerificationFailedError(VerificationError):
    """The decision could not be persisted; any partial write was rolled back."""


class VerificationOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
    form: FormRow
    customer: CustomerRow | None = None
    verification: VerificationRow
    attempt: int | None = None


def compare_fields(
    previous_fields: ExtractedFields | None, final_fields: CustomerFields
) -> list[dict[str, Any]]:
    """Return one change per field whose final value differs from the draft."""
    previous_values = (
        previous_fields.model_dump(mode="json")
        if previous_fields is not None
        else {field: None for field in FIELD_ORDER}
    )
    final_values = final_fields.model_dump(mode="json")
    changes: list[dict[str, Any]] = []
    for field in FIELD_ORDER:
        previous = previous_values.get(field)
        corrected = final_values.get(field)
        if previous != corrected:
            changes.append(
                {"field": field, "previous": previous, "corrected": corrected}
            )
    return changes


class VerificationService:
    def __init__(
        self,
        forms: FormRepository,
        customers: CustomerRepository,
        extractions: ExtractionRepository,
        verifications: VerificationRepository,
    ) -> None:
        self._forms = forms
        self._customers = customers
        self._extractions = extractions
        self._verifications = verifications

    async def submit(
        self,
        viewer: UserPublic,
        form_id: str,
        *,
        decision: Decision,
        fields: CustomerFields | None = None,
        note: str | None = None,
    ) -> VerificationOutcome:
        form = await self._forms.get_row(viewer, form_id)
        if form is None:
            raise VerificationNotFoundError(form_id)
        if form.owner_id != viewer.id:
            raise VerificationForbiddenError(
                "Only the uploader can verify and approve this form"
            )
        if form.status is not RecordStatus.DRAFT:
            raise VerificationConflictError(
                f"This form has already been {form.status.value}"
            )

        clean_note = note.strip() if note and note.strip() else None
        if decision == "reject":
            return await self._reject(viewer, form, clean_note)
        if fields is None:
            raise VerificationFailedError("Approval requires all eight fields")
        if fields.branch is not form.branch:
            raise BranchMismatchError(
                f"Branch is fixed to the uploader's branch ({form.branch.value})"
            )
        return await self._approve(viewer, form, fields, clean_note)

    async def _fail_stages(
        self, form_id: str, stages: tuple[PipelineStage, ...], message: str
    ) -> None:
        for stage in stages:
            await self._forms.finish_stage(
                form_id, stage, state=StageState.FAILED, message=message
            )

    async def _approve(
        self,
        viewer: UserPublic,
        form: FormRow,
        fields: CustomerFields,
        note: str | None,
    ) -> VerificationOutcome:
        extraction = await self._extractions.latest(form.form_id)
        changes = compare_fields(
            None if extraction is None else extraction.fields, fields
        )
        # Claim the form first: a concurrent request loses this conditional update
        # before it can touch the winning request's customers or stage state.
        moved = await self._forms.set_status(
            form.form_id, RecordStatus.APPROVED, expected=RecordStatus.DRAFT
        )
        if not moved:
            raise VerificationConflictError("This form was already processed")

        await self._forms.start_stage(form.form_id, PipelineStage.VERIFY)
        await self._forms.start_stage(form.form_id, PipelineStage.SAVE)

        try:
            customer = await self._customers.create_verified(
                viewer=viewer, form_id=form.form_id, fields=fields
            )
        except CustomerExistsError as exc:
            await self._forms.set_status(
                form.form_id, RecordStatus.DRAFT, expected=RecordStatus.APPROVED
            )
            await self._fail_stages(
                form.form_id,
                (PipelineStage.VERIFY, PipelineStage.SAVE),
                "another verification already saved this form",
            )
            raise VerificationConflictError(
                "This form has already been approved"
            ) from exc
        except Exception as exc:
            await self._forms.set_status(
                form.form_id, RecordStatus.DRAFT, expected=RecordStatus.APPROVED
            )
            await self._fail_stages(
                form.form_id,
                (PipelineStage.VERIFY, PipelineStage.SAVE),
                "customer record could not be saved",
            )
            raise VerificationFailedError(
                "The approved record could not be saved"
            ) from exc

        try:
            log = await self._verifications.record(
                form_id=form.form_id,
                customer_id=customer.customer_id,
                actor_id=viewer.id,
                action="approve",
                changes=changes,
                note=note,
            )
        except Exception as exc:
            await self._customers.soft_delete(viewer, customer.id)
            await self._forms.set_status(
                form.form_id, RecordStatus.DRAFT, expected=RecordStatus.APPROVED
            )
            await self._fail_stages(
                form.form_id,
                (PipelineStage.VERIFY, PipelineStage.SAVE),
                "verification log could not be saved",
            )
            raise VerificationFailedError(
                "The verification decision could not be saved"
            ) from exc

        await self._forms.finish_stage(
            form.form_id, PipelineStage.VERIFY, message="approved"
        )
        await self._forms.finish_stage(
            form.form_id,
            PipelineStage.SAVE,
            message=f"customer {customer.customer_id}",
        )
        return VerificationOutcome(
            decision="approve",
            form=form.model_copy(update={"status": RecordStatus.APPROVED}),
            customer=customer,
            verification=log,
            attempt=None if extraction is None else extraction.attempt,
        )

    async def _reject(
        self, viewer: UserPublic, form: FormRow, note: str | None
    ) -> VerificationOutcome:
        moved = await self._forms.set_status(
            form.form_id, RecordStatus.REJECTED, expected=RecordStatus.DRAFT
        )
        if not moved:
            raise VerificationConflictError("This form was already processed")

        await self._forms.start_stage(form.form_id, PipelineStage.VERIFY)
        try:
            log = await self._verifications.record(
                form_id=form.form_id,
                customer_id=None,
                actor_id=viewer.id,
                action="reject",
                changes=[],
                note=note,
            )
        except Exception as exc:
            await self._forms.set_status(
                form.form_id, RecordStatus.DRAFT, expected=RecordStatus.REJECTED
            )
            await self._fail_stages(
                form.form_id,
                (PipelineStage.VERIFY,),
                "rejection could not be saved",
            )
            raise VerificationFailedError(
                "The verification decision could not be saved"
            ) from exc

        await self._forms.finish_stage(
            form.form_id, PipelineStage.VERIFY, message="rejected"
        )
        await self._forms.finish_stage(
            form.form_id,
            PipelineStage.SAVE,
            message="skipped: rejected",
        )
        return VerificationOutcome(
            decision="reject",
            form=form.model_copy(update={"status": RecordStatus.REJECTED}),
            customer=None,
            verification=log,
        )


__all__ = [
    "FIELD_ORDER",
    "BranchMismatchError",
    "Decision",
    "VerificationConflictError",
    "VerificationError",
    "VerificationFailedError",
    "VerificationForbiddenError",
    "VerificationNotFoundError",
    "VerificationOutcome",
    "VerificationService",
    "compare_fields",
]
