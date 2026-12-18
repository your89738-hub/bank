"""Full backend API journey against in-memory fakes (no Atlas, Docker or network).

The flow is the one a branch operator performs: sign in, upload a scan, extract a
draft, verify and approve it, read the saved customer, check the dashboard, then let
an administrator read the audited report, export it and review the trail. The last
step signs the operator out and proves the old token is rejected.
"""

from __future__ import annotations

from datetime import UTC, datetime, time

import pytest
from fastapi.testclient import TestClient

from app.api.deps import (
    get_audit,
    get_customers,
    get_engine,
    get_extractions,
    get_forms,
    get_reports,
    get_storage,
    get_training_pool,
    get_users,
    get_verifications,
)
from app.main import app
from app.models.enums import AuditAction, Branch
from app.services.dashboard import LOCAL_TZ
from app.services.report_repository import UserLabel
from tests.fakes import (
    OWNER_ID,
    PASSWORD,
    FakeAuditRepository,
    FakeCustomerRepository,
    FakeExtractionEngine,
    FakeExtractionRepository,
    FakeFormRepository,
    FakeReportRepository,
    FakeStorage,
    FakeUserRepository,
    FakeVerificationRepository,
    make_admin,
    make_training_pool,
    make_user,
)

client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 2


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(make_user(), make_admin())


@pytest.fixture
def forms() -> FakeFormRepository:
    return FakeFormRepository()


@pytest.fixture
def storage(tmp_path) -> FakeStorage:
    return FakeStorage(tmp_path / "forms")


@pytest.fixture
def extractions() -> FakeExtractionRepository:
    return FakeExtractionRepository()


@pytest.fixture
def engine() -> FakeExtractionEngine:
    return FakeExtractionEngine()


@pytest.fixture
def customers() -> FakeCustomerRepository:
    return FakeCustomerRepository()


@pytest.fixture
def verifications() -> FakeVerificationRepository:
    return FakeVerificationRepository()


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture
def reports() -> FakeReportRepository:
    return FakeReportRepository()


@pytest.fixture(autouse=True)
def overrides(
    users,
    forms,
    storage,
    extractions,
    engine,
    customers,
    verifications,
    audit,
    reports,
):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_forms] = lambda: forms
    app.dependency_overrides[get_storage] = lambda: storage
    pool = make_training_pool()
    app.dependency_overrides[get_training_pool] = lambda: pool
    app.dependency_overrides[get_extractions] = lambda: extractions
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_customers] = lambda: customers
    app.dependency_overrides[get_verifications] = lambda: verifications
    app.dependency_overrides[get_audit] = lambda: audit
    app.dependency_overrides[get_reports] = lambda: reports
    yield
    app.dependency_overrides.clear()


def _sign_in(email: str) -> tuple[dict[str, str], dict]:
    response = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]


def _seed_daily_report(reports: FakeReportRepository, *, when: datetime, clerk) -> None:
    branch = Branch.MEIKTILA.value
    reports.forms = [{"created_at": when, "branch": branch}]
    reports.extractions = [{"created_at": when}]
    reports.customers = [{"created_at": when, "branch": branch}]
    reports.verifications = [{"created_at": when, "action": "approve"}]
    reports.audit_rows = [
        {"created_at": when, "actor_id": OWNER_ID, "action": AuditAction.LOGIN.value},
        {"created_at": when, "actor_id": OWNER_ID, "action": AuditAction.UPLOAD.value},
    ]
    reports.labels = [
        UserLabel(
            id=clerk["id"],
            email=clerk["email"],
            full_name=clerk["full_name"],
            role=clerk["role"],
            branch=clerk["branch"],
            is_active=True,
        )
    ]


