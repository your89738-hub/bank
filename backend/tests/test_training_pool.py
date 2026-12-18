"""D50 consent-gated training pool: validation, encryption, review, erasure."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.core.crypto import DecryptionError
from app.models.enums import TrainingSampleStatus
from app.services.training_pool import (
    TrainingSampleConflictError,
    TrainingSampleNotFoundError,
    TrainingSampleValidationError,
    decrypt_crop,
    decrypt_label,
    encrypt_crop,
    encrypt_label,
    validate_candidate,
)
from tests.fakes import make_training_pool

PNG = b"\x89PNG\r\n\x1a\n" + b"crop-bytes"
NOW = datetime(2026, 12, 18, tzinfo=UTC)


def candidate(**overrides):
    value = {
        "field": "full_name",
        "kind": "handwriting",
        "label": "Aung Aung",
        "crop_png": PNG,
    }
    value.update(overrides)
    return value


def test_validate_candidate_accepts_valid_and_rejects_bad_shapes(monkeypatch):
    assert validate_candidate(candidate())["crop_png"] == PNG
    assert validate_candidate(candidate(field="date_of_birth", kind="digit", label="4"))
    assert validate_candidate(candidate(field="account_type", kind="checkbox", label="Savings"))
    for bad in (
        "not a dict",
        candidate(field=""),
        candidate(kind="other"),
        candidate(field="phone_number"),
        candidate(label=""),
        candidate(label="x" * 301),
        candidate(kind="digit", field="date_of_birth", label="12"),
        candidate(crop_png=b"plain"),
        candidate(crop_png=b""),
    ):
        with pytest.raises(TrainingSampleValidationError):
            validate_candidate(bad)
    monkeypatch.setattr("app.services.training_pool.settings.training_max_crop_bytes", 4)
    with pytest.raises(TrainingSampleValidationError):
        validate_candidate(candidate())


def test_label_and_crop_are_encrypted_and_context_bound() -> None:
    label = encrypt_label("full_name", "Aung Aung")
    crop = encrypt_crop("full_name", PNG)
    assert "Aung Aung" not in label
    assert label.startswith("encb:v1:")
    assert crop.startswith("encb:v1:")
    assert decrypt_label("full_name", label) == "Aung Aung"
    assert decrypt_crop("full_name", crop) == PNG
    with pytest.raises(DecryptionError):
        decrypt_label("address", label)
    with pytest.raises(DecryptionError):
        decrypt_crop("address", crop)


def test_repository_stores_encrypted_pending_samples_and_skips_duplicates() -> None:
    pool = make_training_pool()
    rows = asyncio.run(
        pool.add_candidates(
            owner_id="owner-1",
            form_id="FRM-2026-ABC123",
            candidates=[
                candidate(),
                candidate(),
                candidate(field="date_of_birth", kind="digit", label="4"),
            ],
            now=NOW,
        )
    )
    assert len(rows) == 2
    assert {row.status for row in rows} == {TrainingSampleStatus.PENDING}
    assert all(row.expires_at == NOW + timedelta(days=180) for row in rows)
    raw = pool._collection.docs  # type: ignore[attr-defined]
    stored = [doc for doc in raw if doc["form_id"] == "FRM-2026-ABC123"]
    assert len(stored) == 2
    for doc in stored:
        assert "Aung Aung" not in doc["label_encrypted"]
        assert doc["crop_encrypted"].startswith("encb:v1:")
        assert doc["crop_size_bytes"] == len(PNG)
    assert asyncio.run(pool.add_candidates(
        owner_id="owner-1", form_id="FRM-2026-ABC123", candidates=[candidate()], now=NOW
    )) == []


def test_review_stats_and_errors() -> None:
    pool = make_training_pool()
    rows = asyncio.run(
        pool.add_candidates(
            owner_id="owner-1",
            form_id="FRM-2026-ABC123",
            candidates=[
                candidate(),
                candidate(field="address", label="No. 12"),
                candidate(field="date_of_birth", kind="digit", label="4"),
            ],
            now=NOW,
        )
    )
    approved = asyncio.run(
        pool.review(
            rows[0].sample_id,
            reviewer_id="admin-1",
            decision=TrainingSampleStatus.APPROVED,
            now=NOW,
        )
    )
    assert approved.status is TrainingSampleStatus.APPROVED
    assert approved.reviewer_id == "admin-1"
    rejected = asyncio.run(
        pool.review(
            rows[1].sample_id,
            reviewer_id="admin-1",
            decision=TrainingSampleStatus.REJECTED,
            now=NOW,
        )
    )
    assert rejected.status is TrainingSampleStatus.REJECTED
    with pytest.raises(TrainingSampleConflictError):
        asyncio.run(
            pool.review(rows[0].sample_id, reviewer_id="admin-1", decision=TrainingSampleStatus.APPROVED)
        )
    with pytest.raises(TrainingSampleNotFoundError):
        asyncio.run(
            pool.review("SMP-missing", reviewer_id="admin-1", decision=TrainingSampleStatus.APPROVED)
        )
    with pytest.raises(TrainingSampleValidationError):
        asyncio.run(
            pool.review(rows[0].sample_id, reviewer_id="admin-1", decision=TrainingSampleStatus.PENDING)
        )
    stats = asyncio.run(pool.stats(now=NOW))
    assert stats["total"] == 3
    assert stats["approved"] == 1
    assert stats["rejected"] == 1
    assert stats["pending"] == 1
    assert stats["expired"] == 0
    assert stats["by_kind"]["handwriting"] == 2
    assert stats["by_kind"]["digit"] == 1
    assert stats["crop_bytes"] == 3 * len(PNG)
    listed, total = asyncio.run(
        pool.list_samples(status=TrainingSampleStatus.APPROVED, now=NOW)
    )
    assert total == 1 and listed[0].sample_id == rows[0].sample_id


def test_export_only_approved_non_expired_and_erasure_purge() -> None:
    pool = make_training_pool()
    old = NOW - timedelta(days=200)
    rows = asyncio.run(
        pool.add_candidates(
            owner_id="owner-1", form_id="FRM-2026-ABC123", candidates=[candidate()], now=NOW
        )
    )
    expired_rows = asyncio.run(
        pool.add_candidates(
            owner_id="owner-1",
            form_id="FRM-2026-OLD123",
            candidates=[candidate()],
            now=old,
        )
    )
    assert expired_rows
    asyncio.run(
        pool.review(rows[0].sample_id, reviewer_id="admin-1", decision=TrainingSampleStatus.APPROVED, now=NOW)
    )
    asyncio.run(
        pool.review(expired_rows[0].sample_id, reviewer_id="admin-1", decision=TrainingSampleStatus.APPROVED, now=old)
    )
    exported = asyncio.run(pool.export_approved(now=NOW))
    assert len(exported) == 1
    assert exported[0].label == "Aung Aung"
    assert exported[0].crop_png == PNG
    # Expired row was hard-purged by export.
    assert asyncio.run(pool.stats(now=NOW))["total"] == 1

    second = asyncio.run(
        pool.add_candidates(
            owner_id="owner-2", form_id="FRM-2026-OWN999", candidates=[candidate()], now=NOW
        )
    )
    assert asyncio.run(pool.withdraw_for_form("owner-2", "FRM-2026-OWN999")) == 1
    assert asyncio.run(pool.withdraw_for_form("owner-2", "FRM-2026-OWN999")) == 0
    assert second
    assert asyncio.run(pool.erase_form("FRM-2026-ABC123")) == 1
    assert asyncio.run(pool.purge_expired(now=NOW + timedelta(days=999))) == 0
