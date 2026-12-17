"""RPA worker CLI argument parsing and sanitised error boundary."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "rpa"))

import worker


def test_parse_args_defaults(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("OPENFLOW_RPA_SELECTORS", raising=False)

    args = worker.parse_args([])

    assert args.sync is False
    assert args.sync_only is False
    assert args.recover_stale is False
    assert args.limit == 20
    assert args.worker_id == "rpa-worker-cli"
    assert Path(args.selectors).name == "selectors.json"


def test_parse_args_accepts_worker_flags(monkeypatch) -> None:
    profile = Path("custom-selectors.json")
    monkeypatch.setenv("OPENFLOW_RPA_SELECTORS", str(profile))

    args = worker.parse_args(
        [
            "--sync",
            "--recover-stale",
            "--limit",
            "5",
            "--worker-id",
            "worker-7",
        ]
    )

    assert args.sync is True
    assert args.recover_stale is True
    assert args.limit == 5
    assert args.worker_id == "worker-7"
    assert args.selectors == str(profile)


def test_main_reports_only_the_exception_type(monkeypatch, capsys) -> None:
    async def fail(_args):
        raise RuntimeError("password=portal-password-1 phone=09771234567")

    monkeypatch.setattr(worker, "run_with_cleanup", fail)

    exit_code = worker.main(["--sync-only"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.err.strip() == "rpa_worker_error=RuntimeError"
    assert "portal-password-1" not in captured.err
    assert "09771234567" not in captured.err


def test_run_with_cleanup_closes_the_database_client(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_run(_args):
        calls.append("run")
        return 0

    async def fake_close() -> None:
        calls.append("close")

    monkeypatch.setattr(worker, "run", fake_run)
    monkeypatch.setattr(worker, "close_async_client", fake_close)

    result = asyncio.run(worker.run_with_cleanup(worker.parse_args(["--sync-only"])))

    assert result == 0
    assert calls == ["run", "close"]
