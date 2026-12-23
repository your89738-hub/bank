"""Download the administrator-approved D50 training-pool export (ZIP).

The backend endpoint is administrator-only, so this script signs in with an admin
account and saves `GET /api/training/export` (manifest.jsonl + approved crops) plus the
count-only stats. The password is asked for interactively and never passed on the
command line or printed. The ZIP contains customer text: keep it outside the
repository, protect it and delete it after training.

Usage (from `backend/`):

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\export-training-pool.py \\
        --base-url https://bank-bbzh.onrender.com \\
        --email admin@mcb.com \\
        --output D:\\temp\\approved.zip
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
Opener = Callable[..., Any]
DEFAULT_TIMEOUT = 120.0


class ApiError(RuntimeError):
    """The API call failed; messages never contain the token or password."""


def normalise_base_url(value: str) -> str:
    """Validate and trim the API origin; plain HTTP is allowed only for localhost."""
    base = value.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base URL must look like http(s)://host")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("use https:// for a non-local server")
    return base


def _request(
    opener: Opener,
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[int, bytes]:
    headers = {"Accept": "application/json"}
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener(request, timeout=timeout) as response:
            return int(getattr(response, "status", 200)), response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8", "replace"))
            if isinstance(body, dict) and isinstance(body.get("detail"), str):
                detail = body["detail"]
        except Exception:  # noqa: BLE001 - error body is optional
            detail = ""
        path = urllib.parse.urlsplit(url).path
        suffix = f": {detail}" if detail else ""
        raise ApiError(f"{method} {path} failed (HTTP {exc.code}){suffix}") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiError(f"cannot reach the server ({type(reason).__name__})") from exc


def export_training_pool(
    *,
    base_url: str,
    email: str,
    password: str,
    output: Path | str,
    opener: Opener = urllib.request.urlopen,
    include_stats: bool = True,
    allow_inside_repo: bool = False,
) -> dict[str, Any]:
    """Sign in, read count-only stats and save the approved-sample ZIP."""
    base = normalise_base_url(base_url)
    target = Path(output).expanduser().resolve()
    if not allow_inside_repo:
        try:
            target.relative_to(REPO_ROOT.resolve())
        except ValueError:
            pass
        else:
            raise ValueError(
                "refusing to write the training export inside the repository; "
                "choose a temporary/encrypted directory outside it"
            )

    _, body = _request(
        opener,
        "POST",
        f"{base}/api/auth/login",
        payload={"email": email.strip().lower(), "password": password},
    )
    try:
        token = str(json.loads(body)["access_token"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError("login response contained no access token") from exc

    stats: dict[str, Any] | None = None
    if include_stats:
        _, stats_body = _request(
            opener, "GET", f"{base}/api/training/stats", token=token
        )
        parsed_stats = json.loads(stats_body)
        stats = parsed_stats if isinstance(parsed_stats, dict) else None

    _, archive = _request(opener, "GET", f"{base}/api/training/export", token=token)
    if not archive.startswith(b"PK"):
        raise ApiError("export response was not a ZIP archive")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(archive)
    return {"output": str(target), "size_bytes": len(archive), "stats": stats}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="backend origin")
    parser.add_argument("--email", required=True, help="administrator login email")
    parser.add_argument("--output", type=Path, required=True, help="ZIP destination")
    parser.add_argument(
        "--no-stats", action="store_true", help="skip the count-only stats call"
    )
    parser.add_argument(
        "--allow-inside-repo",
        action="store_true",
        help="only for synthetic fixtures; the real export contains customer text",
    )
    args = parser.parse_args(argv)
    password = getpass.getpass("Password: ")
    try:
        result = export_training_pool(
            base_url=args.base_url,
            email=args.email,
            password=password,
            output=args.output,
            include_stats=not args.no_stats,
            allow_inside_repo=args.allow_inside_repo,
        )
    except (ValueError, ApiError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
