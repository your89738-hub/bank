"""Count-only inspection of the D50 consent-gated training pool.

Run it from `backend/` so `.env` is found (or in the backend environment where
`OPENFLOW_MONGODB_URI` is set):

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\check-training-pool.py

It reads only metadata fields (`status`, `kind`, `expires_at`) from
`training_samples`, never labels or crop bytes, and never prints the connection
string, username or password.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

PROJECTION = {"_id": 0, "status": 1, "kind": 1, "expires_at": 1}


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def summarise_documents(
    documents: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return active/expired counts by status and kind (no PII fields)."""
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    statuses: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    approved_kinds: Counter[str] = Counter()
    expired = 0
    for document in documents:
        expires_at = _as_utc(document.get("expires_at"))
        if expires_at is not None and expires_at <= moment:
            expired += 1
            continue
        status = str(document.get("status", ""))
        kind = str(document.get("kind", ""))
        statuses[status] += 1
        kinds[kind] += 1
        if status == "approved":
            approved_kinds[kind] += 1
    active = sum(statuses.values())
    return {
        "total_documents": len(documents),
        "active": active,
        "expired": expired,
        "pending": statuses.get("pending", 0),
        "approved": statuses.get("approved", 0),
        "rejected": statuses.get("rejected", 0),
        "statuses": dict(sorted(statuses.items())),
        "by_kind": dict(sorted(kinds.items())),
        "approved_by_kind": dict(sorted(approved_kinds.items())),
    }


def query_documents() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import os

    from app.core.config import settings
    from app.core.db import has_embedded_credentials
    from pymongo import MongoClient

    if not settings.mongodb_uri:
        raise RuntimeError("OPENFLOW_MONGODB_URI is not set")
    mode = "embedded" if has_embedded_credentials() else "split"
    kwargs: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": "openflow-training-pool-check",
    }
    if mode == "split":
        kwargs.update(
            username=settings.mongodb_user,
            password=settings.mongodb_password,
            authSource=settings.mongodb_auth_source,
        )
    client = MongoClient(settings.mongodb_uri, **kwargs)
    try:
        collection = client[settings.mongodb_db]["training_samples"]
        documents = list(collection.find({}, PROJECTION))
    finally:
        client.close()
    return documents, {
        "database": settings.mongodb_db,
        "collection": "training_samples",
        "uri_mode": mode,
        "retention_days": settings.training_retention_days,
        "capture_enabled": settings.training_capture_enabled,
        "render": bool(os.environ.get("RENDER")),
    }


def main() -> int:
    try:
        documents, context = query_documents()
    except Exception as exc:  # noqa: BLE001 - never print credentials/URI
        print(f"error: cannot read training pool ({type(exc).__name__})", file=sys.stderr)
        return 2
    summary = summarise_documents(documents)
    print(json.dumps({**context, **summary}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
