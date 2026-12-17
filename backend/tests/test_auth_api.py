"""Login, logout and /me against in-memory repositories (§4, Phase 3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction, UserRole
from tests.fakes import (
    ADMIN_ID,
    OWNER_ID,
    PASSWORD,
    FakeAuditRepository,
    FakeUserRepository,
    make_admin,
    make_user,
)

client = TestClient(app)


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(make_user())


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users: FakeUserRepository, audit: FakeAuditRepository):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def login(email: str = "clerk@example.com", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_a_token_and_the_profile() -> None:
    response = login()

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60
    assert body["user"]["email"] == "clerk@example.com"
    assert body["user"]["role"] == "user"
    assert "password_hash" not in response.text


def test_login_accepts_case_and_whitespace_in_email() -> None:
    response = login(email="  Clerk@Example.COM ")

    assert response.status_code == 200


def test_login_writes_an_audit_entry(audit: FakeAuditRepository) -> None:
    login()

    assert AuditAction.LOGIN.value in audit.actions()
    assert "success" in audit.results()


def test_wrong_password_is_audited(audit: FakeAuditRepository) -> None:
    login(password="wrong-password-2026")

    assert "bad_credentials" in audit.results()


def test_wrong_password_is_rejected() -> None:
    response = login(password="wrong-password-2026")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_unknown_email_returns_the_same_message() -> None:
    response = login(email="nobody@example.com")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_inactive_account_cannot_log_in(users: FakeUserRepository) -> None:
    users.records[OWNER_ID] = users.records[OWNER_ID].model_copy(
        update={"is_active": False}
    )

    response = login()

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_me_returns_the_caller() -> None:
    token = login().json()["access_token"]

    response = client.get("/api/auth/me", headers=auth_header(token))

    assert response.status_code == 200
    assert response.json()["id"] == OWNER_ID


def test_me_without_a_token_is_rejected() -> None:
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_a_garbage_token_is_rejected() -> None:
    response = client.get("/api/auth/me", headers=auth_header("not.a.token"))

    assert response.status_code == 401


def test_me_with_an_expired_token_is_rejected() -> None:
    expired = create_access_token(
        user_id=OWNER_ID,
        role="user",
        token_version=0,
        now=datetime.now(UTC) - timedelta(hours=3),
    ).token

    response = client.get("/api/auth/me", headers=auth_header(expired))

    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


def test_logout_revokes_every_existing_token() -> None:
    token = login().json()["access_token"]

    logout = client.post("/api/auth/logout", headers=auth_header(token))

    assert logout.status_code == 204
    assert client.get("/api/auth/me", headers=auth_header(token)).status_code == 401


def test_token_stops_working_when_the_account_is_deactivated(
    users: FakeUserRepository,
) -> None:
    token = login().json()["access_token"]
    users.records[OWNER_ID] = users.records[OWNER_ID].model_copy(
        update={"is_active": False}
    )

    assert client.get("/api/auth/me", headers=auth_header(token)).status_code == 401


def test_token_stops_working_after_a_role_change(
    users: FakeUserRepository,
) -> None:
    token = login().json()["access_token"]
    users.records[OWNER_ID] = users.records[OWNER_ID].model_copy(
        update={"role": UserRole.ADMIN}
    )

    assert client.get("/api/auth/me", headers=auth_header(token)).status_code == 401


def test_repeated_failures_are_throttled() -> None:
    for _ in range(5):
        assert login(password="wrong-password-2026").status_code == 401

    blocked = login(password="wrong-password-2026")

    assert blocked.status_code == 429
    assert "Too many" in blocked.json()["detail"]


def test_throttle_does_not_block_a_correct_password_after_few_failures() -> None:
    for _ in range(3):
        login(password="wrong-password-2026")

    assert login().status_code == 200


def test_admin_can_log_in(users: FakeUserRepository) -> None:
    users.records[ADMIN_ID] = make_admin()

    response = login(email="admin@example.com")

    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"


def test_throttle_blocks_both_the_email_and_the_source_ip() -> None:
    first_ip = TestClient(app, client=("203.0.113.10", 50000))
    second_ip = TestClient(app, client=("203.0.113.11", 50000))

    for _ in range(5):
        response = first_ip.post(
            "/api/auth/login",
            json={"email": "clerk@example.com", "password": "wrong-password-2026"},
        )
        assert response.status_code == 401

    # Same email from another IP is blocked by the per-email key.
    blocked_email = second_ip.post(
        "/api/auth/login",
        json={"email": "clerk@example.com", "password": PASSWORD},
    )
    assert blocked_email.status_code == 429

    # Another email from the first IP is blocked by the per-IP key.
    blocked_ip = first_ip.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": PASSWORD},
    )
    assert blocked_ip.status_code == 429


def test_failed_login_audit_stores_only_an_email_hash(audit: FakeAuditRepository) -> None:
    login(email="nobody@example.com", password="wrong-password-2026")

    event = audit.events[-1]
    assert event["detail"]["result"] == "unknown_account"
    assert "email" not in event["detail"]
    assert len(event["detail"]["email_hash"]) == 16
    assert "nobody@example.com" not in str(audit.events)


def test_throttled_login_audit_stores_only_an_email_hash(
    audit: FakeAuditRepository,
) -> None:
    for _ in range(5):
        login(email="nobody@example.com", password="wrong-password-2026")

    blocked = login(email="nobody@example.com", password="wrong-password-2026")

    assert blocked.status_code == 429
    event = audit.events[-1]
    assert event["detail"]["result"] == "throttled"
    assert "email" not in event["detail"]
    assert len(event["detail"]["email_hash"]) == 16
    assert "nobody@example.com" not in str(audit.events)
