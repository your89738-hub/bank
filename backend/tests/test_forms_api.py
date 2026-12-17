"""Form upload, listing, image download and soft delete (§5 step 1, D38)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api import forms as forms_api
from app.api.deps import get_audit, get_forms, get_storage, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import Branch, RecordStatus
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeFormRepository,
    FakeStorage,
    FakeUserRepository,
    make_admin,
    make_form,
    make_user,
)

client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 2


def bearer(record) -> dict[str, str]:
    token = create_access_token(
        user_id=record.id, role=record.role.value, token_version=record.token_version
    ).token
    return {"Authorization": f"Bearer {token}"}


def clerk_headers() -> dict[str, str]:
    return bearer(make_user())


def other_headers() -> dict[str, str]:
    return bearer(
        make_user(user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko")
    )


def admin_headers() -> dict[str, str]:
    return bearer(make_admin())


def upload(
    headers: dict[str, str],
    data: bytes = PNG,
    *,
    filename: str = "scan.png",
):
    return client.post(
        "/api/forms",
        params={"filename": filename},
        content=data,
        headers={**headers, "Content-Type": "application/octet-stream"},
    )


@pytest.fixture
def users() -> FakeUserRepository:
    return FakeUserRepository(
        make_user(),
        make_admin(),
        make_user(user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko"),
    )


@pytest.fixture
def forms() -> FakeFormRepository:
    return FakeFormRepository()


@pytest.fixture
def storage(tmp_path) -> FakeStorage:
    return FakeStorage(tmp_path / "forms")


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture(autouse=True)
def overrides(users, forms, storage, audit):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_forms] = lambda: forms
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_audit] = lambda: audit
    yield
    app.dependency_overrides.clear()


def test_upload_requires_authentication() -> None:
    assert client.post("/api/forms", params={"filename": "scan.png"}, content=PNG).status_code == 401


def test_upload_stores_the_image_and_returns_the_row(forms, storage, audit) -> None:
    response = upload(clerk_headers())

    assert response.status_code == 201
    body = response.json()
    assert body["form_id"].startswith("FRM-")
    assert body["branch"] == "Meiktila"
    assert body["original_filename"] == "scan.png"
    assert body["content_type"] == "image/png"
    assert body["size_bytes"] == len(PNG)
    assert body["status"] == "draft"
    assert body["owner_name"] == "Daw Hla"
    assert body["duplicate"] is False
    assert len(forms.documents) == 1
    assert forms.received == [body["form_id"]]
    assert list(storage.blobs.values()) == [PNG]
    assert "upload" in audit.actions()


def test_upload_records_the_owner_branch_not_the_form(users, forms) -> None:
    yangon = make_user(
        user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko", branch=Branch.YANGON
    )
    users.records[OTHER_ID] = yangon

    upload(bearer(yangon))

    assert forms.documents[0]["branch"] == "Yangon"


def test_the_same_image_twice_is_a_duplicate(forms, storage) -> None:
    first = upload(clerk_headers())
    second = upload(clerk_headers(), filename="scan-again.png")

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["form_id"] == first.json()["form_id"]
    assert len(forms.documents) == 1
    assert len(storage.blobs) == 1


def test_the_same_image_from_another_user_is_not_a_duplicate(forms) -> None:
    upload(clerk_headers())
    response = upload(other_headers())

    assert response.status_code == 201
    assert response.json()["duplicate"] is False
    assert len(forms.documents) == 2


def test_non_image_uploads_are_rejected(storage, forms) -> None:
    response = upload(clerk_headers(), b"just some text", filename="notes.txt")

    assert response.status_code == 415
    assert forms.documents == []
    assert storage.blobs == {}


def test_empty_uploads_are_rejected() -> None:
    response = upload(clerk_headers(), b"")

    assert response.status_code == 400


def test_oversize_uploads_are_rejected(monkeypatch) -> None:
    monkeypatch.setattr(forms_api, "MAX_UPLOAD_BYTES", 64)

    response = upload(clerk_headers())

    assert response.status_code == 413


def test_a_filename_is_required() -> None:
    response = client.post(
        "/api/forms", content=PNG, headers={**clerk_headers(), "Content-Type": "image/png"}
    )

    assert response.status_code == 422


def test_an_account_without_a_branch_cannot_upload(users) -> None:
    branchless = make_user(
        user_id=OTHER_ID, email="other@example.com", full_name="Ko Ko", branch=None
    )
    users.records[OTHER_ID] = branchless

    response = upload(bearer(branchless))

    assert response.status_code == 400


def test_list_scopes_rows_and_names_the_owner(forms) -> None:
    forms.documents.extend(
        [
            make_form(form_id="FRM-2026-AAAAAA"),
            make_form(
                form_id="FRM-2026-BBBBBB",
                owner_id=OTHER_ID,
                original_filename="other.png",
            ),
        ]
    )

    as_clerk = client.get("/api/forms", headers=clerk_headers()).json()
    as_admin = client.get("/api/forms", headers=admin_headers()).json()

    assert as_clerk["total"] == 1
    assert as_clerk["items"][0]["form_id"] == "FRM-2026-AAAAAA"
    assert as_admin["total"] == 2
    assert {row["owner_name"] for row in as_admin["items"]} == {"Daw Hla", "Ko Ko"}


def test_list_filters_and_searches(forms) -> None:
    forms.documents.extend(
        [
            make_form(form_id="FRM-2026-AAAAAA", original_filename="alpha.png"),
            make_form(
                form_id="FRM-2026-BBBBBB",
                branch=Branch.YANGON,
                original_filename="beta.jpg",
                content_type="image/jpeg",
                status=RecordStatus.APPROVED,
            ),
        ]
    )

    by_branch = client.get(
        "/api/forms", params={"branch": "Yangon"}, headers=admin_headers()
    ).json()
    by_status = client.get(
        "/api/forms", params={"status": "draft"}, headers=admin_headers()
    ).json()
    by_search = client.get(
        "/api/forms", params={"search": "beta"}, headers=admin_headers()
    ).json()

    assert [row["form_id"] for row in by_branch["items"]] == ["FRM-2026-BBBBBB"]
    assert by_status["total"] == 1
    assert [row["form_id"] for row in by_search["items"]] == ["FRM-2026-BBBBBB"]


def test_list_pagination(forms) -> None:
    now = datetime.now(UTC)
    forms.documents.extend(
        [
            make_form(form_id="FRM-2026-AAAAAA", created_at=now - timedelta(minutes=1)),
            make_form(form_id="FRM-2026-BBBBBB", created_at=now),
        ]
    )

    body = client.get(
        "/api/forms", params={"page": 1, "limit": 1}, headers=admin_headers()
    ).json()

    assert body["total"] == 2
    assert body["pages"] == 2
    assert [row["form_id"] for row in body["items"]] == ["FRM-2026-BBBBBB"]


def test_download_returns_the_original_bytes(forms, storage) -> None:
    document = make_form(form_id="FRM-2026-AAAAAA", size_bytes=len(PNG))
    forms.documents.append(document)
    storage.blobs[document["object_key"]] = PNG

    response = client.get("/api/forms/FRM-2026-AAAAAA/file", headers=clerk_headers())

    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-disposition"].startswith("inline")
    assert response.headers["content-length"] == str(len(PNG))
    assert response.headers["cache-control"] == "no-store"


def test_general_user_cannot_download_another_users_image(forms) -> None:
    forms.documents.append(
        make_form(form_id="FRM-2026-BBBBBB", owner_id=OTHER_ID)
    )

    response = client.get("/api/forms/FRM-2026-BBBBBB/file", headers=clerk_headers())

    assert response.status_code == 404


def test_unknown_form_image_is_not_found() -> None:
    response = client.get("/api/forms/FRM-2026-ZZZZZZ/file", headers=admin_headers())

    assert response.status_code == 404


def test_detail_returns_the_row(forms) -> None:
    forms.documents.append(make_form(form_id="FRM-2026-AAAAAA"))

    response = client.get("/api/forms/FRM-2026-AAAAAA", headers=clerk_headers())

    assert response.status_code == 200
    assert response.json()["owner_name"] == "Daw Hla"


def test_soft_delete_removes_the_row_and_is_audited(forms, audit) -> None:
    forms.documents.append(make_form(form_id="FRM-2026-AAAAAA"))

    response = client.delete("/api/forms/FRM-2026-AAAAAA", headers=clerk_headers())

    assert response.status_code == 204
    assert forms.documents == []
    assert "soft_delete" in audit.operations()
    assert client.get("/api/forms/FRM-2026-AAAAAA", headers=clerk_headers()).status_code == 404


def test_general_user_cannot_delete_another_users_form(forms, audit) -> None:
    forms.documents.append(make_form(form_id="FRM-2026-BBBBBB", owner_id=OTHER_ID))

    response = client.delete("/api/forms/FRM-2026-BBBBBB", headers=clerk_headers())

    assert response.status_code == 404
    assert audit.events == []
