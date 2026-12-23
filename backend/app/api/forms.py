"""Form uploads, stored images and Phase 7 extraction (§5 steps 1–7, D38, D40).

The upload takes the raw request body instead of a multipart part: `python-multipart` is
not part of the stack (§7) and a single image per request needs no envelope. The filename
travels as `?filename=...`; the content type is sniffed from the bytes.

`POST /api/forms` stores the scan; `POST /api/forms/{form_id}/extract` runs the local
engine, validation and draft persistence synchronously (the stack has no Celery/Redis
worker, D40) and `GET /api/forms/{form_id}/extraction` returns the latest attempt. A
General User only reaches their own uploads; an administrator reaches every upload.
"""

from __future__ import annotations

import asyncio
from typing import Annotated
from urllib.parse import quote
from weakref import WeakKeyDictionary

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from app.api.deps import (
    get_audit,
    get_engine,
    get_extractions,
    get_forms,
    get_storage,
    get_training_pool,
    get_users,
)
from app.core.config import settings
from app.core.permissions import CurrentUser
from app.core.storage import (
    MAX_UPLOAD_BYTES,
    EmptyUpload,
    StagedFile,
    StorageBackend,
    UploadTooLarge,
    sniff_image,
    storage_key,
)
from app.models.enums import AuditAction, Branch, RecordStatus
from app.services.audit import AuditRepository
from app.services.engine import (
    EngineContractError,
    EngineFailure,
    EngineInputError,
    ExtractionEngine,
)
from app.services.extraction import (
    ExtractionFailedError,
    ExtractionService,
    FormAlreadyVerifiedError,
    FormNotFoundError,
)
from app.services.extractions import ExtractionRepository, ExtractionRow
from app.services.forms import (
    MAX_FORM_PAGES,
    FormFile,
    FormRepository,
    FormRow,
    new_form_id,
)
from app.services.training_pool import TrainingPoolRepository
from app.services.users import UserRepository

router = APIRouter(prefix="/forms", tags=["forms"])

# One semaphore per running event loop, so tests and alternate servers stay isolated while
# concurrent extraction requests share the configured concurrency cap (D45).
_extraction_semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


def _extraction_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    semaphore = _extraction_semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(max(1, settings.extraction_max_concurrency))
        _extraction_semaphores[loop] = semaphore
    return semaphore


class FormPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[FormRow]
    total: int
    page: int
    limit: int
    pages: int


def _pages(total: int, limit: int) -> int:
    return 0 if total == 0 else (total + limit - 1) // limit


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


def _disposition(filename: str) -> str:
    """`inline` so the browser can preview; ASCII fallback plus the real UTF-8 name."""
    fallback = filename.encode("ascii", "ignore").decode().strip() or "form-image"
    return f"inline; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"


def safe_name(filename: str) -> str:
    """Keep a display name only: no path separators, no control characters."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(char for char in name if char.isprintable()).strip()
    return cleaned[:255] or "scan"


async def _with_owner_names(
    rows: list[FormRow], users: UserRepository
) -> list[FormRow]:
    names = await users.names_for({row.owner_id for row in rows})
    return [row.model_copy(update={"owner_name": names.get(row.owner_id)}) for row in rows]


@router.post("", response_model=FormRow, status_code=status.HTTP_201_CREATED)
async def upload_form(
    request: Request,
    response: Response,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
    users: Annotated[UserRepository, Depends(get_users)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    training_consent: Annotated[bool, Query()] = False,
) -> FormRow:
    """Store one scanned page. The branch comes from the uploader's profile (D13)."""
    if user.branch is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your account has no branch assigned; an administrator must set one",
        )

    staged: StagedFile | None = None
    try:
        staged = await storage.stage(request.stream(), max_bytes=MAX_UPLOAD_BYTES)
        kind = sniff_image(staged.head)
        if kind is None:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Only PNG, JPEG, TIFF or WebP images are accepted",
            )
        content_type, suffix = kind
        display_name = safe_name(filename)

        existing = await forms.find_duplicate(user.id, staged.sha256)
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            await _audit_upload(
                audit, request, user, existing.form_id, staged.sha256, staged.size, True
            )
            duplicate_row = existing.model_copy(update={"duplicate": True})
            return (await _with_owner_names([duplicate_row], users))[0]

        form_id = new_form_id()
        key = storage_key(user.id, staged.sha256, suffix)
        blob = await storage.commit(staged, key)
        row, duplicate = await forms.create(
            viewer=user,
            branch=user.branch,
            form_id=form_id,
            original_filename=display_name,
            content_type=content_type,
            size_bytes=blob.size_bytes,
            sha256=blob.sha256,
            bucket=storage.bucket,
            object_key=blob.key,
            training_consent=training_consent,
        )
        if duplicate:
            response.status_code = status.HTTP_200_OK
        else:
            await forms.mark_received(form_id)
        await _audit_upload(
            audit, request, user, row.form_id, staged.sha256, staged.size, duplicate
        )
        return (await _with_owner_names([row], users))[0]
    except UploadTooLarge as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The image is larger than {error.limit // (1024 * 1024)} MB",
        ) from error
    except EmptyUpload as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty"
        ) from error
    finally:
        if staged is not None:
            await storage.discard(staged)


