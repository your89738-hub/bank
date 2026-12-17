"""Reporting API: admin-only access, parameter errors, exports and audit (Phase 10)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_reports, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction, ReportKind
from tests.fakes import (
    FakeAuditRepository,
    FakeReportRepository,
    FakeUserRepository,
    make_admin,
    make_user,
)
from tests.test_reports import seeded

client = TestClient(app)


def bearer(record) -> dict[str, str]:
    token = create_access_token(
        user_id=record.id, role=record.role.value, token_version=record.token_version
    ).token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def reports() -> FakeReportRepository:
    return seeded()


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(make_user(), make_admin())


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, reports, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_reports] = lambda: reports
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def test_report_routes_require_authentication() -> None:
    for kind in ReportKind:
        assert client.get(f"/api/reports/{kind.value}").status_code == 401
        assert (
            client.get(f"/api/reports/{kind.value}/export?format=xlsx").status_code == 401
        )


def test_general_user_cannot_read_or_export_reports(audit) -> None:
    headers = bearer(make_user())
    assert client.get("/api/reports/daily_processing", headers=headers).status_code == 403
    response = client.get(
        "/api/reports/daily_processing/export?format=pdf", headers=headers
    )
    assert response.status_code == 403
    assert audit.events == []


def test_admin_can_build_each_report_kind(audit) -> None:
    headers = bearer(make_admin())
    for kind, query in [
        (ReportKind.DAILY_PROCESSING, "date=2026-12-17"),
        (ReportKind.MONTHLY_PROCESSING, "month=2026-12"),
        (
            ReportKind.USER_ACTIVITY,
            "start_date=2026-12-01&end_date=2026-12-31",
        ),
        (
            ReportKind.EXTRACTION_ACCURACY,
            "start_date=2026-12-17&end_date=2026-12-17",
        ),
        (
            ReportKind.RPA_SUCCESS,
            "start_date=2026-12-17&end_date=2026-12-17",
        ),
    ]:
        response = client.get(f"/api/reports/{kind.value}?{query}", headers=headers)
        assert response.status_code == 200, (kind, response.text)
        body = response.json()
        assert body["kind"] == kind.value
        assert body["summary"]
        assert body["sections"]
        # Reports expose aggregates only, never customer PII.
        assert "Aung Aung" not in response.text
        assert "09771234567" not in response.text

    # Reading a report is not an export, so no export audit entry is written.
    assert audit.events == []


def test_invalid_report_parameters_return_422_without_audit(audit) -> None:
    headers = bearer(make_admin())
    response = client.get(
        "/api/reports/daily_processing?month=2026-12", headers=headers
    )
    assert response.status_code == 422
    assert "Daily report" in response.json()["detail"]

    bad_month = client.get(
        "/api/reports/monthly_processing?month=2026-13", headers=headers
    )
    assert bad_month.status_code == 422
    assert "month" in bad_month.json()["detail"]

    bad_date = client.get(
        "/api/reports/daily_processing?date=not-a-date", headers=headers
    )
    assert bad_date.status_code == 422

    bad_kind = client.get("/api/reports/weekly_processing", headers=headers)
    assert bad_kind.status_code == 422
    assert audit.events == []


def test_xlsx_export_returns_attachment_and_is_audited(audit) -> None:
    response = client.get(
        "/api/reports/daily_processing/export?format=xlsx&date=2026-12-17",
        headers=bearer(make_admin()),
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="openflow-daily_processing-2026-12-17-2026-12-17.xlsx"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.content[:2] == b"PK"

    assert len(audit.events) == 1
    event = audit.events[0]
    assert event["action"] == AuditAction.EXPORT
    assert event["entity"] == "reports"
    assert event["entity_id"] == "daily_processing"
    assert event["detail"] == {
        "kind": "daily_processing",
        "format": "xlsx",
        "start_date": "2026-12-17",
        "end_date": "2026-12-17",
        "result": "success",
    }
    assert event["actor_role"] == "admin"


def test_pdf_export_returns_valid_pdf_and_is_audited(audit) -> None:
    response = client.get(
        f"/api/reports/{ReportKind.RPA_SUCCESS.value}/export"
        "?format=pdf&start_date=2026-12-17&end_date=2026-12-17",
        headers=bearer(make_admin()),
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content.startswith(b"%PDF-1.4\n")
    assert response.content.rstrip().endswith(b"%%EOF")
    assert audit.events[0]["detail"]["format"] == "pdf"
    assert audit.events[0]["detail"]["kind"] == "rpa_success"


def test_export_requires_supported_format(audit) -> None:
    headers = bearer(make_admin())
    response = client.get(
        "/api/reports/daily_processing/export?format=docx&date=2026-12-17",
        headers=headers,
    )
    assert response.status_code == 422
    assert audit.events == []


def test_export_failure_is_audited_and_returns_500(
    reports: FakeReportRepository, audit: FakeAuditRepository
) -> None:
    async def broken(*args, **kwargs):
        raise RuntimeError("database offline")

    reports.processing_data = broken  # type: ignore[method-assign]
    response = client.get(
        "/api/reports/daily_processing/export?format=pdf&date=2026-12-17",
        headers=bearer(make_admin()),
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "The report could not be exported"
    assert "database offline" not in response.text
    assert audit.events[0]["detail"] == {
        "kind": "daily_processing",
        "format": "pdf",
        "result": "failed",
        "error_type": "RuntimeError",
    }


def test_export_date_bounds_are_independent_of_system_clock() -> None:
    # Check the report endpoint returns the requested date, not "today".
    response = client.get(
        "/api/reports/daily_processing?date=2024-02-29",
        headers=bearer(make_admin()),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["start_date"] == "2024-02-29"
    assert body["period_label"] == "29 Feb 2024"
