"""Changing your own password (§4.3, D33)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_users
from app.core.security import create_access_token, verify_password
from app.main import app
from tests.fakes import PASSWORD, FakeAuditRepository, FakeUserRepository, make_user

client = TestClient(app)


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(make_user())


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def old_token() -> str:
    return create_access_token(
        user_id=make_user().id, role="user", token_version=0
    ).token


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_change_returns_a_working_token_and_revokes_the_old_one(audit) -> None:
    previous = old_token()

    response = client.post(
        "/api/auth/password",
        headers=auth(previous),
        json={"current_password": PASSWORD, "new_password": "Changed-2026-pass"},
    )

    assert response.status_code == 200
    replacement = response.json()["access_token"]
    assert client.get("/api/auth/me", headers=auth(replacement)).status_code == 200
    assert client.get("/api/auth/me", headers=auth(previous)).status_code == 401
    assert "password_change" in audit.operations()


def test_the_new_password_is_stored_hashed(users) -> None:
    client.post(
        "/api/auth/password",
        headers=auth(old_token()),
        json={"current_password": PASSWORD, "new_password": "Changed-2026-pass"},
    )

    stored = users.records[make_user().id].password_hash
    assert stored != "Changed-2026-pass"
    assert verify_password("Changed-2026-pass", stored)


def test_the_old_password_no_longer_logs_in() -> None:
    client.post(
        "/api/auth/password",
        headers=auth(old_token()),
        json={"current_password": PASSWORD, "new_password": "Changed-2026-pass"},
    )

    response = client.post(
        "/api/auth/login",
        json={"email": "clerk@example.com", "password": PASSWORD},
    )

    assert response.status_code == 401


def test_a_wrong_current_password_is_refused(users) -> None:
    response = client.post(
        "/api/auth/password",
        headers=auth(old_token()),
        json={"current_password": "not-my-password", "new_password": "Changed-2026-pass"},
    )

    assert response.status_code == 400
    assert users.records[make_user().id].token_version == 0


def test_a_weak_new_password_is_refused() -> None:
    response = client.post(
        "/api/auth/password",
        headers=auth(old_token()),
        json={"current_password": PASSWORD, "new_password": "onlylettersnow"},
    )

    assert response.status_code == 422
    assert "letters and digits" in response.json()["detail"]


def test_a_short_new_password_is_refused() -> None:
    response = client.post(
        "/api/auth/password",
        headers=auth(old_token()),
        json={"current_password": PASSWORD, "new_password": "short1"},
    )

    assert response.status_code == 422


def test_changing_a_password_requires_authentication() -> None:
    response = client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "Changed-2026-pass"},
    )

    assert response.status_code == 401


def test_repeated_wrong_current_passwords_are_throttled() -> None:
    token = old_token()
    for _ in range(5):
        response = client.post(
            "/api/auth/password",
            headers=auth(token),
            json={
                "current_password": "not-my-password",
                "new_password": "Changed-2026-pass",
            },
        )
        assert response.status_code == 400

    blocked = client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"current_password": PASSWORD, "new_password": "Changed-2026-pass"},
    )

    assert blocked.status_code == 429
    assert "Too many" in blocked.json()["detail"]
