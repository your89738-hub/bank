"""Form uploads and their stored images (§5 step 1, §6 `bank_forms`, D38).

The upload takes the raw request body instead of a multipart part: `python-multipart` is
not part of the stack (§7) and a single image per request needs no envelope. The filename
travels as `?filename=...`; the content type is sniffed from the bytes.

`POST /api/forms` is the only write. A General User gets their own uploads in the list, an
administrator gets every upload; the same scope guards the image and the soft delete.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from app.api.deps import get_audit, get_forms, get_storage, get_users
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
from app.services.forms import FormRepository, FormRow, new_form_id
from app.services.users import UserRepository

router = APIRouter(prefix="/forms", tags=["forms"])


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


@router.get("/{form_id}/file")
async def read_form_file(
    form_id: str,
    user: CurrentUser,
    forms: Annotated[FormRepository, Depends(get_forms)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> StreamingResponse:
    """The original scan, for the detail view that shows it beside the values (D14)."""
    file = await forms.get_file(user, form_id)
    if file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Form not found"
        )
    return StreamingResponse(
        storage.stream(file.key),
        media_type=file.content_type,
        headers={
            "Content-Length": str(file.size_bytes),
            "Content-Disposition": _disposition(file.filename),
            "Cache-Control": "private, max-age=60",
        },
    )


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
