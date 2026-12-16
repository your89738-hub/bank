"""Dashboard summary: one route, two shapes (§4.2, D11)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_customers, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import Branch, RecordStatus
from app.services.dashboard import start_of_local_day
from tests.fakes import (
    OTHER_ID,
    FakeCustomerRepository,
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
        make_customer(created_at=datetime.now(UTC)),
        make_customer(
            row_id="507f1f77bcf86cd799439022",
            customer_id="CUS-000002",
            form_id="FRM-000002",
            branch=Branch.YANGON,
            status=RecordStatus.DRAFT,
            created_by=OTHER_ID,
            created_at=datetime.now(UTC) - timedelta(days=3),
        ),
    )


@pytest.fixture(autouse=True)
def overrides(users, customers):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_customers] = lambda: customers
    yield
    app.dependency_overrides.clear()


def test_requires_authentication() -> None:
    assert client.get("/api/dashboard/summary").status_code == 401


def test_admin_summary_covers_the_whole_organisation() -> None:
    body = client.get("/api/dashboard/summary", headers=bearer(make_admin())).json()

    assert body["scope"] == "admin"
    assert body["total_customers"] == 2
    assert body["customers_today"] == 1
    assert body["pending_customers"] == 1
    assert body["approved_customers"] == 1
    assert body["users"] == {
        "total": 3,
        "active": 3,
        "admins": 1,
        "general_users": 2,
    }


def test_general_user_summary_is_scoped_and_has_no_account_totals() -> None:
    body = client.get("/api/dashboard/summary", headers=bearer(make_user())).json()

    assert body["scope"] == "user"
    assert body["total_customers"] == 1
    assert body["customers_today"] == 1
    assert body["users"] is None


def test_every_branch_is_listed_even_when_empty() -> None:
    body = client.get("/api/dashboard/summary", headers=bearer(make_admin())).json()

    branches = {tally["branch"]: tally["count"] for tally in body["branches"]}
    assert branches == {
        "Meiktila": 1,
        "Mandalay": 0,
        "Yangon": 1,
        "Naypyidaw": 0,
    }


def test_branch_tallies_are_ordered_by_size() -> None:
    body = client.get("/api/dashboard/summary", headers=bearer(make_admin())).json()

    counts = [tally["count"] for tally in body["branches"]]
    assert counts == sorted(counts, reverse=True)


def test_local_day_starts_at_myanmar_midnight() -> None:
    """00:00 UTC is 06:30 in Myanmar, so the local day began 17:30 UTC the day before."""
    moment = datetime(2026, 12, 16, 0, 0, tzinfo=UTC)

    assert start_of_local_day(moment) == datetime(2026, 12, 15, 17, 30, tzinfo=UTC)


def test_local_day_boundary_is_one_minute_before_midnight() -> None:
    moment = datetime(2026, 12, 15, 17, 29, tzinfo=UTC)

    assert start_of_local_day(moment) == datetime(2026, 12, 14, 17, 30, tzinfo=UTC)
