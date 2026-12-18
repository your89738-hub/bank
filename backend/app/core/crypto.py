"""Field-level encryption for customer PII (§4.3, D32).

`nrc_number`, `phone_number` and `address` are stored as AES-256-GCM ciphertext:

    enc:v1:<base64 nonce>:<base64 ciphertext+tag>

The field name is bound as additional authenticated data, so a ciphertext copied from
one field to another fails to decrypt. The key lives in `OPENFLOW_FIELD_ENCRYPTION_KEY`
and never in the repository; rotate it with `scripts/new-secret.py` before production.

Encrypted values are not searchable. Lookups use `customer_id`, never a PII field, and
`nrc_number` uniqueness is enforced in the verification step, not by an index (§6.1).
"""

from __future__ import annotations

import base64
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

PREFIX = "enc:v1:"
BYTES_PREFIX = "encb:v1:"
NONCE_BYTES = 12
KEY_BYTES = 32
MAX_VALUE_LENGTH = 1000


class DecryptionError(Exception):
    """The value is not ciphertext, was tampered with, or belongs to another field."""


def generate_key() -> str:
    """Return a fresh base64 key suitable for `OPENFLOW_FIELD_ENCRYPTION_KEY`."""
    return base64.b64encode(os.urandom(KEY_BYTES)).decode("ascii")


def _decode_key(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise ValueError("OPENFLOW_FIELD_ENCRYPTION_KEY is not valid base64") from exc
    if len(key) != KEY_BYTES:
        raise ValueError(f"OPENFLOW_FIELD_ENCRYPTION_KEY must decode to {KEY_BYTES} bytes")
    return key


class FieldCipher:
    """AES-GCM cipher bound to the configured key."""

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_BYTES:
            raise ValueError(f"key must be {KEY_BYTES} bytes")
        self._aead = AESGCM(key)

    @classmethod
    def from_settings(cls) -> FieldCipher:
        settings.require_encryption_key()
        return cls(_decode_key(settings.field_encryption_key))

    def encrypt(self, field: str, value: str) -> str:
        if not isinstance(value, str):
            raise TypeError("only text fields are encrypted")
        if len(value) > MAX_VALUE_LENGTH:
            raise ValueError(f"value is longer than {MAX_VALUE_LENGTH} characters")
        if is_encrypted(value):
            return value  # never double-encrypt
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = self._aead.encrypt(nonce, value.encode("utf-8"), field.encode("utf-8"))
        return (
            f"{PREFIX}{base64.b64encode(nonce).decode('ascii')}"
            f":{base64.b64encode(ciphertext).decode('ascii')}"
        )

    def decrypt(self, field: str, value: str) -> str:
        if not is_encrypted(value):
            raise DecryptionError("value is not encrypted")
        body = value[len(PREFIX) :]
        try:
            nonce_b64, ciphertext_b64 = body.split(":", 1)
            nonce = base64.b64decode(nonce_b64, validate=True)
            ciphertext = base64.b64decode(ciphertext_b64, validate=True)
        except Exception as exc:
            raise DecryptionError("ciphertext is malformed") from exc
        try:
            plaintext = self._aead.decrypt(nonce, ciphertext, field.encode("utf-8"))
        except InvalidTag as exc:
            raise DecryptionError("ciphertext failed authentication") from exc
        return plaintext.decode("utf-8")

    def encrypt_bytes(self, context: str, value: bytes) -> str:
        """Encrypt binary data (D50 training crops) bound to a type/field context."""
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise TypeError("only bytes can be encrypted as binary")
        if not isinstance(context, str) or not context.strip():
            raise ValueError("binary encryption context is required")
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = self._aead.encrypt(
            nonce, bytes(value), context.encode("utf-8")
        )
        return (
            f"{BYTES_PREFIX}{base64.b64encode(nonce).decode('ascii')}"
            f":{base64.b64encode(ciphertext).decode('ascii')}"
        )

    def decrypt_bytes(self, context: str, value: str) -> bytes:
        if not is_encrypted_bytes(value):
            raise DecryptionError("value is not encrypted bytes")
        body = value[len(BYTES_PREFIX) :]
        try:
            nonce_b64, ciphertext_b64 = body.split(":", 1)
            nonce = base64.b64decode(nonce_b64, validate=True)
            ciphertext = base64.b64decode(ciphertext_b64, validate=True)
        except Exception as exc:
            raise DecryptionError("binary ciphertext is malformed") from exc
        try:
            return self._aead.decrypt(nonce, ciphertext, context.encode("utf-8"))
        except InvalidTag as exc:
            raise DecryptionError("binary ciphertext failed authentication") from exc

    def encrypt_or_none(self, field: str, value: str | None) -> str | None:
        return None if value is None else self.encrypt(field, value)

    def decrypt_or_none(self, field: str, value: str | None) -> str | None:
        return None if value is None else self.decrypt(field, value)


def is_encrypted(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def is_encrypted_bytes(value: object) -> bool:
    return isinstance(value, str) and value.startswith(BYTES_PREFIX)


@lru_cache
def get_cipher() -> FieldCipher:
    """Process-wide cipher. Cached so tests can call `get_cipher.cache_clear()`."""
    return FieldCipher.from_settings()
