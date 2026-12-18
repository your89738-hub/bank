"""Human verification and approval endpoint (A§5 steps 8-9, D12, D16).

`POST /api/forms/{form_id}/verification` takes the uploader's decision. Approval requires
the required fields of the 45-field M CB contract (D48) and creates the encrypted customer
record; rejection creates no customer. An administrator may see the form but gets 403
here, because the user - not the admin - verifies their own records (D12). Success is
audited as `approve`/`reject` with non-PII detail; in-route failures are audited as a
failed `verify`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import (
    get_audit,
    get_customers,
    get_engine,
    get_extractions,
    get_forms,
    get_storage,
    get_training_pool,
    get_verifications,
)
from app.core.config import settings
from app.core.permissions import CurrentUser
from app.core.storage import StorageBackend
from app.models.customer import CustomerFields
from app.models.enums import AuditAction
from app.services.audit import AuditRepository
from app.services.customers import CustomerRepository
from app.services.engine import ExtractionEngine
from app.services.extractions import ExtractionRepository
from app.services.forms import FormRepository
from app.services.training_pool import TrainingPoolRepository
from app.services.verification import (
    BranchMismatchError,
    VerificationConflictError,
    VerificationFailedError,
    VerificationForbiddenError,
    VerificationNotFoundError,
    VerificationOutcome,
    VerificationService,
)
from app.services.verifications import VerificationRepository

router = APIRouter(prefix="/forms", tags=["verification"])


class VerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    fields: CustomerFields | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _require_fields_for_approval(self) -> VerificationRequest:
        if self.decision == "approve" and self.fields is None:
            raise ValueError("Required customer fields are missing for approval")
        return self


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


async def _audit(
    audit: AuditRepository,
    request: Request,
    user: CurrentUser,
    *,
    action: AuditAction,
    form_id: str,
    detail: dict,
) -> None:
    await audit.record(
        action=action,
        entity="bank_forms",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=form_id,
        detail=detail,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


async def _audit_failure(
    audit: AuditRepository,
    request: Request,
    user: CurrentUser,
    form_id: str,
    error: Exception,
    *,
    result: str = "failed",
) -> None:
    await _audit(
        audit,
        request,
        user,
        action=AuditAction.VERIFY,
        form_id=form_id,
        detail={
            "result": result,
            "error_type": type(error).__name__,
        },
    )


@router.post("/{form_id}/verification", response_model=VerificationOutcome)
async def verify_form(
    form_id: str,
    payload: VerificationRequest,
    request: Request,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    customers: Annotated[CustomerRepository, Depends(get_customers)],
    extractions: Annotated[ExtractionRepository, Depends(get_extractions)],
    verifications: Annotated[VerificationRepository, Depends(get_verifications)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
    engine: Annotated[ExtractionEngine, Depends(get_engine)],
    training_pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> VerificationOutcome:
    """Approve (save customer) or reject (no customer). Never triggers RPA."""
    service = VerificationService(
        forms,
        customers,
        extractions,
        verifications,
        storage=storage,
        engine=engine,
        training_pool=training_pool,
        capture_enabled=settings.training_capture_enabled,
    )
    try:
        outcome = await service.submit(
            user,
            form_id,
            decision=payload.decision,
            fields=payload.fields,
            note=payload.note,
        )
    except VerificationNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        ) from error
    except VerificationForbiddenError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
        ) from error
    except BranchMismatchError as error:
        await _audit_failure(audit, request, user, form_id, error)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except VerificationConflictError as error:
        await _audit_failure(audit, request, user, form_id, error, result="conflict")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    except VerificationFailedError as error:
        await _audit_failure(audit, request, user, form_id, error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)
        ) from error

    action = (
        AuditAction.APPROVE if outcome.decision == "approve" else AuditAction.REJECT
    )
    await _audit(
        audit,
        request,
        user,
        action=action,
        form_id=form_id,
        detail={
            "result": "success",
            "decision": outcome.decision,
            "customer_id": (
                None if outcome.customer is None else outcome.customer.customer_id
            ),
            "attempt": outcome.attempt,
            "changed_fields": [change.field for change in outcome.verification.changes],
            "change_count": len(outcome.verification.changes),
            "note_present": bool(payload.note and payload.note.strip()),
        },
    )
    return outcome
