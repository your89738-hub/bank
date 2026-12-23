"""Form upload, listing, image download and soft delete (§5 step 1, D38)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api import forms as forms_api
from app.api.deps import get_audit, get_forms, get_storage, get_training_pool, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import AuditAction, Branch, RecordStatus
from tests.fakes import (
    OTHER_ID,
    OWNER_ID,
    FakeAuditRepository,
    FakeFormRepository,
    FakeStorage,
    FakeUserRepository,
    make_admin,
    make_form,
    make_training_pool,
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
    training_consent: bool | None = None,
):
    params = {"filename": filename}
    if training_consent is not None:
        params["training_consent"] = "true" if training_consent else "false"
    return client.post(
        "/api/forms",
        params=params,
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


@pytest.fixture
def training_pool():
    return make_training_pool()


@pytest.fixture(autouse=True)
def overrides(users, forms, storage, audit, training_pool):
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_forms] = lambda: forms
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_audit] = lambda: audit
    app.dependency_overrides[get_training_pool] = lambda: training_pool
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


def test_missing_stored_scan_returns_not_found_instead_of_streaming_error(forms, storage) -> None:
    document = make_form(form_id="FRM-2026-AAAAAA")
    forms.documents.append(document)
    # The row survives but the blob was lost (for example an ephemeral Render disk).

    response = client.get("/api/forms/FRM-2026-AAAAAA/file", headers=clerk_headers())

    assert response.status_code == 404
    assert response.json()["detail"] == "The uploaded scan file is no longer available"
    assert storage.blobs == {}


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


# ------------------------------------------------------------ D50 training consent


def test_upload_training_consent_defaults_false_and_persists_explicit_true(
    forms, audit
) -> None:
    default = upload(clerk_headers())
    assert default.status_code == 201
    assert default.json()["training_consent"] is False

    opted_in = upload(
        other_headers(),
        data=PNG + b"other",
        filename="other.png",
        training_consent=True,
    )
    assert opted_in.status_code == 201
    assert opted_in.json()["training_consent"] is True
    assert forms.documents[1]["training_consent"] is True

    listed = client.get("/api/forms", headers=clerk_headers()).json()
    assert listed["items"][0]["training_consent"] is False
    admin_list = client.get("/api/forms", headers=admin_headers()).json()
    by_owner = {row["owner_id"]: row["training_consent"] for row in admin_list["items"]}
    assert by_owner == {OWNER_ID: False, OTHER_ID: True}


def test_owner_withdraws_training_consent_and_samples_are_erased(
    forms, training_pool, audit
) -> None:
    response = upload(clerk_headers(), training_consent=True)
    form_id = response.json()["form_id"]
    asyncio.run(
        training_pool.add_candidates(
            owner_id=OWNER_ID,
            form_id=form_id,
            candidates=[
                {
                    "field": "full_name",
                    "kind": "handwriting",
                    "label": "Aung Aung",
                    "crop_png": b"\x89PNG\r\n\x1a\ncrop",
                }
            ],
        )
    )
    assert asyncio.run(training_pool.stats())["total"] == 1

    withdrawn = client.delete(
        f"/api/forms/{form_id}/training-consent", headers=clerk_headers()
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {
        "form_id": form_id,
        "training_consent": False,
        "erased_samples": 1,
    }
    assert forms.documents[0]["training_consent"] is False
    assert asyncio.run(training_pool.stats())["total"] == 0
    event = next(
        item
        for item in audit.events
        if item["action"] is AuditAction.TRAINING
        and item["detail"].get("operation") == "withdraw_consent"
    )
    assert event["actor_id"] == OWNER_ID
    assert event["detail"]["erased_samples"] == 1
    assert "Aung Aung" not in json.dumps(event["detail"])


def test_training_consent_withdrawal_is_owner_only(forms, training_pool) -> None:
    form_id = upload(clerk_headers(), training_consent=True).json()["form_id"]
    assert (
        client.delete(
            f"/api/forms/{form_id}/training-consent", headers=other_headers()
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/forms/{form_id}/training-consent", headers=admin_headers()
        ).status_code
        == 403
    )
    assert (
        client.delete(
            "/api/forms/FRM-2026-MISSING/training-consent", headers=clerk_headers()
        ).status_code
        == 404
    )
    assert forms.documents[0]["training_consent"] is True
    assert (
        client.delete(
            f"/api/forms/{form_id}/training-consent", headers=clerk_headers()
        ).status_code
        == 200
    )


def test_training_consent_withdrawal_reports_audit_without_pii(audit) -> None:
    form_id = upload(clerk_headers(), training_consent=False).json()["form_id"]
    response = client.delete(
        f"/api/forms/{form_id}/training-consent", headers=clerk_headers()
    )
    assert response.status_code == 200
    assert response.json()["erased_samples"] == 0
    event = audit.events[-1]
    assert event["action"] is AuditAction.TRAINING
    assert event["detail"] == {
        "operation": "withdraw_consent",
        "training_consent": False,
        "erased_samples": 0,
    }


# ------------------------------------------------------------ D55 multi-page forms


def append_page(
    headers: dict[str, str],
    form_id: str,
    data: bytes = PNG + b"page-2",
    *,
    filename: str = "page-04.png",
):
    return client.post(
        f"/api/forms/{form_id}/pages",
        params={"filename": filename},
        content=data,
        headers={**headers, "Content-Type": "application/octet-stream"},
    )


def test_append_page_keeps_one_form_with_two_pages(forms, storage, audit) -> None:
    form_id = upload(clerk_headers()).json()["form_id"]

    response = append_page(clerk_headers(), form_id)

    assert response.status_code == 201
    body = response.json()
    assert body["form_id"] == form_id
    assert body["page_count"] == 2
    assert [page["index"] for page in body["pages"]] == [0, 1]
    assert body["pages"][0]["original_filename"] == "scan.png"
    assert body["pages"][1]["original_filename"] == "page-04.png"
    assert len(forms.documents) == 1
    assert len(forms.documents[0]["pages"]) == 1

    primary = client.get(f"/api/forms/{form_id}/file", headers=clerk_headers())
    page_zero = client.get(f"/api/forms/{form_id}/pages/0/file", headers=clerk_headers())
    second = client.get(f"/api/forms/{form_id}/pages/1/file", headers=clerk_headers())
    assert primary.content == PNG
    assert page_zero.content == PNG
    assert second.content == PNG + b"page-2"
    assert second.headers["cache-control"] == "no-store"
    assert second.headers["content-type"] == "image/png"
    assert (
        client.get(f"/api/forms/{form_id}/pages/2/file", headers=clerk_headers()).status_code
        == 404
    )
    event = next(
        item
        for item in audit.events
        if item["detail"].get("operation") == "append_page"
    )
    assert event["entity_id"] == form_id
    assert event["detail"]["page_index"] == 1
    assert event["detail"]["page_count"] == 2
    assert "page-04.png" not in json.dumps(event["detail"])


def test_only_the_owner_can_append_a_page(forms) -> None:
    form_id = upload(clerk_headers()).json()["form_id"]

    assert append_page(other_headers(), form_id).status_code == 404
    assert append_page(admin_headers(), form_id).status_code == 403
    assert append_page(clerk_headers(), "FRM-2026-MISSING").status_code == 404
    assert forms.documents[0].get("pages", []) == []


def test_append_page_rejects_duplicates_and_closed_forms(forms) -> None:
    form_id = upload(clerk_headers()).json()["form_id"]

    assert append_page(clerk_headers(), form_id, PNG).status_code == 409
    assert append_page(clerk_headers(), form_id).status_code == 201
    assert append_page(clerk_headers(), form_id).status_code == 409

    forms.documents[0]["status"] = RecordStatus.APPROVED.value
    assert append_page(clerk_headers(), form_id, PNG + b"closed").status_code == 409


def test_append_page_enforces_the_page_limit(forms) -> None:
    form_id = upload(clerk_headers()).json()["form_id"]

    for index in range(3):
        assert append_page(clerk_headers(), form_id, PNG + bytes([index])).status_code == 201

    body = client.get(f"/api/forms/{form_id}", headers=clerk_headers()).json()
    assert body["page_count"] == 4
    assert append_page(clerk_headers(), form_id, PNG + b"too-many").status_code == 409


def test_append_page_validates_the_upload_like_the_primary(storage, monkeypatch) -> None:
    form_id = upload(clerk_headers()).json()["form_id"]

    assert append_page(clerk_headers(), form_id, b"not an image").status_code == 415
    assert append_page(clerk_headers(), form_id, b"").status_code == 400
    monkeypatch.setattr(forms_api, "MAX_UPLOAD_BYTES", 64)
    assert append_page(clerk_headers(), form_id, PNG * 4).status_code == 413
