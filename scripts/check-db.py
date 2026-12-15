"""Readiness check for MongoDB Atlas.

Run it from `backend/` so `.env` is found:

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\check-db.py

It never prints the connection string, the username or the password.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from pymongo import MongoClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import has_embedded_credentials  # noqa: E402


def main() -> int:
    if not settings.mongodb_uri:
        print("FAIL  OPENFLOW_MONGODB_URI is not set (backend/.env)")
        return 1

    mode = "embedded" if has_embedded_credentials() else "split"
    print(f"config  uri mode={mode}  database={settings.mongodb_db}")

    kwargs: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": "openflow-check",
    }
    if mode == "split":
        kwargs.update(
            username=settings.mongodb_user,
            password=settings.mongodb_password,
            authSource=settings.mongodb_auth_source,
        )

    client = MongoClient(settings.mongodb_uri, **kwargs)
    try:
        client.admin.command("ping")
        version = client.server_info().get("version")
        databases = sorted(
            name
            for name in client.list_database_names()
            if name not in {"admin", "local", "config"}
        )
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", "n/a")
        print(f"FAIL  {type(exc).__name__} code={code}")
        print("      wrong password/username, or the user lives in another Atlas project")
        return 2
    finally:
        client.close()

    print("PASS  Atlas reachable and credentials accepted")
    print(f"      server {version}")
    print(f"      databases {databases}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
