"""Extraction endpoints, stage tracking, scope and audit (§5 steps 3–7, D40)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import (
    get_audit,
    get_engine,
    get_extractions,
    get_forms,
    get_storage,
    get_users,
)
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction, Branch, StageState
from app.services.engine import EngineFailure, EngineInputError
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeExtractionEngine,
    FakeExtractionRepository,
    FakeFormRepository,
    FakeStorage,
    FakeUserRepository,
    make_admin,
    make_engine_result,
    make_form,
    make_user,
)

client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 2
FORM_ID = "FRM-2026-ABC123"
OTHER_FORM_ID = "FRM-2026-XYZ789"
BLOB_KEY = "forms/owner/a.png"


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


def extract(headers: dict[str, str], form_id: str = FORM_ID):
    return client.post(f"/api/forms/{form_id}/extract", headers=headers)


def read_extraction(headers: dict[str, str], form_id: str = FORM_ID):
    return client.get(f"/api/forms/{form_id}/extraction", headers=headers)


def extract_audits(audit: FakeAuditRepository) -> list[dict]:
    return [event for event in audit.events if event["action"] is AuditAction.EXTRACT]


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
    return FakeFormRepository(make_form(form_id=FORM_ID, object_key=BLOB_KEY))


@pytest.fixture
def storage(tmp_path) -> FakeStorage:
    store = FakeStorage(tmp_path / "forms")
    store.blobs[BLOB_KEY] = PNG
    return store


@pytest.fixture
def extractions() -> FakeExtractionRepository:
    return FakeExtractionRepository()


@pytest.fixture
def engine() -> FakeExtractionEngine:
    return FakeExtractionEngine()


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, forms, storage, extractions, engine, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_forms] = lambda: forms
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_extractions] = lambda: extractions
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def test_extraction_endpoints_require_authentication(engine) -> None:
    assert client.post(f"/api/forms/{FORM_ID}/extract").status_code == 401
    assert client.get(f"/api/forms/{FORM_ID}/extraction").status_code == 401
    assert engine.calls == 0


def test_owner_extracts_form_into_a_validated_draft(
    engine, extractions, forms, audit
) -> None:
    response = extract(clerk_headers())

    assert response.status_code == 201
    body = response.json()
    assert body["form_id"] == FORM_ID
    assert body["attempt"] == 1
    assert body["engine_version"] == "openflow-ai-0.6.0"
    assert body["template_version"] == "v1-provisional"
    assert "evidence" not in body
    fields = body["fields"]
    assert fields["full_name"] is None
    assert fields["nrc_number"] is None
    assert fields["address"] is None
    assert fields["branch"] == "Meiktila"
    assert fields["date_of_birth"] == "1990-05-04"
    assert fields["phone_number"] == "09771234567"
    assert fields["account_type"] == "Savings"
    assert fields["initial_deposit"] == 50000
    assert body["nrc_digits"] == {"township": "12", "serial": "123456"}
    assert body["confidence"]["phone_number"] == 0.9
    validation = body["validation"]
    assert validation["passed"] is False
    assert validation["missing_fields"] == ["full_name", "nrc_number", "address"]
    issue_codes = {issue["code"] for issue in validation["issues"]}
    assert issue_codes == {
        "human_entry_required",
        "nrc_letters_required",
    }
    assert all(issue["severity"] == "warning" for issue in validation["issues"])

    assert engine.calls == 1
    assert engine.images == [PNG]
    assert len(extractions.rows) == 1
    assert extractions.saved[0]["fields"].branch is Branch.MEIKTILA
    assert "evidence" not in extractions.saved[0]

    for stage in ("preprocess", "extract", "validate"):
        state, message = forms.stages[(FORM_ID, stage)]
        assert state is StageState.DONE
        assert message

    events = extract_audits(audit)
    assert len(events) == 1
    detail = events[0]["detail"]
    assert detail["result"] == "success"
    assert detail["attempt"] == 1
    assert detail["validation_passed"] is False
    assert detail["template_version"] == "v1-provisional"
    assert detail["engine_version"] == "openflow-ai-0.6.0"
    assert detail["issue_count"] == 3
    assert detail["missing_fields"] == ["full_name", "nrc_number", "address"]
    audit_text = str(detail)
    for secret in ("09771234567", "12/ABC(N)123456", "No. 12", "Aung Aung"):
        assert secret not in audit_text


def test_owner_reads_the_latest_extraction(engine, extractions) -> None:
    missing = read_extraction(clerk_headers())
    assert missing.status_code == 404
    assert missing.json()["detail"] == "No extraction yet for this form"

    extracted = extract(clerk_headers())
    extracted_id = extracted.json()["id"]

    latest = read_extraction(clerk_headers())
    assert latest.status_code == 200
    assert latest.json()["id"] == extracted_id
    assert latest.json()["attempt"] == 1
    assert latest.json()["fields"]["phone_number"] == "09771234567"

    engine.result = make_engine_result(
        fields={"phone_number": "09123456789"},
        confidence={"phone_number": 0.7},
    )
    second = extract(clerk_headers())
    assert second.status_code == 201
    assert second.json()["attempt"] == 2

    newest = read_extraction(clerk_headers())
    assert newest.status_code == 200
    assert newest.json()["attempt"] == 2
    assert newest.json()["fields"]["phone_number"] == "09123456789"
    assert [row.attempt for row in extractions.rows] == [1, 2]
    assert engine.calls == 2


def test_general_user_cannot_reach_another_users_form(engine, extractions, audit) -> None:
    forbidden = extract(other_headers())
    assert forbidden.status_code == 404
    assert forbidden.json()["detail"] == "Form not found"
    assert read_extraction(other_headers()).status_code == 404
    assert engine.calls == 0
    assert extractions.rows == []
    assert audit.events == []


def test_administrator_can_extract_any_form_with_the_uploaders_branch(
    engine, extractions, audit
) -> None:
    response = extract(admin_headers())

    assert response.status_code == 201
    assert response.json()["fields"]["branch"] == "Meiktila"
    assert read_extraction(admin_headers()).status_code == 200
    events = extract_audits(audit)
    assert events[0]["actor_role"].value == "admin"
    assert len(extractions.rows) == 1


def test_form_branch_on_the_row_is_used_for_admin_extraction(forms, engine) -> None:
    forms.documents[0]["branch"] = Branch.YANGON.value

    response = extract(admin_headers())

    assert response.status_code == 201
    assert response.json()["fields"]["branch"] == "Yangon"


def test_unknown_and_soft_deleted_forms_return_404(engine, audit) -> None:
    unknown = extract(clerk_headers(), form_id=OTHER_FORM_ID)
    assert unknown.status_code == 404

    deleted = client.delete(f"/api/forms/{FORM_ID}", headers=clerk_headers())
    assert deleted.status_code == 204
    assert extract(clerk_headers()).status_code == 404
    assert read_extraction(clerk_headers()).status_code == 404
    assert engine.calls == 0


def test_invalid_machine_reads_are_stored_with_validation_errors(
    engine, extractions
) -> None:
    minor_birth = (date.today() - timedelta(days=365 * 5)).isoformat()
    engine.result = make_engine_result(
        fields={
            "date_of_birth": minor_birth,
            "phone_number": "0977",
            "initial_deposit": 2_000_000_000,
        },
        warnings=[
            "page_frame_not_detected",
            "digit_count_out_of_range:phone_number",
        ],
    )

    response = extract(clerk_headers())

    assert response.status_code == 201
    body = response.json()
    assert body["fields"]["date_of_birth"] == minor_birth
    assert body["fields"]["phone_number"] == "0977"
    assert body["fields"]["initial_deposit"] == 2_000_000_000
    assert body["warnings"] == [
        "page_frame_not_detected",
        "digit_count_out_of_range:phone_number",
    ]
    assert body["validation"]["passed"] is False
    issues = {
        (issue["field"], issue["code"], issue["severity"])
        for issue in body["validation"]["issues"]
    }
    assert ("date_of_birth", "invalid_date_of_birth", "error") in issues
    assert ("phone_number", "invalid_phone_number", "error") in issues
    assert ("initial_deposit", "initial_deposit_out_of_range", "error") in issues
    assert ("phone_number", "digit_count_out_of_range", "warning") in issues
    assert (None, "page_frame_not_detected", "warning") in issues
    assert extractions.saved[0]["fields"].phone_number == "0977"


def test_decode_error_returns_422_and_marks_stages_failed(
    engine, extractions, forms, audit
) -> None:
    engine.error = EngineInputError(
        "The stored image could not be decoded by the extraction engine"
    )

    response = extract(clerk_headers())

    assert response.status_code == 422
    assert response.json()["detail"] == "The image could not be read as a bank form"
    assert "decoded" not in response.text
    assert extractions.rows == []
    for stage in ("preprocess", "extract"):
        assert forms.stages[(FORM_ID, stage)][0] is StageState.FAILED
    assert (FORM_ID, "validate") not in forms.stages
    events = extract_audits(audit)
    assert events[-1]["detail"] == {
        "result": "failed",
        "error_type": "EngineInputError",
    }


def test_engine_failure_returns_503_and_is_audited(
    engine, extractions, forms, audit
) -> None:
    engine.error = EngineFailure("Extraction engine failed (RuntimeError)")

    response = extract(clerk_headers())

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The extraction engine is temporarily unavailable; try again shortly"
    )
    assert "RuntimeError" not in response.text
    assert extractions.rows == []
    assert forms.stages[(FORM_ID, "preprocess")][0] is StageState.FAILED
    assert forms.stages[(FORM_ID, "extract")][0] is StageState.FAILED
    assert extract_audits(audit)[-1]["detail"]["error_type"] == "EngineFailure"


def test_unexpected_engine_exception_returns_500(engine, audit, forms) -> None:
    engine.error = RuntimeError("secret engine internals")

    response = extract(clerk_headers())

    assert response.status_code == 500
    assert "secret engine internals" not in response.json()["detail"]
    assert forms.stages[(FORM_ID, "extract")][0] is StageState.FAILED
    assert extract_audits(audit)[-1]["detail"] == {
        "result": "failed",
        "error_type": "ExtractionFailedError",
    }


def test_engine_contract_violation_returns_500_and_marks_extract_failed(
    engine, extractions, forms, audit
) -> None:
    engine.result = make_engine_result(fields={"full_name": "Aung Aung"})

    response = extract(clerk_headers())

    assert response.status_code == 500
    assert response.json()["detail"] == "Extraction failed"
    assert extractions.rows == []
    assert forms.stages[(FORM_ID, "preprocess")][0] is StageState.DONE
    assert forms.stages[(FORM_ID, "extract")][0] is StageState.FAILED
    assert (FORM_ID, "validate") not in forms.stages
    detail = extract_audits(audit)[-1]["detail"]
    assert detail == {"result": "failed", "error_type": "EngineContractError"}


def test_missing_stored_blob_returns_500_and_marks_stages_failed(
    storage, engine, forms, audit
) -> None:
    storage.blobs.clear()

    response = extract(clerk_headers())

    assert response.status_code == 500
    assert engine.calls == 0
    assert forms.stages[(FORM_ID, "preprocess")][0] is StageState.FAILED
    assert forms.stages[(FORM_ID, "extract")][0] is StageState.FAILED
    assert extract_audits(audit)[-1]["detail"]["error_type"] == "ExtractionFailedError"


def test_persistence_failure_returns_500_without_storing_a_draft(
    extractions, forms, audit
) -> None:
    extractions.error = RuntimeError("database unavailable")

    response = extract(clerk_headers())

    assert response.status_code == 500
    assert "database unavailable" not in response.json()["detail"]
    assert extractions.rows == []
    assert forms.stages[(FORM_ID, "validate")][0] is StageState.DONE
    assert extract_audits(audit)[-1]["detail"]["error_type"] == "ExtractionFailedError"


def test_verified_form_cannot_be_extracted_again(forms, engine, audit) -> None:
    forms.documents[0]["status"] = "approved"

    response = extract(clerk_headers())

    assert response.status_code == 409
    assert engine.calls == 0
    assert extract_audits(audit)[-1]["detail"]["result"] == "failed"
