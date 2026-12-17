"""Encrypt legacy plaintext PII fields in place (D45). Idempotent — safe to re-run.

Run from `backend/`:

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\reencrypt-pii.py
    ..\\.venv\\Scripts\\python.exe ..\\scripts\\reencrypt-pii.py --dry-run

D45 extended field-level encryption to `full_name` and `date_of_birth` (customers and
extracted drafts) and to the free-text verification note. Rows written before that change
may still hold those values in plaintext; this script encrypts only plaintext string
values and leaves existing ciphertext untouched. It prints collection counts only, never
field values, and never the connection string.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from pymongo import MongoClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.crypto import FieldCipher, is_encrypted  # noqa: E402
from app.core.db import has_embedded_credentials  # noqa: E402
from app.services.customers import CUSTOMERS, ENCRYPTED_FIELDS  # noqa: E402
from app.services.extractions import (  # noqa: E402
    EXTRACTED_DATA,
    SENSITIVE_FIELDS,
    SENSITIVE_NRC_DIGIT_KEYS,
)
from app.services.verifications import (  # noqa: E402
    NOTE_AAD,
    SENSITIVE_CHANGE_FIELDS,
    VERIFICATION_LOGS,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Encrypt legacy plaintext PII fields in place (idempotent)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report how many documents would change without writing anything",
    )
    return parser.parse_args()


def _encrypt_plain(cipher: FieldCipher, aad: str, value: Any) -> Any:
    if isinstance(value, str) and not is_encrypted(value):
        return cipher.encrypt(aad, value)
    return value


def _customer_update(cipher: FieldCipher, document: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    for field in ENCRYPTED_FIELDS:
        value = document.get(field)
        encrypted = _encrypt_plain(cipher, field, value)
        if encrypted != value:
            updates[field] = encrypted
    return updates


def _extraction_update(cipher: FieldCipher, document: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    fields = document.get("fields")
    if isinstance(fields, dict):
        for field in SENSITIVE_FIELDS:
            value = fields.get(field)
            encrypted = _encrypt_plain(cipher, field, value)
            if encrypted != value:
                updates[f"fields.{field}"] = encrypted
    nrc_digits = document.get("nrc_digits")
    if isinstance(nrc_digits, dict):
        for key in SENSITIVE_NRC_DIGIT_KEYS:
            value = nrc_digits.get(key)
            encrypted = _encrypt_plain(cipher, f"nrc_digits.{key}", value)
            if encrypted != value:
                updates[f"nrc_digits.{key}"] = encrypted
    return updates


def _verification_update(cipher: FieldCipher, document: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    changes = document.get("changes")
    if isinstance(changes, list):
        rewritten: list[Any] = []
        changed = False
        for change in changes:
            if not isinstance(change, dict):
                rewritten.append(change)
                continue
            field = str(change.get("field", ""))
            item = dict(change)
            if field in SENSITIVE_CHANGE_FIELDS:
                for direction in ("previous", "corrected"):
                    value = item.get(direction)
                    encrypted = _encrypt_plain(
                        cipher, f"verification.{field}.{direction}", value
                    )
                    if encrypted != value:
                        item[direction] = encrypted
                        changed = True
            rewritten.append(item)
        if changed:
            updates["changes"] = rewritten
    note = document.get("note")
    encrypted_note = _encrypt_plain(cipher, NOTE_AAD, note)
    if encrypted_note != note:
        updates["note"] = encrypted_note
    return updates


def main() -> int:
    args = parse_args()
    if not settings.mongodb_uri:
        print("FAIL  OPENFLOW_MONGODB_URI is not set (backend/.env)")
        return 1

    try:
        cipher = FieldCipher.from_settings()
    except Exception as exc:  # noqa: BLE001 - report reason, never the key
        print(f"FAIL  encryption key is not usable: {type(exc).__name__}")
        return 1

    kwargs: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": "openflow-reencrypt-pii",
    }
    if not has_embedded_credentials():
        kwargs.update(
            username=settings.mongodb_user,
            password=settings.mongodb_password,
            authSource=settings.mongodb_auth_source,
        )

    targets = (
        (CUSTOMERS, _customer_update),
        (EXTRACTED_DATA, _extraction_update),
        (VERIFICATION_LOGS, _verification_update),
    )

    client = MongoClient(settings.mongodb_uri, **kwargs)
    try:
        client.admin.command("ping")
        database = client[settings.mongodb_db]
        print(f"database   {settings.mongodb_db}")
        for name, builder in targets:
            scanned = 0
            changed = 0
            for document in database[name].find({}):
                scanned += 1
                updates = builder(cipher, document)
                if not updates:
                    continue
                changed += 1
                if not args.dry_run:
                    database[name].update_one(
                        {"_id": document["_id"]}, {"$set": updates}
                    )
            print(f"  {name:20} scanned={scanned} changed={changed}")
    except Exception as exc:  # noqa: BLE001 - never echo connection/field details
        print(f"FAIL  {type(exc).__name__} code={getattr(exc, 'code', 'n/a')}")
        print("      check network access and backend/.env credentials")
        return 3
    finally:
        client.close()

    if args.dry_run:
        print("PASS  dry run complete; no documents were modified")
    else:
        print("PASS  legacy plaintext PII encrypted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
