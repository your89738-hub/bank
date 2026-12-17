"""Encryption helpers and identifiers for the verification write path (D32, D34)."""

from __future__ import annotations

import re

from app.core.crypto import is_encrypted
from app.models.enums import AccountType, Branch
from app.services.customers import (
    ENCRYPTED_FIELDS,
    decrypt_customer_fields,
    encrypt_customer_fields,
    new_customer_id,
)
from app.services.verifications import decrypt_changes, encrypt_changes

PLAIN = {
    "full_name": "Aung Aung",
    "nrc_number": "12/ABC(N)123456",
    "date_of_birth": "1990-05-04",
    "phone_number": "09771234567",
    "address": "No. 12, Meiktila",
    "branch": Branch.MEIKTILA.value,
    "account_type": AccountType.SAVINGS.value,
    "initial_deposit": 50000,
}


def test_customer_id_is_a_business_identifier() -> None:
    first = new_customer_id()
    second = new_customer_id()

    assert re.fullmatch(r"CUS-\d{4}-[0-9A-Z]{6}", first)
    assert first != second


def test_sensitive_customer_fields_are_encrypted_before_insert() -> None:
    encrypted = encrypt_customer_fields(PLAIN)

    assert is_encrypted(encrypted["nrc_number"])
    assert is_encrypted(encrypted["phone_number"])
    assert is_encrypted(encrypted["address"])
    assert encrypted["full_name"] == "Aung Aung"
    assert encrypted["date_of_birth"] == "1990-05-04"
    assert encrypted["initial_deposit"] == 50000
    assert decrypt_customer_fields(encrypted) == PLAIN
    for field in ENCRYPTED_FIELDS:
        assert "12/ABC" not in encrypted[field]
        assert "0977" not in encrypted[field]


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
    assert encrypted[1] == changes[1]
    assert decrypt_changes(encrypted) == changes


def test_changes_with_different_fields_use_different_aad() -> None:
    changes = [
        {"field": "phone_number", "previous": "09770000000", "corrected": "09771234567"},
        {"field": "address", "previous": "Old", "corrected": "New"},
    ]

    encrypted = encrypt_changes(changes)

    assert encrypted[0]["corrected"] != encrypted[1]["corrected"]
    assert decrypt_changes(encrypted) == changes
