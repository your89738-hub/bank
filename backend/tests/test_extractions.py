"""Encrypted extraction-draft persistence (§6 `extracted_data`, D31, D32, D34)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.core.crypto import PREFIX, DecryptionError
from app.models.customer import ExtractedFields, FieldConfidence
from app.models.enums import AccountType, Branch, IssueSeverity
from app.models.extraction import NrcDigits, ValidationIssue, ValidationReport
from app.services.extractions import (
    EXTRACTED_DATA,
    SENSITIVE_FIELDS,
    ExtractionRepository,
    decrypt_extraction,
    encrypt_extraction,
)

PLAIN_FIELDS: dict[str, Any] = {
    "full_name": "Aung Aung",
    "nrc_number": "12/ABC(N)123456",
    "date_of_birth": "1990-05-04",
    "phone_number": "09771234567",
    "address": "No. 12, Meiktila",
    "branch": "Meiktila",
    "account_type": "Savings",
    "initial_deposit": 50000,
    "form_date": "2026-12-17",
    "product_name": "Savings Plus",
    "father_name": "U Ba",
    "email": "aung@example.com",
    "passport_number": "P1234567",
    "passport_expiry_place": "Yangon",
    "visa_expiry_date": "2027-01-01",
    "permanent_address": "No. 1, Yangon",
    "sector": "Retail",
    "company_name": "Example Co",
    "designation": "Clerk",
    "minor_name": "Ma Hla",
    "minor_nrc": "14/XYZ(N)654321",
    "minor_date_of_birth": "2015-02-03",
    "minor_relationship": "Daughter",
    "nominee_name": "Daw Hla",
    "nominee_account_number": "1234567890",
    "nominee_nrc": "12/ABC(N)111222",
    "nominee_mobile": "09123456789",
    "nominee_address": "No. 2, Meiktila",
    "nominee_relationship": "Spouse",
    "introducer_name": "U Kyaw",
    "introducer_nrc": "12/ABC(N)333444",
    "introducer_account_number": "0987654321",
    "introducer_2_name": "U Zaw",
    "introducer_2_nrc": "12/ABC(N)555666",
    "introducer_2_account_number": "1122334455",
}
PLAIN_NRC = {"township": "12", "serial": "123456"}


def sample_fields(*, phone: str = "09771234567") -> ExtractedFields:
    return ExtractedFields(
        full_name="Aung Aung",
        nrc_number="12/ABC(N)123456",
        date_of_birth="1990-05-04",
        phone_number=phone,
        address="No. 12, Meiktila",
        branch=Branch.MEIKTILA,
        account_type=AccountType.SAVINGS,
        initial_deposit=50000,
    )


def sample_validation() -> ValidationReport:
    return ValidationReport(
        passed=False,
        issues=[
            ValidationIssue(
                field="full_name",
                code="human_entry_required",
                message="Full name is entered by the user at verification.",
                severity=IssueSeverity.WARNING,
            )
        ],
        missing_fields=[],
    )


class _Result:
    def __init__(self, inserted_id: str) -> None:
        self.inserted_id = inserted_id


class _FakeCollection:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []

    @staticmethod
    def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
        return all(document.get(key) == value for key, value in query.items())

    async def find_one(
        self,
        query: dict[str, Any],
        *,
        projection: dict[str, Any] | None = None,
        sort: list[tuple[str, int]] | None = None,
    ) -> dict[str, Any] | None:
        matches = [doc for doc in self.documents if self._matches(doc, query)]
        if not matches:
            return None
        if sort:
            key, direction = sort[0]
            matches.sort(key=lambda doc: doc.get(key, 0), reverse=direction < 0)
        return matches[0]

    async def insert_one(self, document: dict[str, Any]) -> _Result:
        stored = dict(document)
        stored["_id"] = f"507f1f77bcf86cd799439{len(self.documents) + 900:03d}"
        self.documents.append(stored)
        return _Result(stored["_id"])


class _FakeDatabase:
    def __init__(self) -> None:
        self.collection = _FakeCollection()

    def __getitem__(self, name: str) -> _FakeCollection:
        assert name == EXTRACTED_DATA
        return self.collection


def test_encrypt_extraction_round_trips_and_leaves_non_sensitive_values() -> None:
    encrypted_fields, encrypted_nrc = encrypt_extraction(PLAIN_FIELDS, PLAIN_NRC)

    for field in SENSITIVE_FIELDS:
        assert encrypted_fields[field].startswith(PREFIX)
        assert encrypted_fields[field] != PLAIN_FIELDS[field]
    for key in ("township", "serial"):
        assert encrypted_nrc[key].startswith(PREFIX)
        assert encrypted_nrc[key] != PLAIN_NRC[key]
    assert encrypted_fields["full_name"].startswith(PREFIX)
    assert encrypted_fields["full_name"] != PLAIN_FIELDS["full_name"]
    assert encrypted_fields["date_of_birth"].startswith(PREFIX)
    assert encrypted_fields["date_of_birth"] != PLAIN_FIELDS["date_of_birth"]
    assert encrypted_fields["initial_deposit"] == 50000
    # Helpers are immutable: the caller's dicts are not modified.
    assert PLAIN_FIELDS["phone_number"] == "09771234567"
    assert PLAIN_NRC["township"] == "12"

    decrypted_fields, decrypted_nrc = decrypt_extraction(
        encrypted_fields, encrypted_nrc
    )

    assert decrypted_fields == PLAIN_FIELDS
    assert decrypted_nrc == PLAIN_NRC


def test_encrypted_values_are_bound_to_their_field() -> None:
    encrypted_fields, encrypted_nrc = encrypt_extraction(PLAIN_FIELDS, PLAIN_NRC)

    with pytest.raises(DecryptionError):
        decrypt_extraction(
            {**encrypted_fields, "address": encrypted_fields["phone_number"]},
            encrypted_nrc,
        )
    with pytest.raises(DecryptionError):
        decrypt_extraction(
            encrypted_fields,
            {**encrypted_nrc, "serial": encrypted_nrc["township"]},
        )


def test_encrypt_and_decrypt_keep_none_and_legacy_plaintext() -> None:
    encrypted_fields, encrypted_nrc = encrypt_extraction(
        {"nrc_number": None, "phone_number": None, "address": None},
        {"township": None, "serial": None},
    )

    assert encrypted_fields == {
        "nrc_number": None,
        "phone_number": None,
        "address": None,
    }
    assert encrypted_nrc == {"township": None, "serial": None}

    legacy_fields, legacy_nrc = decrypt_extraction(
        {"phone_number": "09771234567", "address": None},
        {"serial": "123456"},
    )
    assert legacy_fields == {"phone_number": "09771234567", "address": None}
    assert legacy_nrc == {"serial": "123456"}


def test_repository_encrypts_at_rest_and_appends_attempts() -> None:
    database = _FakeDatabase()
    repository = ExtractionRepository(database)  # type: ignore[arg-type]
    saved_kwargs = {
        "form_id": "FRM-2026-ABC123",
        "confidence": FieldConfidence(phone_number=0.9, date_of_birth=0.95),
        "nrc_digits": NrcDigits(township="12", serial="123456"),
        "warnings": [],
        "validation": sample_validation(),
        "template_version": "v1-provisional",
        "engine_version": "openflow-ai-0.7.0",
        "image": {"page": {"method": "contour", "confidence": 0.97}},
        "field_boxes": {"phone_number": {"kind": "digit_cells"}},
        "timings_ms": {"preprocess": 10.0, "extract": 15.0, "total": 25.0},
    }

    async def scenario():
        first = await repository.save(fields=sample_fields(), **saved_kwargs)
        second = await repository.save(
            fields=sample_fields(phone="09123456789"), **saved_kwargs
        )
        latest = await repository.latest("FRM-2026-ABC123")
        missing = await repository.latest("FRM-2026-UNKNOWN")
        return first, second, latest, missing

    first, second, latest, missing = asyncio.run(scenario())

    assert first.attempt == 1
    assert second.attempt == 2
    assert first.fields.phone_number == "09771234567"
    assert second.fields.phone_number == "09123456789"
    assert first.fields.nrc_number == "12/ABC(N)123456"
    assert first.nrc_digits == NrcDigits(township="12", serial="123456")
    assert len(database.collection.documents) == 2

    stored = database.collection.documents[0]
    assert stored["fields"]["phone_number"].startswith(PREFIX)
    assert stored["fields"]["nrc_number"].startswith(PREFIX)
    assert stored["fields"]["address"].startswith(PREFIX)
    assert stored["fields"]["full_name"].startswith(PREFIX)
    assert stored["fields"]["date_of_birth"].startswith(PREFIX)
    assert stored["nrc_digits"]["township"].startswith(PREFIX)
    assert stored["nrc_digits"]["serial"].startswith(PREFIX)
    assert "evidence" not in stored
    assert "09771234567" not in str(stored)
    assert "12/ABC(N)123456" not in str(stored)
    assert "Aung Aung" not in str(stored)
    assert "1990-05-04" not in str(stored)

    assert latest is not None
    assert latest.attempt == 2
    assert latest.fields.phone_number == "09123456789"
    assert latest.created_at <= datetime.now(UTC)
    assert latest.warnings == []
    assert latest.validation.issues[0].code == "human_entry_required"
    assert missing is None


def test_latest_ignores_soft_deleted_extractions() -> None:
    database = _FakeDatabase()
    database.collection.documents.append(
        {
            "_id": "507f1f77bcf86cd799439998",
            "form_id": "FRM-2026-ABC123",
            "fields": {
                "full_name": None,
                "nrc_number": None,
                "date_of_birth": "1990-05-04",
                "phone_number": None,
                "address": None,
                "branch": "Meiktila",
                "account_type": "Savings",
                "initial_deposit": 50000,
            },
            "confidence": {},
            "nrc_digits": {"township": None, "serial": None},
            "warnings": [],
            "validation": {"passed": False, "issues": [], "missing_fields": []},
            "template_version": "v1-provisional",
            "engine_version": "openflow-ai-0.7.0",
            "attempt": 4,
            "image": {},
            "field_boxes": {},
            "timings_ms": {},
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
            "deleted_at": datetime.now(UTC),
        }
    )
    repository = ExtractionRepository(database)  # type: ignore[arg-type]

    assert asyncio.run(repository.latest("FRM-2026-ABC123")) is None


def test_repository_rejects_tampered_ciphertext() -> None:
    stored = {
        "_id": "507f1f77bcf86cd799439999",
        "form_id": "FRM-2026-ABC123",
        "fields": {
            "full_name": None,
            "nrc_number": None,
            "date_of_birth": "1990-05-04",
            "phone_number": "enc:v1:not-really-valid",
            "address": None,
            "branch": "Meiktila",
            "account_type": "Savings",
            "initial_deposit": 50000,
        },
        "confidence": {"phone_number": 0.9},
        "nrc_digits": {"township": None, "serial": None},
        "warnings": [],
        "validation": {"passed": False, "issues": [], "missing_fields": ["full_name"]},
        "template_version": "v1-provisional",
        "engine_version": "openflow-ai-0.7.0",
        "attempt": 1,
        "image": {},
        "field_boxes": {},
        "timings_ms": {},
        "created_at": datetime.now(UTC),
    }

    with pytest.raises(DecryptionError):
        ExtractionRepository._to_row(stored)


def test_saved_row_model_round_trip() -> None:
    row = ExtractionRepository._to_row(
        {
            "_id": "507f1f77bcf86cd799439999",
            "form_id": "FRM-2026-ABC123",
            "fields": {
                "full_name": None,
                "nrc_number": None,
                "date_of_birth": "1990-05-04",
                "phone_number": None,
                "address": None,
                "branch": "Meiktila",
                "account_type": "Savings",
                "initial_deposit": 50000,
            },
            "confidence": {"phone_number": 0.9},
            "nrc_digits": {"township": None, "serial": None},
            "warnings": ["page_frame_not_detected"],
            "validation": {"passed": False, "issues": [], "missing_fields": ["full_name"]},
            "template_version": "v1-provisional",
            "engine_version": "openflow-ai-0.7.0",
            "attempt": 3,
            "image": {"page": {"method": "contour"}},
            "field_boxes": {},
            "timings_ms": {"total": 30.5},
            "created_at": datetime.now(UTC),
        }
    )

    assert row.id == "507f1f77bcf86cd799439999"
    assert row.attempt == 3
    assert row.fields.date_of_birth == date(1990, 5, 4)
    assert row.fields.account_type is AccountType.SAVINGS
    assert row.validation.missing_fields == ["full_name"]
    assert row.timings_ms == {"total": 30.5}
