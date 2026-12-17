"""Add any missing secrets to `backend/.env`.

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\new-secret.py

It only prints the *names* of the variables it adds. Existing values are never replaced,
so the script is safe to re-run after the file already has secrets.
"""

from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / "backend" / ".env"

REQUIRED = {
    "OPENFLOW_JWT_SECRET": lambda: secrets.token_urlsafe(48),
    "OPENFLOW_FIELD_ENCRYPTION_KEY": lambda: base64.b64encode(secrets.token_bytes(32)).decode(),
}


def _restrict_permissions() -> None:
    """Keep the secret file readable/writable by its owner only where supported (D45)."""
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass


def main() -> int:
    if not ENV_PATH.exists():
        print(f"FAIL  {ENV_PATH.name} does not exist; copy backend/.env.example first")
        return 1

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    present = {
        line.split("=", 1)[0].strip()
        for line in lines
        if "=" in line and not line.lstrip().startswith("#")
    }

    added: list[str] = []
    for name, factory in REQUIRED.items():
        if name in present:
            continue
        lines.append(f"{name}={factory()}")
        added.append(name)

    if not added:
        _restrict_permissions()
        print("PASS  all secrets already present; nothing to do")
        return 0

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _restrict_permissions()
    print(f"PASS  added {len(added)} secret(s) to backend/.env: {', '.join(added)}")
    print("      restart the backend so the new values are loaded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
