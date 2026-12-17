"""RPA worker CLI (Phase 9, D42).

Run from `backend/` so `backend/.env` and the backend package are resolved:

    ..\\.venv\\Scripts\\python.exe ..\\rpa\\worker.py --sync --recover-stale --limit 20

The selector profile is supplied with `--selectors` (or OPENFLOW_RPA_SELECTORS). Portal
credentials come only from OPENFLOW_RPA_USERNAME / OPENFLOW_RPA_PASSWORD in the worker
environment. `--sync-only` queues approved records and recovers stale claims without
opening a browser, so it can run on a schedule separately from the worker.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "rpa"))

from app.core.db import close_async_client, get_database  # noqa: E402
from app.services.audit import AuditRepository  # noqa: E402
from app.services.customers import CustomerRepository  # noqa: E402
from app.services.forms import FormRepository  # noqa: E402
from app.services.rpa import RpaService  # noqa: E402
from app.services.rpa_logs import RpaRepository  # noqa: E402
from app.services.rpa_worker import RpaWorker  # noqa: E402
from bank_portal import PlaywrightBankPortal, load_portal_settings  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenFlow AI RPA worker")
    parser.add_argument(
        "--sync", action="store_true", help="queue approved records and due retries first"
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="only synchronise the queue and recover stale claims; no browser",
    )
    parser.add_argument(
        "--recover-stale",
        action="store_true",
        help="fail claims whose worker lease expired before processing",
    )
    parser.add_argument("--limit", type=int, default=20, help="max attempts to process")
    parser.add_argument(
        "--selectors",
        default=os.environ.get(
            "OPENFLOW_RPA_SELECTORS", str(Path(__file__).with_name("selectors.json"))
        ),
        help="path to the portal selector profile JSON",
    )
    parser.add_argument("--worker-id", default="rpa-worker-cli")
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    database = get_database()
    rpa = RpaRepository(database)
    customers = CustomerRepository(database)
    forms = FormRepository(database)
    audit = AuditRepository(database)
    service = RpaService(customers, rpa)

    if args.recover_stale:
        recovered = await service.recover_stale()
        print(f"recovered_stale={recovered}")
    if args.sync or args.sync_only:
        result = await service.sync_approved()
        print(
            "queue_sync "
            f"scanned={result.scanned} queued={result.queued} "
            f"retries={result.retries} skipped={result.skipped}"
        )
    if args.sync_only:
        return 0

    settings = load_portal_settings(args.selectors)
    portal = PlaywrightBankPortal(settings)
    worker = RpaWorker(
        rpa,
        customers,
        portal,
        forms=forms,
        audit=audit,
        worker_id=args.worker_id,
    )
    processed = await worker.run(limit=max(0, args.limit))
    succeeded = sum(1 for row in processed if row.status.value == "succeeded")
    failed = len(processed) - succeeded
    print(
        f"processed={len(processed)} succeeded={succeeded} failed={failed}"
    )
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return asyncio.run(run_with_cleanup(args))
    except Exception as exc:  # noqa: BLE001 - CLI boundary must not leak credentials/PII
        print(f"rpa_worker_error={type(exc).__name__}", file=sys.stderr)
        return 2


async def run_with_cleanup(args: argparse.Namespace) -> int:
    try:
        return await run(args)
    finally:
        await close_async_client()


if __name__ == "__main__":
    raise SystemExit(main())
