"""Document shapes for the ten collections of §6.

Naming rules (D31):

- `_id` stays MongoDB's `ObjectId`; every business object also carries an explicit
  string identifier (`customer_id`, `form_id`) so references survive export and RPA.
- Every document carries `created_at`, `updated_at` and `deleted_at`. Records are only
  ever soft-deleted (§4.3): `deleted_at` is set, the document stays.
- Sensitive values are stored as written; field-level encryption is applied in Phase 3
  before any real customer data exists (D32).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.customer import CustomerFields, ExtractedFields, FieldConfidence
from app.models.enums import (
    AuditAction,
    Branch,
    PipelineStage,
    RecordStatus,
    RpaStatus,
    StageState,
    TrainingSampleStatus,
    UserRole,
)
from app.models.extraction import NrcDigits, ValidationReport

ObjectIdStr = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$")]
BusinessId = Annotated[str, Field(min_length=8, max_length=64)]


def utcnow() -> datetime:
    return datetime.now(UTC)


class DocumentMeta(BaseModel):
    """Fields every collection shares."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    deleted_at: datetime | None = None


# --- users and roles ---------------------------------------------------------------


class User(DocumentMeta):
    """A system account. The admin bit lives in `role` (D22)."""

    email: EmailStr
    password_hash: str
    full_name: str = Field(min_length=1, max_length=120)
    role: UserRole = UserRole.USER
    branch: Branch | None = None
    is_active: bool = True


class Role(DocumentMeta):
    """Permission bundle. Reserved for future use — not the admin bit (D22)."""

    name: str = Field(min_length=1, max_length=60)
    permissions: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=250)


# --- form intake -------------------------------------------------------------------


