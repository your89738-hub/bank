"""Human verification and approval (A5 step 8-9, D12, D13, D16)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import (
    get_audit,
    get_customers,
    get_engine,
    get_extractions,
    get_forms,
    get_storage,
    get_training_pool,
    get_users,
    get_verifications,
)
from app.core.security import create_access_token
from app.main import app
from app.models.customer import ExtractedFields, FieldConfidence
from app.models.enums import (
    AccountType,
    AuditAction,
    Branch,
    PipelineStage,
    StageState,
)
from app.models.extraction import NrcDigits, ValidationReport
from app.services.extractions import ExtractionRow
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeCustomerRepository,
    FakeExtractionEngine,
    FakeExtractionRepository,
    FakeFormRepository,
    FakeStorage,
    FakeUserRepository,
    FakeVerificationRepository,
    make_admin,
    make_form,
    make_training_pool,
    make_user,
)

client = TestClient(app)

FORM_ID = "FRM-2026-ABC123"
OTHER_FORM_ID = "FRM-2026-XYZ789"


def bearer(record) -> dict[str, str]:
    token = create_access_token(
        user_id=record.id, role=record.role.value, token_version=record.token_version
    ).token
    return {"Authorization": f"Bearer {token}"}


def clerk_headers() -> dict[str, str]:
    return bearer(make_user())


def other_headers() -> dict[str, str]:
    return bearer(
        make_user(
            user_id=OTHER_ID,
            email="other@example.com",
            full_name="Ko Ko",
            branch=Branch.YANGON,
        )
    )


def admin_headers() -> dict[str, str]:
    return bearer(make_admin(branch=Branch.MANDALAY))


def valid_fields(**overrides) -> dict:
    payload = {
        "full_name": "Aung Aung",
        "nrc_number": "12/ABC(N)123456",
        "date_of_birth": (date.today() - timedelta(days=365 * 30)).isoformat(),
        "phone_number": "09771234567",
        "address": "No. 12, Meiktila",
        "branch": "Meiktila",
        "account_type": "Savings",
        "initial_deposit": 50000,
    }
    payload.update(overrides)
    return payload


def approve(headers, fields=None, form_id=FORM_ID, note=None):
    body: dict = {"decision": "approve", "fields": fields or valid_fields()}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/forms/{form_id}/verification", json=body, headers=headers)


def reject(headers, form_id=FORM_ID, note=None):
    body: dict = {"decision": "reject"}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/forms/{form_id}/verification", json=body, headers=headers)


def make_extraction(*, form_id: str = FORM_ID, **field_overrides) -> ExtractionRow:
    fields = {
        "full_name": None,
        "nrc_number": None,
        "date_of_birth": "1990-05-04",
        "phone_number": "09770000000",
        "address": None,
        "branch": Branch.MEIKTILA,
        "account_type": AccountType.SAVINGS,
        "initial_deposit": 50000,
    }
    fields.update(field_overrides)
    return ExtractionRow(
        id="507f1f77bcf86cd799439031",
        form_id=form_id,
        fields=ExtractedFields(**fields),
        confidence=FieldConfidence(phone_number=0.7, account_type=0.96),
        nrc_digits=NrcDigits(township="12", serial="123456"),
        warnings=[],
        validation=ValidationReport(
            passed=False,
            issues=[],
            missing_fields=["full_name", "nrc_number", "address"],
        ),
        template_version="v1-provisional",
        engine_version="openflow-ai-0.7.0",
        attempt=1,
        image={},
        field_boxes={},
        timings_ms={},
        created_at=datetime.now(UTC),
    )


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(
        make_user(),
        make_admin(branch=Branch.MANDALAY),
        make_user(
            user_id=OTHER_ID,
            email="other@example.com",
            full_name="Ko Ko",
            branch=Branch.YANGON,
        ),
    )


@pytest.fixture
def forms() -> FakeFormRepository:
    return FakeFormRepository(make_form(form_id=FORM_ID))


@pytest.fixture
def customers() -> FakeCustomerRepository:
    return FakeCustomerRepository()


@pytest.fixture
def extractions() -> FakeExtractionRepository:
    return FakeExtractionRepository()


@pytest.fixture
def verifications() -> FakeVerificationRepository:
    return FakeVerificationRepository()


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture
def storage(tmp_path) -> FakeStorage:
    return FakeStorage(tmp_path / "forms")


@pytest.fixture
def engine() -> FakeExtractionEngine:
    return FakeExtractionEngine()


@pytest.fixture
def training_pool():
    return make_training_pool()


@pytest.fixture(autouse=True)
def overrides(
    users, forms, customers, extractions, verifications, audit, storage, engine, training_pool
):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_forms] = lambda: forms
    app.dependency_overrides[get_customers] = lambda: customers
    app.dependency_overrides[get_extractions] = lambda: extractions
    app.dependency_overrides[get_verifications] = lambda: verifications
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_training_pool] = lambda: training_pool
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def test_verification_requires_authentication() -> None:
    response = client.post(
        f"/api/forms/{FORM_ID}/verification",
        json={"decision": "approve", "fields": valid_fields()},
    )

    assert response.status_code == 401


def test_owner_approves_and_creates_the_customer_record(
    forms, customers, extractions, verifications, audit
) -> None:
    extractions.rows.append(make_extraction())

    response = approve(clerk_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "approve"
    assert body["form"]["status"] == "approved"
    assert body["customer"]["customer_id"].startswith("CUS-")
    assert body["customer"]["form_id"] == FORM_ID
    assert body["customer"]["masked"] is False
    assert body["customer"]["phone_number"] == "09771234567"
    assert body["customer"]["nrc_number"] == "12/ABC(N)123456"
    assert body["customer"]["status"] == "approved"
    assert body["verification"]["action"] == "approve"
    assert body["verification"]["customer_id"] == body["customer"]["customer_id"]
    assert body["attempt"] == 1

    assert forms.documents[0]["status"] == "approved"
    assert len(customers.documents) == 1
    assert len(verifications.rows) == 1
    assert forms.stages[(FORM_ID, PipelineStage.VERIFY.value)][0] is StageState.DONE
    assert forms.stages[(FORM_ID, PipelineStage.SAVE.value)][0] is StageState.DONE

    events = [e for e in audit.events if e["action"] is AuditAction.APPROVE]
    assert len(events) == 1
    detail = events[0]["detail"]
    assert detail["customer_id"] == body["customer"]["customer_id"]
    assert detail["changed_fields"]
    serialized = json.dumps(detail)
    assert "09771234567" not in serialized
    assert "12/ABC(N)123456" not in serialized
    assert "No. 12, Meiktila" not in serialized


def test_approval_records_only_the_fields_the_user_corrected(extractions) -> None:
    fields = valid_fields()
    extractions.rows.append(
        make_extraction(date_of_birth=fields["date_of_birth"])
    )

    body = approve(clerk_headers(), fields=fields).json()

    changes = {change["field"]: change for change in body["verification"]["changes"]}
    assert set(changes) == {"full_name", "nrc_number", "phone_number", "address"}
    assert changes["phone_number"]["previous"] == "09770000000"
    assert changes["phone_number"]["corrected"] == "09771234567"
    assert changes["full_name"]["previous"] is None
    assert changes["full_name"]["corrected"] == "Aung Aung"
    assert "branch" not in changes
    assert "date_of_birth" not in changes


def test_approval_without_extraction_is_allowed(forms, customers, verifications) -> None:
    response = approve(clerk_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["attempt"] is None
    assert len(body["verification"]["changes"]) == 8
    assert len(customers.documents) == 1
    assert forms.documents[0]["status"] == "approved"


def test_owner_rejects_without_creating_a_customer(forms, customers, verifications, audit) -> None:
    response = reject(clerk_headers(), note="Scan is unreadable")

    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "reject"
    assert body["customer"] is None
    assert body["form"]["status"] == "rejected"
    assert body["verification"]["action"] == "reject"
    assert body["verification"]["note"] == "Scan is unreadable"
    assert body["verification"]["changes"] == []

    assert forms.documents[0]["status"] == "rejected"
    assert customers.documents == []
    assert len(verifications.rows) == 1
    assert forms.stages[(FORM_ID, PipelineStage.VERIFY.value)][0] is StageState.DONE
    save_state, save_message = forms.stages[(FORM_ID, PipelineStage.SAVE.value)]
    assert save_state is StageState.DONE
    assert "skipped" in (save_message or "")
    assert audit.actions() == ["reject"]


def test_administrator_cannot_verify_another_users_form(
    forms, customers, verifications, audit
) -> None:
    response = approve(admin_headers())

    assert response.status_code == 403
    assert forms.documents[0]["status"] == "draft"
    assert customers.documents == []
    assert verifications.rows == []
    assert audit.events == []


def test_another_general_user_cannot_verify_the_form(
    forms, customers, verifications, audit
) -> None:
    response = approve(other_headers())

    assert response.status_code == 404
    assert forms.documents[0]["status"] == "draft"
    assert customers.documents == []
    assert verifications.rows == []
    assert audit.events == []


def test_unknown_form_is_not_found() -> None:
    response = approve(clerk_headers(), form_id=OTHER_FORM_ID)

    assert response.status_code == 404


def test_already_approved_form_cannot_be_approved_again(
    customers, extractions, verifications
) -> None:
    extractions.rows.append(make_extraction())
    assert approve(clerk_headers()).status_code == 200

    second = approve(clerk_headers(), fields=valid_fields(full_name="Other Name"))

    assert second.status_code == 409
    assert len(customers.documents) == 1
    assert len(verifications.rows) == 1
    assert customers.documents[0]["full_name"] == "Aung Aung"


def test_rejected_form_cannot_be_approved_later(customers) -> None:
    assert reject(clerk_headers()).status_code == 200

    response = approve(clerk_headers())

    assert response.status_code == 409
    assert customers.documents == []


def test_invalid_values_are_rejected_before_anything_is_saved(
    forms, customers, verifications, audit
) -> None:
    response = approve(clerk_headers(), fields=valid_fields(phone_number="12345"))

    assert response.status_code == 422
    assert forms.documents[0]["status"] == "draft"
    assert customers.documents == []
    assert verifications.rows == []
    assert audit.events == []


def test_approval_requires_the_fields() -> None:
    response = client.post(
        f"/api/forms/{FORM_ID}/verification",
        json={"decision": "approve"},
        headers=clerk_headers(),
    )

    assert response.status_code == 422


def test_branch_is_fixed_to_the_uploader(forms, customers, verifications) -> None:
    response = approve(clerk_headers(), fields=valid_fields(branch="Yangon"))

    assert response.status_code == 422
    assert forms.documents[0]["status"] == "draft"
    assert customers.documents == []
    assert verifications.rows == []


def test_failed_log_write_rolls_the_approval_back(
    forms, customers, verifications, audit
) -> None:
    verifications.error = RuntimeError("write failed")

    response = approve(clerk_headers())

    assert response.status_code == 500
    assert forms.documents[0]["status"] == "draft"
    assert customers.documents == []
    assert forms.stages[(FORM_ID, PipelineStage.VERIFY.value)][0] is StageState.FAILED
    failure_events = [e for e in audit.events if e["action"] is AuditAction.VERIFY]
    assert failure_events
    assert failure_events[0]["detail"]["result"] == "failed"


def test_verification_note_length_is_capped() -> None:
    response = reject(clerk_headers(), note="x" * 501)

    assert response.status_code == 422


# ------------------------------------------------------------ D50 training capture


def _seed_consented_capture(forms, storage, engine, *, consent: bool = True) -> None:
    forms.documents[0]["training_consent"] = consent
    storage.blobs[forms.documents[0]["object_key"]] = b"stored-scan-bytes"
    engine.capture_samples = [
        {
            "field": "full_name",
            "kind": "handwriting",
            "label": "Aung Aung",
            "crop_png": b"\x89PNG\r\n\x1a\ncrop",
        }
    ]


def test_approval_captures_training_samples_only_with_consent(
    forms, storage, engine, training_pool
) -> None:
    _seed_consented_capture(forms, storage, engine, consent=True)
    response = approve(clerk_headers(), fields=valid_fields(full_name="Daw Hla"))

    assert response.status_code == 200
    assert len(engine.capture_calls) == 1
    call = engine.capture_calls[0]
    assert call["image"] == b"stored-scan-bytes"
    assert call["fields"]["full_name"] == "Daw Hla"
    assert call["fields"]["branch"] == "Meiktila"
    stats = __import__("asyncio").run(training_pool.stats())
    assert stats["total"] == 1
    assert stats["pending"] == 1
    assert stats["by_kind"]["handwriting"] == 1
    stored = training_pool._collection.docs[0]  # type: ignore[attr-defined]
    assert "Aung Aung" not in stored["label_encrypted"]
    assert stored["crop_encrypted"].startswith("encb:v1:")


def test_approval_without_consent_does_not_capture(
    forms, storage, engine, training_pool
) -> None:
    _seed_consented_capture(forms, storage, engine, consent=False)
    response = approve(clerk_headers())

    assert response.status_code == 200
    assert engine.capture_calls == []
    assert __import__("asyncio").run(training_pool.stats())["total"] == 0


def test_rejection_never_captures_training_samples(
    forms, storage, engine, training_pool
) -> None:
    _seed_consented_capture(forms, storage, engine, consent=True)
    response = reject(clerk_headers(), note="unreadable")

    assert response.status_code == 200
    assert engine.capture_calls == []
    assert __import__("asyncio").run(training_pool.stats())["total"] == 0


def test_training_capture_failure_never_blocks_approval(
    forms, storage, engine, training_pool, customers
) -> None:
    _seed_consented_capture(forms, storage, engine, consent=True)
    engine.capture_error = RuntimeError("capture failed")
    response = approve(clerk_headers())

    assert response.status_code == 200
    assert response.json()["customer"]["customer_id"]
    assert len(customers.documents) == 1
    assert __import__("asyncio").run(training_pool.stats())["total"] == 0


def test_invalid_capture_candidate_never_blocks_approval(
    forms, storage, engine, training_pool
) -> None:
    _seed_consented_capture(forms, storage, engine, consent=True)
    engine.capture_samples = [
        {"field": "full_name", "kind": "handwriting", "label": "Aung", "crop_png": b"bad"}
    ]
    response = approve(clerk_headers())

    assert response.status_code == 200
    assert __import__("asyncio").run(training_pool.stats())["total"] == 0


def test_global_capture_kill_switch_skips_capture(
    forms, storage, engine, training_pool, monkeypatch
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "training_capture_enabled", False)
    _seed_consented_capture(forms, storage, engine, consent=True)
    response = approve(clerk_headers())

    assert response.status_code == 200
    assert engine.capture_calls == []
    assert __import__("asyncio").run(training_pool.stats())["total"] == 0