def test_operator_journey_from_sign_in_to_audited_export(
    forms,
    extractions,
    engine,
    customers,
    verifications,
    audit,
    reports,
) -> None:
    owner, clerk = _sign_in("clerk@example.com")
    assert clerk["role"] == "user"
    assert clerk["email"] == "clerk@example.com"

    me = client.get("/api/auth/me", headers=owner)
    assert me.status_code == 200
    assert me.json()["id"] == OWNER_ID

    # --- upload a scan -------------------------------------------------------------
    uploaded = client.post(
        "/api/forms",
        params={"filename": "account-opening.png"},
        content=PNG,
        headers={**owner, "Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 201, uploaded.text
    form = uploaded.json()
    form_id = form["form_id"]
    assert form_id.startswith("FRM-")
    assert form["status"] == "draft"
    assert form["branch"] == "Meiktila"
    assert form["owner_id"] == OWNER_ID
    assert form["original_filename"] == "account-opening.png"
    assert form["content_type"] == "image/png"
    assert form["size_bytes"] == len(PNG)
    assert forms.received == [form_id]

    listing = client.get("/api/forms", headers=owner)
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["form_id"] == form_id
    assert listing.json()["items"][0]["owner_name"] == "Daw Hla"
    assert "Aung Aung" not in listing.text

    scan = client.get(f"/api/forms/{form_id}/file", headers=owner)
    assert scan.status_code == 200
    assert scan.content == PNG
    assert scan.headers["content-type"].startswith("image/png")
    assert scan.headers["cache-control"] == "no-store"

    # --- extract a draft -----------------------------------------------------------
    extracted = client.post(f"/api/forms/{form_id}/extract", headers=owner)
    assert extracted.status_code == 201, extracted.text
    draft = extracted.json()
    assert draft["attempt"] == 1
    assert draft["fields"]["phone_number"] == "09771234567"
    assert draft["fields"]["branch"] == "Meiktila"
    assert draft["validation"]["passed"] is False
    assert draft["validation"]["missing_fields"] == [
        "full_name",
        "nrc_number",
        "address",
    ]
    assert engine.calls == 1
    assert engine.images == [PNG]
    assert len(extractions.rows) == 1

    latest = client.get(f"/api/forms/{form_id}/extraction", headers=owner)
    assert latest.status_code == 200
    assert latest.json()["id"] == draft["id"]
    assert "evidence" not in latest.json()

    # --- verify and approve --------------------------------------------------------
    fields = {
        "full_name": "Aung Aung",
        "nrc_number": "12/ABC(N)123456",
        "date_of_birth": "1990-05-04",
        "phone_number": "09771234567",
        "address": "No. 12, Meiktila",
        "branch": "Meiktila",
        "account_type": "Savings",
        "initial_deposit": 50_000,
    }
    approved = client.post(
        f"/api/forms/{form_id}/verification",
        headers=owner,
        json={
            "decision": "approve",
            "fields": fields,
            "note": "Checked against the scan",
        },
    )
    assert approved.status_code == 200, approved.text
    outcome = approved.json()
    customer_id = outcome["customer"]["customer_id"]
    assert customer_id.startswith("CUS-")
    assert outcome["decision"] == "approve"
    assert outcome["form"]["status"] == "approved"
    assert outcome["customer"]["masked"] is False
    assert outcome["customer"]["form_id"] == form_id
    assert outcome["verification"]["action"] == "approve"
    assert outcome["verification"]["note"] == "Checked against the scan"
    assert outcome["attempt"] == 1
    assert len(verifications.rows) == 1
    assert len(customers.documents) == 1
    assert forms.documents[0]["status"] == "approved"

    customers_page = client.get("/api/customers", headers=owner)
    assert customers_page.status_code == 200
    record = customers_page.json()["items"][0]
    assert customers_page.json()["total"] == 1
    assert record["customer_id"] == customer_id
    assert record["phone_number"] == "09771234567"
    assert record["masked"] is False

    detail = client.get(f"/api/customers/{record['id']}", headers=owner)
    assert detail.status_code == 200
    assert detail.json()["full_name"] == "Aung Aung"
    assert detail.json()["masked"] is False

    summary = client.get("/api/dashboard/summary", headers=owner)
    assert summary.status_code == 200
    dashboard = summary.json()
    assert dashboard["scope"] == "user"
    assert dashboard["total_customers"] == 1
    assert dashboard["approved_customers"] == 1
    assert dashboard["pending_customers"] == 0
    assert dashboard["rejected_customers"] == 0
    assert dashboard["users"] is None
    assert {row["branch"]: row["count"] for row in dashboard["branches"]}["Meiktila"] == 1

    # --- a General User cannot read the admin reports or the trail -----------------
    assert client.get("/api/reports/daily_processing", headers=owner).status_code == 403
    assert client.get("/api/audit", headers=owner).status_code == 403

    # --- an administrator audits the day and exports the report -------------------
    today = datetime.now(LOCAL_TZ).date()
    local_noon = datetime.combine(today, time(12), tzinfo=LOCAL_TZ).astimezone(UTC)
    _seed_daily_report(reports, when=local_noon, clerk=clerk)

    admin, admin_profile = _sign_in("admin@example.com")
    assert admin_profile["role"] == "admin"

    admin_customers = client.get("/api/customers", headers=admin).json()
    assert admin_customers["total"] == 1
    assert admin_customers["items"][0]["masked"] is True

    daily = client.get(
        f"/api/reports/daily_processing?date={today.isoformat()}", headers=admin
    )
    assert daily.status_code == 200, daily.text
    report = daily.json()
    assert report["kind"] == "daily_processing"
    assert report["title"] == "Daily Processing Report"
    assert report["start_date"] == today.isoformat()
    assert report["end_date"] == today.isoformat()
    metrics = {metric["label"]: metric["value"] for metric in report["summary"]}
    assert metrics["Forms uploaded"] == 1
    assert metrics["Extractions"] == 1
    assert metrics["Approved customers"] == 1
    for private_value in ("Aung Aung", "09771234567", "12/ABC(N)123456", "No. 12, Meiktila"):
        assert private_value not in daily.text

    exported = client.get(
        f"/api/reports/daily_processing/export?format=xlsx&date={today.isoformat()}",
        headers=admin,
    )
    assert exported.status_code == 200
    assert exported.content.startswith(b"PK")
    assert exported.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "openflow-daily_processing-" in exported.headers["content-disposition"]

    export_events = [
        event for event in audit.events if event["action"] is AuditAction.EXPORT
    ]
    assert len(export_events) == 1
    assert export_events[0]["detail"] == {
        "kind": "daily_processing",
        "format": "xlsx",
        "start_date": today.isoformat(),
        "end_date": today.isoformat(),
        "result": "success",
    }

    trail = client.get("/api/audit?limit=100", headers=admin)
    assert trail.status_code == 200, trail.text
    actions = {item["action"] for item in trail.json()["items"]}
    assert {"login", "upload", "extract", "approve", "export"}.issubset(actions)
    for private_value in ("Aung Aung", "09771234567", "12/ABC(N)123456", "No. 12, Meiktila"):
        assert private_value not in trail.text
    assert "Checked against the scan" not in trail.text

    # --- signing out revokes the token and is itself audited ----------------------
    left = client.post("/api/auth/logout", headers=owner)
    assert left.status_code == 204
    assert client.get("/api/auth/me", headers=owner).status_code == 401

    after_logout = client.get("/api/audit?limit=100", headers=admin)
    assert after_logout.status_code == 200
    assert "logout" in {item["action"] for item in after_logout.json()["items"]}
