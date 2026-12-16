"""Audit trail listing, administrator only (§4.2, §8)."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction
from tests.fakes import (
    ADMIN_ID,
    OWNER_ID,
    FakeAuditRepository,
    FakeUserRepository,
    make_admin,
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
    return FakeUserRepository(make_user(), make_admin())


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def seed(audit: FakeAuditRepository) -> None:
    asyncio.run(
        audit.record(
            action=AuditAction.LOGIN,
            entity="users",
            actor_id=OWNER_ID,
            detail={"result": "success"},
        )
    )
    asyncio.run(
        audit.record(
            action=AuditAction.USER_MANAGE,
            entity="users",
            actor_id=ADMIN_ID,
            entity_id=OWNER_ID,
            detail={"operation": "create"},
        )
    )


def test_admin_reads_the_newest_events_first(audit) -> None:
    seed(audit)

    response = client.get("/api/audit", headers=bearer(make_admin()))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["items"][0]["action"] == "user_manage"


def test_action_filter(audit) -> None:
    seed(audit)

    body = client.get(
        "/api/audit", params={"action": "login"}, headers=bearer(make_admin())
    ).json()

    assert body["total"] == 1
    assert body["items"][0]["actor_id"] == OWNER_ID


def test_actor_filter(audit) -> None:
    seed(audit)

    body = client.get(
        "/api/audit", params={"actor_id": ADMIN_ID}, headers=bearer(make_admin())
    ).json()

    assert body["total"] == 1


def test_a_general_user_cannot_read_the_trail() -> None:
    assert client.get("/api/audit", headers=bearer(make_user())).status_code == 403


def test_requires_authentication() -> None:
    assert client.get("/api/audit").status_code == 401


def test_pagination_metadata(audit) -> None:
    seed(audit)
    seed(audit)

    body = client.get(
        "/api/audit", params={"page": 1, "limit": 3}, headers=bearer(make_admin())
    ).json()

    assert body["total"] == 4
    assert body["pages"] == 2
    assert len(body["items"]) == 3
