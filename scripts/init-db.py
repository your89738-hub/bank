"""Create the collections and indexes of §6. Idempotent — safe to re-run.

Run from `backend/`:

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\init-db.py

It prints collection and index counts, never the connection string.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from pymongo import MongoClient  # noqa: E402
from pymongo.errors import CollectionInvalid  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import has_embedded_credentials  # noqa: E402
from app.core.schema import COLLECTIONS  # noqa: E402


def main() -> int:
    if not settings.mongodb_uri:
        print("FAIL  OPENFLOW_MONGODB_URI is not set (backend/.env)")
        return 1

    kwargs: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": "openflow-init-db",
    }
    if not has_embedded_credentials():
        kwargs.update(
            username=settings.mongodb_user,
            password=settings.mongodb_password,
            authSource=settings.mongodb_auth_source,
        )

    client = MongoClient(settings.mongodb_uri, **kwargs)
    try:
        client.admin.command("ping")
        database = client[settings.mongodb_db]
        existing = set(database.list_collection_names())

        created: list[str] = []
        for name in COLLECTIONS:
            if name in existing:
                continue
            try:
                database.create_collection(name)
            except CollectionInvalid:
                pass
            created.append(name)

        for name, indexes in COLLECTIONS.items():
            database[name].create_indexes(indexes)

        names = sorted(database.list_collection_names())
        print(f"database   {settings.mongodb_db}")
        print(f"collections {len(names)} ({len(created)} created)")
        for name in names:
            count = len(list(database[name].list_indexes()))
            print(f"  {name:20} indexes={count}")

        missing = [name for name in COLLECTIONS if name not in names]
        if missing:
            print(f"FAIL  missing collections: {', '.join(missing)}")
            return 2
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  {type(exc).__name__} code={getattr(exc, 'code', 'n/a')}")
        print("      check network access and backend/.env credentials")
        return 3
    finally:
        client.close()

    print("PASS  schema ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