class StoredFormPage(BaseModel):
    """One attached reference page (index 1+; the primary page is on `BankForm`)."""

    model_config = ConfigDict(extra="forbid")

    original_filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(pattern=r"^(image/(png|jpeg|tiff|webp)|application/pdf)$")
    size_bytes: int = Field(gt=0, le=25 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    object_key: str = Field(min_length=1, max_length=512)
    created_at: datetime = Field(default_factory=utcnow)


class BankForm(DocumentMeta):
    """Uploaded form plus its storage references (�5 step 1, D55).

    The images live in MinIO/S3; only references and checksums are stored here. The
    top-level fields describe the primary page (page 01); `pages` holds the extra
    reference pages of the same form (page 04), capped by the API.
    """

    form_id: BusinessId
    owner_id: ObjectIdStr
    branch: Branch
    original_filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(pattern=r"^(image/(png|jpeg|tiff|webp)|application/pdf)$")
    size_bytes: int = Field(gt=0, le=25 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    bucket: str = Field(min_length=1, max_length=63)
    object_key: str = Field(min_length=1, max_length=512)
    status: RecordStatus = RecordStatus.DRAFT
    # D50: explicit opt-in on upload; default false for legacy rows.
    training_consent: bool = False
    # D55: additional pages of the same form, primary page first at the API level.
    pages: list[StoredFormPage] = Field(default_factory=list)


class ExtractedData(DocumentMeta):
    """Machine output for one form (§5 steps 5–7).

    `fields` holds the 45 M CB keys (D10, extended by D48) while the draft is still
    partial; free-text fields hold the user's entry after step 8 (D18). `nrc_digits`
    keeps the recognised digit groups separately because `nrc_number` waits for the
    user's letters on the provisional template (D39/D48).
    """

    form_id: BusinessId
    fields: ExtractedFields
    confidence: FieldConfidence = Field(default_factory=FieldConfidence)
    template_version: str = Field(min_length=1, max_length=32)
    engine_version: str = Field(min_length=1, max_length=64)
    attempt: int = Field(default=1, ge=1)
    nrc_digits: NrcDigits = Field(default_factory=NrcDigits)
    warnings: list[str] = Field(default_factory=list)
    validation: ValidationReport = Field(default_factory=ValidationReport)
    image: dict[str, Any] = Field(default_factory=dict)
    field_boxes: dict[str, Any] = Field(default_factory=dict)
    timings_ms: dict[str, float] = Field(default_factory=dict)


# --- review and approval -----------------------------------------------------------


class FieldChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    previous: Any = None
    corrected: Any = None


class VerificationLog(DocumentMeta):
    """One human decision at §5 step 8. Corrections are stored field by field."""

    form_id: BusinessId
    customer_id: BusinessId | None = None
    actor_id: ObjectIdStr
    action: str = Field(pattern=r"^(submit|approve|reject|correct)$")
    changes: list[FieldChange] = Field(default_factory=list)
    note: str | None = Field(default=None, max_length=500)


class Customer(CustomerFields, DocumentMeta):
    """The approved record (§5 step 9). The 45 M CB fields plus metadata (D10, D48)."""

    customer_id: BusinessId
    form_id: BusinessId
    created_by: ObjectIdStr
    status: RecordStatus = RecordStatus.APPROVED


class ProcessingStatus(DocumentMeta):
    """Per-job pipeline state, one document per form and stage (§5 steps 2–10)."""

    form_id: BusinessId
    stage: PipelineStage
    state: StageState = StageState.PENDING
    message: str | None = Field(default=None, max_length=500)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RpaLog(DocumentMeta):
    """RPA execution result (§5 step 10). Approved records only (§8)."""

    customer_id: BusinessId
    form_id: BusinessId
    # Denormalised from the approved customer so a General User can see only their own
    # RPA attempts without decrypting customer records (D11, D42). Optional for documents
    # written before Phase 9.
    owner_id: ObjectIdStr | None = None
    status: RpaStatus = RpaStatus.QUEUED
    attempt: int = Field(default=1, ge=1)
    message: str | None = Field(default=None, max_length=1000)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class TrainingSample(DocumentMeta):
    """One consent-gated, encrypted training sample (D50).

    This is the explicit hard-delete exception to D31: owner withdrawal, retention
    expiry and admin erasure remove the row instead of setting `deleted_at`. Labels and
    crop bytes are encrypted with type/field-bound AAD; metadata stays queryable.
    """

    sample_id: BusinessId
    form_id: BusinessId
    owner_id: ObjectIdStr
    field: str = Field(min_length=1, max_length=80)
    kind: str = Field(pattern=r"^(digit|checkbox|handwriting)$")
    label_encrypted: str = Field(min_length=1)
    crop_encrypted: str = Field(min_length=1)
    crop_size_bytes: int = Field(gt=0)
    status: TrainingSampleStatus = TrainingSampleStatus.PENDING
    reviewer_id: ObjectIdStr | None = None
    reviewed_at: datetime | None = None
    expires_at: datetime


# --- accountability and messaging --------------------------------------------------


class AuditLog(DocumentMeta):
    """Important user actions (§4.3, §8), read by the admin (§4.2). Append-only."""

    actor_id: ObjectIdStr | None = None
    actor_role: UserRole | None = None
    action: AuditAction
    entity: str = Field(min_length=1, max_length=40)
    entity_id: str | None = Field(default=None, max_length=64)
    detail: dict[str, Any] = Field(default_factory=dict)
    ip_address: str | None = Field(default=None, max_length=45)
    user_agent: str | None = Field(default=None, max_length=250)


class Notification(DocumentMeta):
    """System notice. The event list is undefined, so this stays unused until it exists (D15)."""

    user_id: ObjectIdStr
    kind: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=120)
    body: str | None = Field(default=None, max_length=500)
    read_at: datetime | None = None


__all__ = [
    "AuditLog",
    "BankForm",
    "Customer",
    "CustomerFields",
    "DocumentMeta",
    "ExtractedData",
    "ExtractedFields",
    "FieldChange",
    "FieldConfidence",
    "Notification",
    "ProcessingStatus",
    "Role",
    "RpaLog",
    "TrainingSample",
    "User",
    "VerificationLog",
    "utcnow",
]
