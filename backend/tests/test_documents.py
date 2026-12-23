"""Document shapes for the collections of §6. No database needed."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.models.customer import FieldConfidence
from app.models.documents import (
    AuditLog,
    BankForm,
    Customer,
    ExtractedData,
    Notification,
    ProcessingStatus,
    RpaLog,
    StoredFormPage,
    TrainingSample,
    User,
    VerificationLog,
)
from app.models.enums import (
    AccountType,
    AuditAction,
    Branch,
    PipelineStage,
    RpaStatus,
    StageState,
    TrainingSampleStatus,
    UserRole,
)

OWNER_ID = "507f1f77bcf86cd799439011"
FORM_ID = "form_2026_0001"
CUSTOMER_ID = "cust_2026_0001"
SHA256 = "a" * 64


def eight_fields() -> dict[str, object]:
    return {
        "full_name": "Aung Aung",
        "nrc_number": "12/ABC(N)123456",
        "date_of_birth": date.today() - timedelta(days=365 * 30),
        "phone_number": "09771234567",
        "address": "No. 12, Meiktila",
        "branch": Branch.MEIKTILA,
        "account_type": AccountType.SAVINGS,
        "initial_deposit": 50_000,
    }


def customer_payload() -> dict[str, object]:
    return eight_fields() | {
        "customer_id": CUSTOMER_ID,
        "form_id": FORM_ID,
        "created_by": OWNER_ID,
    }


def test_customer_carries_core_fields_plus_metadata() -> None:
    customer = Customer(**customer_payload())

    assert customer.status.value == "approved"
    assert customer.deleted_at is None
    assert customer.created_at.tzinfo is not None


def test_customer_requires_every_field() -> None:
    payload = customer_payload()
    payload.pop("nrc_number")

    with pytest.raises(ValidationError):
        Customer(**payload)


def test_soft_delete_is_a_timestamp() -> None:
    customer = Customer(**customer_payload())
    deleted = customer.model_copy(update={"deleted_at": customer.created_at})

    assert deleted.deleted_at is not None


def test_user_role_is_the_admin_bit() -> None:
    user = User(
        email="admin@example.com",
        password_hash="x",
        full_name="Admin",
        role=UserRole.ADMIN,
        branch=Branch.YANGON,
    )

    assert user.role is UserRole.ADMIN
    assert user.is_active is True


def test_user_email_is_validated() -> None:
    with pytest.raises(ValidationError):
        User(email="not-an-email", password_hash="x", full_name="Admin")


def test_bank_form_requires_a_checksum_and_storage_reference() -> None:
    form = BankForm(
        form_id=FORM_ID,
        owner_id=OWNER_ID,
        branch=Branch.MANDALAY,
        original_filename="scan.png",
        content_type="image/png",
        size_bytes=2048,
        sha256=SHA256,
        bucket="forms",
        object_key="2026/12/scan.png",
    )

    assert form.status.value == "draft"


def test_bank_form_rejects_short_checksum() -> None:
    with pytest.raises(ValidationError):
        BankForm(
            form_id=FORM_ID,
            owner_id=OWNER_ID,
            branch=Branch.MANDALAY,
            original_filename="scan.png",
            content_type="image/png",
            size_bytes=2048,
            sha256="abc",
            bucket="forms",
            object_key="k",
        )


def test_extracted_data_holds_fields_and_confidence() -> None:
    extracted = ExtractedData(
        form_id=FORM_ID,
        fields=eight_fields(),
        confidence=FieldConfidence(account_type=0.98),
        template_version="v1",
        engine_version="0.1.0",
    )

    assert extracted.fields.branch is Branch.MEIKTILA
    assert extracted.confidence.full_name is None
    assert extracted.confidence.account_type == 0.98


def test_confidence_above_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        FieldConfidence(account_type=1.5)


def test_verification_log_records_corrections() -> None:
    log = VerificationLog(
        form_id=FORM_ID,
        actor_id=OWNER_ID,
        action="correct",
        changes=[{"field": "phone_number", "previous": "09770000000", "corrected": "09771234567"}],
    )

    assert log.changes[0].field == "phone_number"


def test_processing_status_tracks_stage_and_state() -> None:
    status = ProcessingStatus(form_id=FORM_ID, stage=PipelineStage.EXTRACT)

    assert status.state is StageState.PENDING


def test_rpa_log_defaults_to_queued() -> None:
    log = RpaLog(customer_id=CUSTOMER_ID, form_id=FORM_ID)

    assert log.status is RpaStatus.QUEUED
    assert log.attempt == 1


def test_audit_log_records_action_and_entity() -> None:
    log = AuditLog(
        actor_id=OWNER_ID,
        actor_role=UserRole.USER,
        action=AuditAction.APPROVE,
        entity="customers",
        entity_id=CUSTOMER_ID,
    )

    assert log.action is AuditAction.APPROVE
    assert log.detail == {}


def test_notification_is_user_scoped() -> None:
    note = Notification(user_id=OWNER_ID, kind="info", title="Welcome")

    assert note.read_at is None


def test_bank_form_consent_defaults_false_and_training_sample_shape() -> None:
    form = BankForm(
        form_id="FRM-2026-ABC123",
        owner_id=OWNER_ID,
        branch=Branch.MEIKTILA,
        original_filename="scan.png",
        content_type="image/png",
        size_bytes=1024,
        sha256=SHA256,
        bucket="bucket",
        object_key="key",
    )
    assert form.training_consent is False
    sample = TrainingSample(
        sample_id="SMP-1234567890ABCDEF",
        form_id="FRM-2026-ABC123",
        owner_id=OWNER_ID,
        field="full_name",
        kind="handwriting",
        label_encrypted="encb:v1:x:y",
        crop_encrypted="encb:v1:x:y",
        crop_size_bytes=10,
        status=TrainingSampleStatus.PENDING,
        expires_at=datetime.now(UTC) + timedelta(days=180),
    )
    assert sample.status is TrainingSampleStatus.PENDING


def test_bank_form_can_carry_reference_pages() -> None:
    form = BankForm(
        form_id="FRM-2026-ABC123",
        owner_id=OWNER_ID,
        branch=Branch.MEIKTILA,
        original_filename="page-01.png",
        content_type="image/png",
        size_bytes=1024,
        sha256=SHA256,
        bucket="bucket",
        object_key="forms/owner/page-01.png",
        pages=[
            StoredFormPage(
                original_filename="page-04.png",
                content_type="image/png",
                size_bytes=2048,
                sha256="b" * 64,
                object_key="forms/owner/page-04.png",
            )
        ],
    )
    assert form.pages[0].original_filename == "page-04.png"
    assert form.pages[0].object_key == "forms/owner/page-04.png"
