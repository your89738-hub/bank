"""Administrator-only training pool controls and export (D50).

Every route requires an administrator. Audit entries record only counts, sample IDs,
form IDs, fields and statuses: labels, crops and customer PII never enter the audit
trail. Export returns a ZIP manifest plus PNG crops with `Cache-Control: no-store`.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict

from app.api.deps import get_audit, get_training_pool
from app.core.permissions import AdminUser
from app.models.enums import AuditAction, TrainingSampleStatus
from app.services.audit import AuditRepository
from app.services.training_pool import (
    TrainingPoolRepository,
    TrainingSampleConflictError,
    TrainingSampleNotFoundError,
    TrainingSampleRow,
)

router = APIRouter(prefix="/training", tags=["training"])


class TrainingStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    pending: int
    approved: int
    rejected: int
    expired: int
    by_kind: dict[str, int]
    crop_bytes: int
    retention_days: int
    capture_enabled: bool


class TrainingSamplePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TrainingSampleRow]
    total: int
    page: int
    limit: int
    pages: int


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]


class CountResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int


class ExportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exported: int


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


async def _audit(
    audit: AuditRepository,
    request: Request,
    admin: Any,
    *,
    operation: str,
    detail: dict[str, Any],
    entity: str = "training_samples",
    entity_id: str | None = None,
) -> None:
    await audit.record(
        action=AuditAction.TRAINING,
        entity=entity,
        actor_id=admin.id,
        actor_role=admin.role,
        entity_id=entity_id,
        detail={"operation": operation, **detail},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


@router.get("/stats", response_model=TrainingStats)
async def training_stats(
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
) -> TrainingStats:
    del admin
    return TrainingStats(**await pool.stats())


@router.get("/samples", response_model=TrainingSamplePage)
async def list_training_samples(
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    sample_status: Annotated[TrainingSampleStatus | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TrainingSamplePage:
    del admin
    items, total = await pool.list_samples(status=sample_status, page=page, limit=limit)
    pages = 0 if total == 0 else (total + limit - 1) // limit
    return TrainingSamplePage(
        items=items, total=total, page=page, limit=limit, pages=pages
    )


@router.post("/samples/{sample_id}/review", response_model=TrainingSampleRow)
async def review_training_sample(
    sample_id: str,
    payload: ReviewRequest,
    request: Request,
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> TrainingSampleRow:
    decision = (
        TrainingSampleStatus.APPROVED
        if payload.decision == "approve"
        else TrainingSampleStatus.REJECTED
    )
    try:
        row = await pool.review(sample_id, reviewer_id=admin.id, decision=decision)
    except TrainingSampleNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Training sample not found"
        ) from error
    except TrainingSampleConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    await _audit(
        audit,
        request,
        admin,
        operation="review",
        entity_id=row.sample_id,
        detail={"sample_id": row.sample_id, "decision": decision.value},
    )
    return row


@router.post("/purge", response_model=CountResult)
async def purge_training_samples(
    request: Request,
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> CountResult:
    count = await pool.purge_expired()
    await _audit(audit, request, admin, operation="purge", detail={"purged": count})
    return CountResult(count=count)


@router.delete("/erase/{form_id}", response_model=CountResult)
async def erase_training_samples(
    form_id: str,
    request: Request,
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> CountResult:
    count = await pool.erase_form(form_id)
    await _audit(
        audit,
        request,
        admin,
        operation="erase",
        entity_id=form_id,
        detail={"form_id": form_id, "erased": count},
    )
    return CountResult(count=count)


@router.get("/export")
async def export_training_samples(
    request: Request,
    admin: AdminUser,
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    samples = await pool.export_approved()
    buffer = io.BytesIO()
    manifest_lines: list[str] = []
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for sample in samples:
            crop_path = f"crops/{sample.sample_id}.png"
            archive.writestr(crop_path, sample.crop_png)
            manifest_lines.append(
                json.dumps(
                    {
                        "sample_id": sample.sample_id,
                        "form_id": sample.form_id,
                        "field": sample.field,
                        "kind": sample.kind,
                        "label": sample.label,
                        "crop": crop_path,
                    },
                    ensure_ascii=False,
                )
            )
        archive.writestr("manifest.jsonl", "\n".join(manifest_lines) + ("\n" if manifest_lines else ""))
    await _audit(
        audit,
        request,
        admin,
        operation="export",
        detail={"exported": len(samples)},
    )
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="training-export.zip"',
            "Cache-Control": "no-store",
        },
    )


__all__ = [
    "CountResult",
    "ExportResult",
    "ReviewRequest",
    "TrainingSamplePage",
    "TrainingStats",
    "router",
]
