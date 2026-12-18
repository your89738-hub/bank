"""Administrator-only D50 training API and no-PII audit/export checks."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_audit, get_training_pool, get_users
from app.core.security import create_access_token
from app.main import app
from app.models.enums import TrainingSampleStatus
from tests.fakes import (
    OTHER_ID,
    FakeAuditRepository,
    FakeUserRepository,
    make_admin,
    make_training_pool,
    make_user,
)

client = TestClient(app)
PNG = b"\x89PNG\r\n\x1a\n" + b"api-crop"


def bearer(record) -> dict[str, str]:
    token = create_access_token(
        user_id=record.id, role=record.role.value, token_version=record.token_version
    ).token
    return {"Authorization": f"Bearer {token}"}


def clerk_headers() -> dict[str, str]:
    return bearer(make_user())


def admin_headers() -> dict[str, str]:
    return bearer(make_admin())


@pytest.fixture
def audit() -> FakeAuditRepository:
    return FakeAuditRepository()


@pytest.fixture
def pool():
    return make_training_pool()


@pytest.fixture(autouse=True)
def overrides(audit, pool):
    users = FakeUserRepository(
        make_user(),
        make_admin(),
        make_user(user_id=OTHER_ID, email="other@example.com"),
    )
    app.dependency_overrides[get_users] = lambda: users
    app.dependency_overrides[get_audit] = lambda: audit
    app.dependency_overrides[get_training_pool] = lambda: pool
    yield
    app.dependency_overrides.clear()


def seed(pool, *, owner_id: str = "owner-1", form_id: str = "FRM-2026-ABC123") -> str:
    rows = asyncio.run(
        pool.add_candidates(
            owner_id=owner_id,
            form_id=form_id,
            candidates=[
                {
                    "field": "full_name",
                    "kind": "handwriting",
                    "label": "Aung Aung",
                    "crop_png": PNG,
                }
            ],
        )
    )
    return rows[0].sample_id


def test_training_routes_require_admin() -> None:
    assert client.get("/api/training/stats").status_code == 401
    assert client.get("/api/training/stats", headers=clerk_headers()).status_code == 403
    assert client.get("/api/training/export", headers=clerk_headers()).status_code == 403
    assert client.get("/api/training/stats", headers=admin_headers()).status_code == 200


def test_stats_list_review_filter_and_conflicts(pool, audit) -> None:
    sample_id = seed(pool)
    stats = client.get("/api/training/stats", headers=admin_headers()).json()
    assert stats["total"] == 1
    assert stats["pending"] == 1
    assert stats["capture_enabled"] is True
    page = client.get(
        "/api/training/samples", params={"status": "pending"}, headers=admin_headers()
    ).json()
    assert page["total"] == 1
    assert page["items"][0]["sample_id"] == sample_id
    assert "label" not in page["items"][0]
    assert "crop" not in page["items"][0]

    response = client.post(
        f"/api/training/samples/{sample_id}/review",
        json={"decision": "approve"},
        headers=admin_headers(),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert client.post(
        f"/api/training/samples/{sample_id}/review",
        json={"decision": "reject"},
        headers=admin_headers(),
    ).status_code == 409
    assert client.post(
        "/api/training/samples/SMP-missing/review",
        json={"decision": "approve"},
        headers=admin_headers(),
    ).status_code == 404
    events = [event for event in audit.events if event["action"].value == "training"]
    assert len(events) == 1
    serialized = json.dumps(events[0]["detail"])
    assert sample_id in serialized
    assert "Aung Aung" not in serialized
    assert "crop" not in serialized.lower()


def test_export_zip_contains_approved_only_and_no_pii_in_audit(pool, audit) -> None:
    approved_id = seed(pool)
    rejected_id = seed(pool, form_id="FRM-2026-OTHER1")
    asyncio.run(
        pool.review(
            approved_id,
            reviewer_id="admin-1",
            decision=TrainingSampleStatus.APPROVED,
        )
    )
    asyncio.run(
        pool.review(
            rejected_id,
            reviewer_id="admin-1",
            decision=TrainingSampleStatus.REJECTED,
        )
    )
    response = client.get("/api/training/export", headers=admin_headers())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert names == {"manifest.jsonl", f"crops/{approved_id}.png"}
        assert archive.read(f"crops/{approved_id}.png") == PNG
        manifest = [json.loads(line) for line in archive.read("manifest.jsonl").decode().splitlines()]
        assert manifest == [
            {
                "sample_id": approved_id,
                "form_id": "FRM-2026-ABC123",
                "field": "full_name",
                "kind": "handwriting",
                "label": "Aung Aung",
                "crop": f"crops/{approved_id}.png",
            }
        ]
    export_event = next(
        event for event in audit.events if event["detail"].get("operation") == "export"
    )
    serialized = json.dumps(export_event["detail"])
    assert "Aung Aung" not in serialized
    assert "crop" not in serialized.lower()
    assert export_event["action"].value == "training"


def test_purge_and_erase_endpoints(pool, audit) -> None:
    seed(pool)
    erased = client.delete("/api/training/erase/FRM-2026-ABC123", headers=admin_headers())
    assert erased.status_code == 200
    assert erased.json() == {"count": 1}
    assert asyncio.run(pool.stats())["total"] == 0
    purged = client.post("/api/training/purge", headers=admin_headers())
    assert purged.status_code == 200
    assert purged.json() == {"count": 0}
    operations = [event["detail"].get("operation") for event in audit.events]
    assert "erase" in operations and "purge" in operations
