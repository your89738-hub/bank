"""Account management, administrator only (§4.2, D22)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_customers, get_users
from app.core.security import create_access_token, verify_password
from app.main import app
from app.models.enums import UserRole
from tests.fakes import (
    ADMIN_ID,
    OTHER_ID,
    FakeAuditRepository,
    FakeCustomerRepository,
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
    return FakeUserRepository(
        make_user(),
        make_admin(),
        make_user(user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko"),
    )


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_audit] = lambda: audit
    app.dependency_overrides[get_customers] = lambda: FakeCustomerRepository()
    yield
    app.dependency_overrides.clear()


def admin() -> dict[str, str]:
    return bearer(make_admin())


def clerk() -> dict[str, str]:
    return bearer(make_user())


def test_listing_requires_an_administrator() -> None:
    assert client.get("/api/users", headers=clerk()).status_code == 403


def test_admin_lists_every_account_without_secrets() -> None:
    response = client.get("/api/users", headers=admin())

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert "password_hash" not in response.text
    assert {item["role"] for item in body["items"]} == {"admin", "user"}


def test_search_filters_by_email_or_name() -> None:
    body = client.get(
        "/api/users", params={"search": "ko ko"}, headers=admin()
    ).json()

    assert body["total"] == 1
    assert body["items"][0]["email"] == "other@example.com"


def test_role_filter() -> None:
    body = client.get("/api/users", params={"role": "admin"}, headers=admin()).json()

    assert body["total"] == 1
    assert body["items"][0]["id"] == ADMIN_ID


def test_create_a_general_user(users, audit) -> None:
    response = client.post(
        "/api/users",
        headers=admin(),
        json={
            "email": "new.clerk@example.com",
            "full_name": "Daw Mya",
            "role": "user",
            "branch": "Yangon",
            "password": "Brand-new-2026x",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["branch"] == "Yangon"
    assert "password_hash" not in response.text
    assert "create" in audit.operations()
    assert len(users.records) == 4


def test_a_general_user_needs_a_branch() -> None:
    response = client.post(
        "/api/users",
        headers=admin(),
        json={
            "email": "new.clerk@example.com",
            "full_name": "Daw Mya",
            "role": "user",
            "password": "Brand-new-2026x",
        },
    )

    assert response.status_code == 422
    assert "branch" in response.json()["detail"].lower()


def test_duplicate_email_is_refused() -> None:
    response = client.post(
        "/api/users",
        headers=admin(),
        json={
            "email": "clerk@example.com",
            "full_name": "Someone Else",
            "role": "user",
            "branch": "Yangon",
            "password": "Brand-new-2026x",
        },
    )

    assert response.status_code == 409


def test_a_weak_password_is_refused() -> None:
    response = client.post(
        "/api/users",
        headers=admin(),
        json={
            "email": "new.clerk@example.com",
            "full_name": "Daw Mya",
            "role": "user",
            "branch": "Yangon",
            "password": "onlylettershere",
        },
    )

    assert response.status_code == 422
    assert "letters and digits" in response.json()["detail"]


def test_create_requires_an_administrator() -> None:
    response = client.post(
        "/api/users",
        headers=clerk(),
        json={
            "email": "new.clerk@example.com",
            "full_name": "Daw Mya",
            "role": "user",
            "branch": "Yangon",
            "password": "Brand-new-2026x",
        },
    )

    assert response.status_code == 403


def test_update_renames_and_revokes_the_accounts_sessions(users, audit) -> None:
    response = client.patch(
        f"/api/users/{OTHER_ID}", headers=admin(), json={"full_name": "Ko Ko Aung"}
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "Ko Ko Aung"
    assert users.records[OTHER_ID].token_version == 1
    assert "update" in audit.operations()


def test_an_empty_update_is_refused() -> None:
    response = client.patch(f"/api/users/{OTHER_ID}", headers=admin(), json={})

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["full_name", "role", "is_active"])
def test_explicit_null_fields_are_rejected(users, field: str) -> None:
    before = users.records[OTHER_ID]

    response = client.patch(
        f"/api/users/{OTHER_ID}", headers=admin(), json={field: None}
    )

    assert response.status_code == 422
    assert f"{field} cannot be null" in response.json()["detail"]
    assert users.records[OTHER_ID] == before


def test_last_admin_change_is_reverted_after_a_concurrent_race(
    users, audit, monkeypatch
) -> None:
    users.records[OTHER_ID] = make_admin(
        user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko Admin"
    )

    async def no_active_admin(*args, **kwargs) -> int:
        return 0

    monkeypatch.setattr(users, "count_accounts", no_active_admin)

    response = client.patch(
        f"/api/users/{OTHER_ID}",
        headers=admin(),
        json={"role": "user", "branch": "Yangon"},
    )

    assert response.status_code == 409
    assert "last administrator" in response.json()["detail"]
    assert users.records[OTHER_ID].role is UserRole.ADMIN
    assert users.records[OTHER_ID].branch.value == "Meiktila"
    assert "update" not in audit.operations()


def test_last_admin_delete_is_reverted_after_a_concurrent_race(
    users, audit, monkeypatch
) -> None:
    users.records[OTHER_ID] = make_admin(
        user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko Admin"
    )

    async def no_active_admin(*args, **kwargs) -> int:
        return 0

    monkeypatch.setattr(users, "count_accounts", no_active_admin)

    response = client.delete(f"/api/users/{OTHER_ID}", headers=admin())

    assert response.status_code == 409
    assert OTHER_ID not in users.deleted
    assert users.records[OTHER_ID].role is UserRole.ADMIN
    assert users.records[OTHER_ID].is_active is True
    assert "delete" not in audit.operations()


def test_update_unknown_account_is_not_found() -> None:
    response = client.patch(
        "/api/users/507f1f77bcf86cd799439099",
        headers=admin(),
        json={"full_name": "Nobody"},
    )

    assert response.status_code == 404


def test_an_admin_cannot_demote_themselves() -> None:
    response = client.patch(
        f"/api/users/{ADMIN_ID}", headers=admin(), json={"role": "user"}
    )

    assert response.status_code == 409
    assert "own account" in response.json()["detail"]


def test_an_admin_cannot_deactivate_themselves() -> None:
    response = client.patch(
        f"/api/users/{ADMIN_ID}", headers=admin(), json={"is_active": False}
    )

    assert response.status_code == 409


def test_changing_a_role_to_general_user_without_a_branch_is_refused(users) -> None:
    users.records[OTHER_ID] = users.records[OTHER_ID].model_copy(update={"branch": None})

    response = client.patch(
        f"/api/users/{OTHER_ID}", headers=admin(), json={"role": "user"}
    )

    assert response.status_code == 422


def test_password_reset_updates_the_hash_and_revokes_sessions(users, audit) -> None:
    response = client.post(
        f"/api/users/{OTHER_ID}/password",
        headers=admin(),
        json={"password": "Reset-2026-secret"},
    )

    assert response.status_code == 204
    assert verify_password("Reset-2026-secret", users.records[OTHER_ID].password_hash)
    assert users.records[OTHER_ID].token_version == 1
    assert "password_reset" in audit.operations()


def test_password_reset_for_an_unknown_account_is_not_found() -> None:
    response = client.post(
        "/api/users/507f1f77bcf86cd799439099/password",
        headers=admin(),
        json={"password": "Reset-2026-secret"},
    )

    assert response.status_code == 404


def test_delete_closes_the_account(users, audit) -> None:
    response = client.delete(f"/api/users/{OTHER_ID}", headers=admin())

    assert response.status_code == 204
    assert OTHER_ID in users.deleted
    assert client.get("/api/users", headers=admin()).json()["total"] == 2
    assert "delete" in audit.operations()


def test_an_admin_cannot_delete_themselves() -> None:
    response = client.delete(f"/api/users/{ADMIN_ID}", headers=admin())

    assert response.status_code == 409


def test_delete_unknown_account_is_not_found() -> None:
    response = client.delete("/api/users/507f1f77bcf86cd799439099", headers=admin())

    assert response.status_code == 404


def test_a_closed_account_cannot_log_in(users) -> None:
    client.delete(f"/api/users/{OTHER_ID}", headers=admin())

    response = client.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": "openflow-2026-secret"},
    )

    assert response.status_code == 401


def test_role_enum_values_are_used_in_the_database(users) -> None:
    client.patch(f"/api/users/{OTHER_ID}", headers=admin(), json={"role": "admin"})

    assert users.records[OTHER_ID].role is UserRole.ADMIN