async def _audit_upload(
    audit: AuditRepository,
    request: Request,
    user: CurrentUser,
    form_id: str,
    sha256: str,
    size: int,
    duplicate: bool,
) -> None:
    await audit.record(
        action=AuditAction.UPLOAD,
        entity="bank_forms",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=form_id,
        detail={
            "sha256": sha256,
            "size_bytes": size,
            "duplicate": duplicate,
        },
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


@router.post(
    "/{form_id}/pages",
    response_model=FormRow,
    status_code=status.HTTP_201_CREATED,
)
async def append_form_page(
    form_id: str,
    request: Request,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
    users: Annotated[UserRepository, Depends(get_users)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
) -> FormRow:
    """Attach one more scan of the same form (page 04 after page 01, D55)."""
    row = await forms.get_row(user, form_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    if row.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the uploader can add pages to this form",
        )
    if row.status is not RecordStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Form has already been verified",
        )
    if row.page_count >= MAX_FORM_PAGES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A form can have at most {MAX_FORM_PAGES} pages",
        )

    staged: StagedFile | None = None
    try:
        staged = await storage.stage(request.stream(), max_bytes=MAX_UPLOAD_BYTES)
        kind = sniff_image(staged.head)
        if kind is None:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Only PNG, JPEG, TIFF or WebP images are accepted",
            )
        content_type, suffix = kind
        display_name = safe_name(filename)
        if await forms.page_has_sha(form_id, staged.sha256):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This page is already part of the form",
            )
        key = storage_key(user.id, staged.sha256, suffix)
        blob = await storage.commit(staged, key)
        updated = await forms.append_page(
            viewer=user,
            form_id=form_id,
            original_filename=display_name,
            content_type=content_type,
            size_bytes=blob.size_bytes,
            sha256=blob.sha256,
            object_key=blob.key,
        )
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The form is closed or already has the maximum number of pages",
            )
        await audit.record(
            action=AuditAction.UPLOAD,
            entity="bank_forms",
            actor_id=user.id,
            actor_role=user.role,
            entity_id=form_id,
            detail={
                "operation": "append_page",
                "page_index": updated.page_count - 1,
                "page_count": updated.page_count,
                "sha256": staged.sha256,
                "size_bytes": staged.size,
            },
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        return (await _with_owner_names([updated], users))[0]
    except UploadTooLarge as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The image is larger than {error.limit // (1024 * 1024)} MB",
        ) from error
    except EmptyUpload as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty"
        ) from error
    finally:
        if staged is not None:
            await storage.discard(staged)


