"""Field-level encryption tests (D32). No network, no database."""

from __future__ import annotations

import base64

import pytest

from app.core.crypto import (
    PREFIX,
    DecryptionError,
    FieldCipher,
    generate_key,
    get_cipher,
    is_encrypted,
    is_encrypted_bytes,
)

KEY = b"openflow-test-key-32-bytes-long!"


@pytest.fixture
def cipher() -> FieldCipher:
    return FieldCipher(KEY)


def test_round_trip(cipher: FieldCipher) -> None:
    encrypted = cipher.encrypt("phone_number", "09771234567")

    assert encrypted != "09771234567"
    assert encrypted.startswith(PREFIX)
    assert cipher.decrypt("phone_number", encrypted) == "09771234567"


def test_ciphertext_differs_every_time(cipher: FieldCipher) -> None:
    first = cipher.encrypt("address", "No. 12, Meiktila")
    second = cipher.encrypt("address", "No. 12, Meiktila")

    assert first != second


def test_ciphertext_is_bound_to_its_field(cipher: FieldCipher) -> None:
    """Copying a ciphertext into another field must fail, not silently decrypt."""
    encrypted = cipher.encrypt("nrc_number", "12/ABC(N)123456")

    with pytest.raises(DecryptionError):
        cipher.decrypt("phone_number", encrypted)


def test_tampered_ciphertext_is_rejected(cipher: FieldCipher) -> None:
    encrypted = cipher.encrypt("address", "No. 12, Meiktila")
    prefix, nonce, body = encrypted.rsplit(":", 2)
    tampered = f"{prefix}:{nonce}:{body[:-4]}AAAA"

    with pytest.raises(DecryptionError):
        cipher.decrypt("address", tampered)


def test_plaintext_is_not_mistaken_for_ciphertext(cipher: FieldCipher) -> None:
    with pytest.raises(DecryptionError):
        cipher.decrypt("address", "No. 12, Meiktila")


def test_already_encrypted_value_is_not_double_encrypted(cipher: FieldCipher) -> None:
    once = cipher.encrypt("address", "No. 12, Meiktila")

    assert cipher.encrypt("address", once) == once


def test_unicode_survives_the_round_trip(cipher: FieldCipher) -> None:
    value = "မန္တလေး"

    assert cipher.decrypt("address", cipher.encrypt("address", value)) == value


def test_none_helpers(cipher: FieldCipher) -> None:
    assert cipher.encrypt_or_none("address", None) is None
    assert cipher.decrypt_or_none("address", None) is None


def test_generated_key_is_valid() -> None:
    raw = base64.b64decode(generate_key())

    assert len(raw) == 32
    FieldCipher(raw)


def test_short_key_is_refused() -> None:
    with pytest.raises(ValueError):
        FieldCipher(b"too-short")


def test_is_encrypted() -> None:
    assert is_encrypted(f"{PREFIX}abc:def") is True
    assert is_encrypted("plain") is False
    assert is_encrypted(None) is False


def test_cipher_from_settings_uses_the_configured_key() -> None:
    cipher = get_cipher()
    encrypted = cipher.encrypt("address", "No. 12, Meiktila")

    assert get_cipher().decrypt("address", encrypted) == "No. 12, Meiktila"


def test_binary_round_trip_and_context_binding(cipher: FieldCipher) -> None:
    crop = b"\x89PNG\r\n\x1a\n" + bytes(range(32))
    encrypted = cipher.encrypt_bytes("training.crop.full_name", crop)

    assert encrypted.startswith("encb:v1:")
    assert is_encrypted_bytes(encrypted) is True
    assert cipher.decrypt_bytes("training.crop.full_name", encrypted) == crop
    with pytest.raises(DecryptionError):
        cipher.decrypt_bytes("training.crop.address", encrypted)
    with pytest.raises(DecryptionError):
        cipher.decrypt_bytes("training.crop.full_name", encrypted[:-4] + "AAAA")
    with pytest.raises(DecryptionError):
        cipher.decrypt_bytes("training.crop.full_name", "plain")
    with pytest.raises(TypeError):
        cipher.encrypt_bytes("x", "text")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        cipher.encrypt_bytes(" ", b"x")
