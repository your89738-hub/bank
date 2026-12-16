"""Customer listing, detail and soft delete (§6.1, D10, D11, D35)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_customers, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import Branch, RecordStatus
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeCustomerRepository,
    FakeUserRepository,
    make_admin,
    make_customer,
    make_user,
)

client = TestClient(app)

OWNER_ROW = "507f1f77bcf86cd799439021"
OTHER_ROW = "507f1f77bcf86cd799439022"


def bearer(record) -> dict[str, str]:
    token = create_access_token(
        user_id=record.id, role=record.role.value, token_version=record.token_version
    ).token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(
        make_user(),
        make_admin(),
        make_user(user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko"),
    )


@pytest.fixture
def customers() -> FakeCustomerRepository:
    return FakeCustomerRepository(
        make_customer(row_id=OWNER_ROW),
        make_customer(
            row_id=OTHER_ROW,
            customer_id="CUS-000002",
            form_id="FRM-000002",
            full_name="Su Su",
            branch=Branch.YANGON,
            created_by=OTHER_ID,
        ),
    )


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, customers, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_customers] = lambda: customers
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def admin_headers() -> dict[str, str]:
    return bearer(make_admin())


def clerk_headers() -> dict[str, str]:
    return bearer(make_user())


def test_requires_authentication() -> None:
    assert client.get("/api/customers").status_code == 401


def test_admin_sees_every_record() -> None:
    response = client.get("/api/customers", headers=admin_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["pages"] == 1
    assert {row["customer_id"] for row in body["items"]} == {"CUS-000001", "CUS-000002"}


def test_general_user_sees_only_their_own_rows() -> None:
    response = client.get("/api/customers", headers=clerk_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["customer_id"] == "CUS-000001"


def test_own_rows_are_not_masked_and_other_rows_are() -> None:
    as_clerk = client.get("/api/customers", headers=clerk_headers()).json()["items"][0]
    as_admin = client.get("/api/customers", headers=admin_headers()).json()["items"]

    assert as_clerk["masked"] is False
    assert as_clerk["phone_number"] == "09771234567"
    assert all(row["masked"] is True for row in as_admin)


def test_list_masks_the_personal_fields_of_other_users_records() -> None:
    rows = client.get("/api/customers", headers=admin_headers()).json()["items"]
    row = next(item for item in rows if item["customer_id"] == "CUS-000001")

    assert row["full_name"] == "A*** A***"
    assert row["phone_number"] == "09*****4567"
    assert row["nrc_number"] != "12/ABC(N)123456"
    assert row["address"].endswith("…")


def test_detail_reveals_the_real_values() -> None:
    response = client.get(f"/api/customers/{OWNER_ROW}", headers=admin_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["masked"] is False
    assert body["nrc_number"] == "12/ABC(N)123456"
    assert body["phone_number"] == "09771234567"


def test_general_user_cannot_open_another_users_record() -> None:
    response = client.get(f"/api/customers/{OTHER_ROW}", headers=clerk_headers())

    assert response.status_code == 404


def test_unknown_record_is_not_found() -> None:
    response = client.get("/api/customers/507f1f77bcf86cd799439099", headers=admin_headers())

    assert response.status_code == 404


def test_branch_filter() -> None:
    response = client.get(
        "/api/customers", params={"branch": "Yangon"}, headers=admin_headers()
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["branch"] == "Yangon"


def test_status_filter() -> None:
    response = client.get(
        "/api/customers", params={"status": "rejected"}, headers=admin_headers()
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_search_matches_the_business_identifiers() -> None:
    response = client.get(
        "/api/customers", params={"search": "CUS-000002"}, headers=admin_headers()
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1


def test_pagination_reports_page_totals() -> None:
    response = client.get(
        "/api/customers", params={"page": 2, "limit": 1}, headers=admin_headers()
    )

    body = response.json()
    assert body["total"] == 2
    assert body["pages"] == 2
    assert body["page"] == 2
    assert len(body["items"]) == 1


def test_newest_rows_come_first(customers) -> None:
    customers.documents[1]["created_at"] = datetime.now(UTC) + timedelta(seconds=1)

    rows = client.get("/api/customers", headers=admin_headers()).json()["items"]

    assert rows[0]["customer_id"] == "CUS-000002"


def test_soft_delete_removes_the_row_and_is_audited(audit) -> None:
    response = client.delete(f"/api/customers/{OWNER_ROW}", headers=clerk_headers())

    assert response.status_code == 204
    assert client.get(f"/api/customers/{OWNER_ROW}", headers=clerk_headers()).status_code == 404
    assert "soft_delete" in audit.operations()


def test_general_user_cannot_delete_another_users_record(audit) -> None:
    response = client.delete(f"/api/customers/{OTHER_ROW}", headers=clerk_headers())

    assert response.status_code == 404
    assert audit.events == []


def test_delete_requires_authentication() -> None:
    assert client.delete(f"/api/customers/{OWNER_ROW}").status_code == 401


def test_pending_status_is_reported_per_row(customers) -> None:
    customers.documents.append(
        make_customer(
            row_id="507f1f77bcf86cd799439023",
            customer_id="CUS-000003",
            form_id="FRM-000003",
            status=RecordStatus.DRAFT,
        )
    )

    body = client.get("/api/customers", params={"status": "draft"}, headers=admin_headers()).json()

    assert body["total"] == 1
    assert body["items"][0]["status"] == "draft"
