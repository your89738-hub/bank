"""Legacy PII re-encryption script helpers (D45). No database is touched."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from app.core.crypto import FieldCipher, is_encrypted
from app.services.customers import decrypt_customer_fields, encrypt_customer_fields
from app.services.verifications import decrypt_changes, decrypt_note, encrypt_changes

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reencrypt-pii.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("reencrypt_pii", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cipher() -> FieldCipher:
    return FieldCipher.from_settings()


def test_customer_plaintext_fields_are_encrypted_once() -> None:
    module = load_script()
    legacy = {
        "customer_id": "CUS-2026-ABC123",
        "full_name": "Aung Aung",
        "nrc_number": cipher().encrypt("nrc_number", "12/ABC(N)123456"),
        "date_of_birth": "1990-05-04",
        "phone_number": "09771234567",
        "address": "No. 12, Meiktila",
        "branch": "Meiktila",
        "account_type": "Savings",
        "initial_deposit": 50000,
    }
    updates = module._customer_update(cipher(), legacy)

    assert set(updates) == {"full_name", "date_of_birth", "phone_number", "address"}
    assert "nrc_number" not in updates
    assert all(is_encrypted(value) for value in updates.values())
    assert "Aung Aung" not in str(updates)
    assert "1990-05-04" not in str(updates)
    # Applying the update and running again is a no-op (idempotent).
    updated = {**legacy, **updates}
    assert module._customer_update(cipher(), updated) == {}
    assert decrypt_customer_fields(updated)["full_name"] == "Aung Aung"


def test_extraction_and_verification_legacy_fields_are_encrypted_once() -> None:
    module = load_script()
    crypto = cipher()
    extraction = {
        "fields": {
            "full_name": "Aung Aung",
            "nrc_number": crypto.encrypt("nrc_number", "12/ABC(N)123456"),
            "date_of_birth": "1990-05-04",
            "phone_number": "09771234567",
            "address": "No. 12, Meiktila",
            "branch": "Meiktila",
        },
        "nrc_digits": {
            "township": crypto.encrypt("nrc_digits.township", "12"),
            "serial": "123456",
        },
    }

    updates = module._extraction_update(crypto, extraction)

    assert set(updates) == {
        "fields.full_name",
        "fields.date_of_birth",
        "fields.phone_number",
        "fields.address",
        "nrc_digits.serial",
    }
    assert is_encrypted(updates["fields.full_name"])
    assert "Aung Aung" not in str(updates)
    updated_extraction = {
        "fields": {**extraction["fields"]},
        "nrc_digits": extraction["nrc_digits"],
    }
    for key in ("full_name", "date_of_birth", "phone_number", "address"):
        updated_extraction["fields"][key] = updates[f"fields.{key}"]
    updated_extraction["nrc_digits"]["serial"] = updates["nrc_digits.serial"]
    assert module._extraction_update(crypto, updated_extraction) == {}

    legacy_changes = [
        {"field": "full_name", "previous": "Aung", "corrected": "Aung Aung"},
        {
            "field": "phone_number",
            "previous": crypto.encrypt("verification.phone_number.previous", "09770000000"),
            "corrected": "09771234567",
        },
    ]
    verification = {
        "changes": legacy_changes,
        "note": "Call branch before noon",
    }

    verification_updates = module._verification_update(crypto, verification)

    assert set(verification_updates) == {"changes", "note"}
    assert "Aung Aung" not in str(verification_updates)
    assert "Call branch" not in verification_updates["note"]
    updated_verification = {**verification, **verification_updates}
    assert module._verification_update(crypto, updated_verification) == {}
    decrypted = decrypt_changes(updated_verification["changes"])
    assert decrypted[0] == {
        "field": "full_name",
        "previous": "Aung",
        "corrected": "Aung Aung",
    }
    assert decrypt_note(updated_verification["note"]) == "Call branch before noon"
    # Already-encrypted change values are left untouched; plaintext ones are encrypted.
    assert (
        updated_verification["changes"][1]["previous"]
        == legacy_changes[1]["previous"]
    )
    assert is_encrypted(updated_verification["changes"][1]["corrected"])
    assert "09771234567" not in str(updated_verification)


def test_encryption_helpers_are_idempotent() -> None:
    once = encrypt_customer_fields({"full_name": "Aung Aung"})
    twice = encrypt_customer_fields(once)
    assert twice == once
    changes = [{"field": "full_name", "previous": None, "corrected": "Aung Aung"}]
    once_changes = encrypt_changes(changes)
    assert encrypt_changes(once_changes) == once_changes