@router.get("", response_model=FormPage)
async def list_forms(
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    users: Annotated[UserRepository, Depends(get_users)],
    search: Annotated[str | None, Query(max_length=60)] = None,
    branch: Branch | None = None,
    record_status: Annotated[RecordStatus | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> FormPage:
    rows, total = await forms.list_rows(
        user,
        search=search,
        branch=branch,
        status=record_status,
        page=page,
        limit=limit,
    )
    return FormPage(
        items=await _with_owner_names(rows, users),
        total=total,
        page=page,
        limit=limit,
        pages=_pages(total, limit),
    )


async def _stream_form_file(file: FormFile, storage: StorageBackend) -> StreamingResponse:
    if not await storage.exists(file.key):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The uploaded scan file is no longer available",
        )
    return StreamingResponse(
        storage.stream(file.key),
        media_type=file.content_type,
        headers={
            "Content-Length": str(file.size_bytes),
            "Content-Disposition": _disposition(file.filename),
            # Scans contain customer PII; never let a shared or browser cache keep them.
            "Cache-Control": "no-store",
        },
    )


@router.get("/{form_id}/file")
async def read_form_file(
    form_id: str,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> StreamingResponse:
    """The primary scan (page 01), for the detail view beside the values (D14)."""
    file = await forms.get_file(user, form_id)
    if file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    return await _stream_form_file(file, storage)


@router.get("/{form_id}/pages/{page_index}/file")
async def read_form_page_file(
    form_id: str,
    page_index: Annotated[int, Path(ge=0)],
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> StreamingResponse:
    """One page by index: 0 is the primary scan, 1+ are attached reference pages (D55)."""
    file = await forms.get_page_file(user, form_id, page_index)
    if file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form page not found"
        )
    return await _stream_form_file(file, storage)


async def _audit_extract(
    audit: AuditRepository,
    request: Request,
    user: CurrentUser,
    form_id: str,
    detail: dict,
) -> None:
    await audit.record(
        action=AuditAction.EXTRACT,
        entity="bank_forms",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=form_id,
        detail=detail,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


@router.post(
    "/{form_id}/extract",
    response_model=ExtractionRow,
    status_code=status.HTTP_201_CREATED,
)
async def extract_form_fields(
    form_id: str,
    request: Request,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    extractions: Annotated[ExtractionRepository, Depends(get_extractions)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
    engine: Annotated[ExtractionEngine, Depends(get_engine)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> ExtractionRow:
    """Run §5 steps 3–7 and append one draft attempt. Never approves or starts RPA."""
    service = ExtractionService(forms, extractions, storage, engine)
    try:
        async with _extraction_semaphore():
            row = await service.run(user, form_id)
    except FormNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        ) from error
    except FormAlreadyVerifiedError as error:
        await _audit_extract(
            audit,
            request,
            user,
            form_id,
            {"result": "failed", "error_type": type(error).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Form has already been verified",
        ) from error
    except EngineInputError as error:
        await _audit_extract(
            audit,
            request,
            user,
            form_id,
            {"result": "failed", "error_type": type(error).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The image could not be read as a bank form",
        ) from error
    except EngineFailure as error:
        await _audit_extract(
            audit,
            request,
            user,
            form_id,
            {"result": "failed", "error_type": type(error).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The extraction engine is temporarily unavailable; try again shortly",
        ) from error
    except (EngineContractError, ExtractionFailedError) as error:
        await _audit_extract(
            audit,
            request,
            user,
            form_id,
            {"result": "failed", "error_type": type(error).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Extraction failed",
        ) from error

    await _audit_extract(
        audit,
        request,
        user,
        form_id,
        {
            "result": "success",
            "attempt": row.attempt,
            "template_version": row.template_version,
            "engine_version": row.engine_version,
            "validation_passed": row.validation.passed,
            "issue_count": len(row.validation.issues),
            "missing_fields": list(row.validation.missing_fields),
        },
    )
    return row


@router.get("/{form_id}/extraction", response_model=ExtractionRow)
async def read_form_extraction(
    form_id: str,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    extractions: Annotated[ExtractionRepository, Depends(get_extractions)],
) -> ExtractionRow:
    """Latest extraction draft for a form inside the viewer's scope."""
    form = await forms.get_row(user, form_id)
    if form is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    extraction = await extractions.latest(form_id)
    if extraction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No extraction yet for this form",
        )
    return extraction


@router.get("/{form_id}", response_model=FormRow)
async def read_form(
    form_id: str,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    users: Annotated[UserRepository, Depends(get_users)],
) -> FormRow:
    row = await forms.get_row(user, form_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    return (await _with_owner_names([row], users))[0]


class TrainingConsentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    form_id: str
    training_consent: bool
    erased_samples: int


@router.delete("/{form_id}/training-consent", response_model=TrainingConsentResult)
async def withdraw_training_consent(
    form_id: str,
    request: Request,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    pool: Annotated[TrainingPoolRepository, Depends(get_training_pool)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> TrainingConsentResult:
    """Owner withdraws D50 consent; every stored sample for this form is hard-deleted."""
    row = await forms.get_row(user, form_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    if row.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the uploader can withdraw training consent",
        )
    changed = await forms.withdraw_training_consent(user, form_id)
    if not changed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    erased = await pool.withdraw_for_form(user.id, form_id)
    await audit.record(
        action=AuditAction.TRAINING,
        entity="bank_forms",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=form_id,
        detail={
            "operation": "withdraw_consent",
            "training_consent": False,
            "erased_samples": erased,
        },
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return TrainingConsentResult(
        form_id=form_id, training_consent=False, erased_samples=erased
    )


@router.delete("/{form_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_form(
    form_id: str,
    request: Request,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
) -> Response:
    """Soft delete only: the row and the stored image stay for the audit trail (§4.3)."""
    deleted = await forms.soft_delete(user, form_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    await audit.record(
        action=AuditAction.DELETE,
        entity="bank_forms",
        actor_id=user.id,
        actor_role=user.role,
        entity_id=form_id,
        detail={"operation": "soft_delete", "blob_retained": True},
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
