"""Create a user account. First run creates the administrator (§4.2).

    cd backend
    ..\\.venv\\Scripts\\python.exe ..\\scripts\\create-admin.py ^
        --email admin@example.com --name "Branch Admin" --branch Yangon

The password is asked for interactively and never echoed. It is also never passed on the
command line, so it does not end up in the shell history.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from pymongo import MongoClient  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import has_embedded_credentials  # noqa: E402
from app.core.security import hash_password, validate_password  # noqa: E402
from app.models.enums import Branch, UserRole  # noqa: E402
from app.services.users import normalise_email  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create an OpenFlow user account.")
    parser.add_argument("--email", required=True, help="login email")
    parser.add_argument("--name", required=True, help="full name shown in the UI")
    parser.add_argument(
        "--role",
        default=UserRole.ADMIN.value,
        choices=[role.value for role in UserRole],
        help="admin by default; use 'user' for a General User",
    )
    parser.add_argument(
        "--branch",
        default=None,
        choices=[branch.value for branch in Branch],
        help="required for a General User; an admin may also cover one branch",
    )
    return parser.parse_args()


def ask_password() -> str:
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Repeat password: ")
    if password != confirm:
        raise SystemExit("FAIL  passwords do not match")
    try:
        validate_password(password)
    except ValueError as exc:
        raise SystemExit(f"FAIL  {exc}") from exc
    return password


def main() -> int:
    args = parse_args()
    if args.role == UserRole.USER.value and not args.branch:
        raise SystemExit("FAIL  a General User needs --branch")

    kwargs: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": "openflow-create-user",
    }
    if not has_embedded_credentials():
        kwargs.update(
            username=settings.mongodb_user,
            password=settings.mongodb_password,
            authSource=settings.mongodb_auth_source,
        )

    client = MongoClient(settings.mongodb_uri, **kwargs)
    try:
        now = datetime.now(UTC)
        document = {
            "email": normalise_email(args.email),
            "password_hash": hash_password(ask_password()),
            "full_name": args.name.strip(),
            "role": args.role,
            "branch": args.branch,
            "is_active": True,
            "token_version": 0,
            "last_login_at": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        result = client[settings.mongodb_db]["users"].insert_one(document)
    except DuplicateKeyError:
        print("FAIL  that email is already registered")
        return 2
    finally:
        client.close()

    print(f"PASS  created {args.role} {document['email']} id={result.inserted_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
