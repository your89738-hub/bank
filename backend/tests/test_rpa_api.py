"""RPA monitoring and queue sync API (Phase 9, D11/D42)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_customers, get_rpa, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction, RpaStatus
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeCustomerRepository,
    FakeRpaRepository,
    FakeUserRepository,
    make_admin,
    make_customer,
    make_user,
)

client = TestClient(app)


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
        make_customer(customer_id="CUS-OWN", form_id="FRM-OWN"),
        make_customer(
            customer_id="CUS-OTHER",
            form_id="FRM-OTHER",
            created_by=OTHER_ID,
        ),
    )


@pytest.fixture
def rpa(customers) -> FakeRpaRepository:
    return FakeRpaRepository()


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, customers, rpa, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_customers] = lambda: customers
    app.dependency_overrides[get_rpa] = lambda: rpa
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def test_rpa_routes_require_authentication() -> None:
    assert client.get("/api/rpa/logs").status_code == 401
    assert client.get("/api/rpa/summary").status_code == 401
    assert client.post("/api/rpa/sync").status_code == 401


def test_general_user_only_sees_own_rpa_logs_and_summary(rpa) -> None:
    import asyncio

    asyncio.run(
        rpa.enqueue(
            customer_id="CUS-OWN",
            form_id="FRM-OWN",
            owner_id="507f1f77bcf86cd799439011",
        )
    )
    asyncio.run(
        rpa.enqueue(
            customer_id="CUS-OTHER",
            form_id="FRM-OTHER",
            owner_id=OTHER_ID,
        )
    )
    asyncio.run(rpa.claim_next())  # first (owner's) row becomes running
    headers = bearer(make_user())

    logs = client.get("/api/rpa/logs", headers=headers)
    summary = client.get("/api/rpa/summary", headers=headers)

    assert logs.status_code == 200
    assert logs.json()["total"] == 1
    assert logs.json()["items"][0]["customer_id"] == "CUS-OWN"
    body = summary.json()
    assert body["scope"] == "user"
    assert body["total"] == 1
    assert body["running"] == 1
    assert body["success_rate"] is None


def test_admin_sees_all_rpa_logs_and_can_filter_status(rpa) -> None:
    import asyncio

    asyncio.run(
        rpa.enqueue(
            customer_id="CUS-OWN",
            form_id="FRM-OWN",
            owner_id="507f1f77bcf86cd799439011",
        )
    )
    asyncio.run(
        rpa.enqueue(customer_id="CUS-OTHER", form_id="FRM-OTHER", owner_id=OTHER_ID)
    )
    asyncio.run(rpa.claim_next())
    asyncio.run(rpa.finish(rpa.rows[0].id, RpaStatus.SUCCEEDED, "done"))
    headers = bearer(make_admin())

    all_logs = client.get("/api/rpa/logs", headers=headers)
    succeeded = client.get("/api/rpa/logs?status=succeeded", headers=headers)
    summary = client.get("/api/rpa/summary", headers=headers)

    assert all_logs.json()["total"] == 2
    assert succeeded.json()["total"] == 1
    assert succeeded.json()["items"][0]["message"] == "done"
    body = summary.json()
    assert body["scope"] == "admin"
    assert body["succeeded"] == 1
    assert body["queued"] == 1


def test_admin_sync_queues_approved_records_and_is_audited(audit) -> None:
    response = client.post("/api/rpa/sync", headers=bearer(make_admin()))

    assert response.status_code == 200
    body = response.json()
    assert body == {"scanned": 2, "queued": 2, "retries": 0, "skipped": 0}
    assert AuditAction.RPA.value in audit.actions()
    detail = audit.events[0]["detail"]
    assert detail["operation"] == "queue_sync"
    assert detail["queued"] == 2
    assert "Aung Aung" not in str(detail)


def test_general_user_cannot_sync_the_rpa_queue(audit) -> None:
    response = client.post("/api/rpa/sync", headers=bearer(make_user()))

    assert response.status_code == 403
    assert audit.events == []
