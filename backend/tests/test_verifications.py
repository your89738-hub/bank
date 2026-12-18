"""Encryption helpers and identifiers for the verification write path (D32, D34)."""

from __future__ import annotations

import re

import pytest

from app.core.crypto import DecryptionError, get_cipher, is_encrypted
from app.models.enums import AccountType, Branch
from app.services.customers import (
    ENCRYPTED_FIELDS,
    decrypt_customer_fields,
    encrypt_customer_fields,
    new_customer_id,
)
from app.services.verifications import (
    SENSITIVE_CHANGE_FIELDS,
    decrypt_changes,
    decrypt_note,
    encrypt_changes,
    encrypt_note,
)

PLAIN = {
    "full_name": "Aung Aung",
    "nrc_number": "12/ABC(N)123456",
    "date_of_birth": "1990-05-04",
    "phone_number": "09771234567",
    "address": "No. 12, Meiktila",
    "branch": Branch.MEIKTILA.value,
    "account_type": AccountType.SAVINGS.value,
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


def test_customer_id_is_a_business_identifier() -> None:
    first = new_customer_id()
    second = new_customer_id()

    assert re.fullmatch(r"CUS-\d{4}-[0-9A-Z]{6}", first)
    assert first != second


def test_sensitive_customer_fields_are_encrypted_before_insert() -> None:
    encrypted = encrypt_customer_fields(PLAIN)

    assert encrypted["initial_deposit"] == 50000
    assert decrypt_customer_fields(encrypted) == PLAIN
    for field in ENCRYPTED_FIELDS:
        assert is_encrypted(encrypted[field])
    assert encrypted["full_name"] != PLAIN["full_name"]
    assert encrypted["nrc_number"] != PLAIN["nrc_number"]
    assert encrypted["email"] != PLAIN["email"]
    assert encrypted["nominee_nrc"] != PLAIN["nominee_nrc"]
    for plaintext in ("Aung Aung", "12/ABC(N)123456", "1990-05-04", "09771234567", "No. 12"):
        assert plaintext not in str(encrypted)


def test_encrypting_none_values_is_safe() -> None:
    encrypted = encrypt_customer_fields({**PLAIN, "nrc_number": None, "address": None})

    assert encrypted["nrc_number"] is None
    assert encrypted["address"] is None
    assert decrypt_customer_fields(encrypted)["phone_number"] == "09771234567"


def test_sensitive_corrections_are_encrypted_in_the_verification_log() -> None:
    changes = [
        {
            "field": "phone_number",
            "previous": "09770000000",
            "corrected": "09771234567",
        },
        {
            "field": "full_name",
            "previous": None,
            "corrected": "Aung Aung",
        },
    ]

    encrypted = encrypt_changes(changes)

    assert is_encrypted(encrypted[0]["previous"])
    assert is_encrypted(encrypted[0]["corrected"])
    assert encrypted[0]["previous"] != encrypted[0]["corrected"]
    assert encrypted[1]["field"] == "full_name"
    assert encrypted[1]["previous"] is None
    assert is_encrypted(encrypted[1]["corrected"])
    assert "Aung Aung" not in str(encrypted)
    assert decrypt_changes(encrypted) == changes


def test_changes_with_different_fields_use_different_aad() -> None:
    changes = [
        {"field": "phone_number", "previous": "09770000000", "corrected": "09771234567"},
        {"field": "address", "previous": "Old", "corrected": "New"},
    ]

    encrypted = encrypt_changes(changes)

    assert encrypted[0]["corrected"] != encrypted[1]["corrected"]
    assert decrypt_changes(encrypted) == changes


def test_full_name_and_date_of_birth_are_sensitive_change_fields() -> None:
    assert "full_name" in SENSITIVE_CHANGE_FIELDS
    assert "date_of_birth" in SENSITIVE_CHANGE_FIELDS
    changes = [
        {"field": "full_name", "previous": "Aung", "corrected": "Aung Aung"},
        {"field": "date_of_birth", "previous": "1990-05-04", "corrected": "1990-05-05"},
    ]

    encrypted = encrypt_changes(changes)

    assert all(
        is_encrypted(change[direction])
        for change in encrypted
        for direction in ("previous", "corrected")
    )
    assert decrypt_changes(encrypted) == changes


def test_verification_note_is_encrypted_and_legacy_plaintext_passes_through() -> None:
    note = encrypt_note("NRC card is slightly damaged")

    assert note is not None and is_encrypted(note)
    assert "damaged" not in note
    assert decrypt_note(note) == "NRC card is slightly damaged"
    assert decrypt_note("legacy plaintext note") == "legacy plaintext note"
    assert decrypt_note(None) is None
    assert encrypt_note(None) is None
    with pytest.raises(DecryptionError):
        get_cipher().decrypt("verification.other", note)
