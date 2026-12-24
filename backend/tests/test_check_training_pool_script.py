"""Count-only training pool inspection script (D50). No database is touched."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check-training-pool.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_training_pool", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_summarise_documents_counts_active_approved_and_expired() -> None:
    module = load_script()
    now = datetime(2026, 12, 24, tzinfo=UTC)
    documents = [
        {
            "status": "approved",
            "kind": "handwriting",
            "expires_at": now + timedelta(days=10),
        },
        {
            "status": "approved",
            "kind": "digit",
            "expires_at": (now + timedelta(days=5)).replace(tzinfo=None),
        },
        {
            "status": "pending",
            "kind": "handwriting",
            "expires_at": now + timedelta(days=20),
        },
        {
            "status": "rejected",
            "kind": "checkbox",
            "expires_at": now + timedelta(days=20),
        },
        {
            "status": "approved",
            "kind": "handwriting",
            "expires_at": now - timedelta(seconds=1),
        },
    ]
    summary = module.summarise_documents(documents, now=now)
    assert summary == {
        "total_documents": 5,
        "active": 4,
        "expired": 1,
        "pending": 1,
        "approved": 2,
        "rejected": 1,
        "statuses": {"approved": 2, "pending": 1, "rejected": 1},
        "by_kind": {"checkbox": 1, "digit": 1, "handwriting": 2},
        "approved_by_kind": {"digit": 1, "handwriting": 1},
    }


def test_projection_excludes_labels_and_crops() -> None:
    module = load_script()
    assert module.PROJECTION == {"_id": 0, "status": 1, "kind": 1, "expires_at": 1}


def test_main_handles_missing_connection_without_leaking_details(
    monkeypatch, capsys
) -> None:
    module = load_script()

    def fail() -> tuple[list[dict], dict]:
        raise RuntimeError("mongodb://user:secret@host/db")

    monkeypatch.setattr(module, "query_documents", fail)
    assert module.main() == 2
    captured = capsys.readouterr()
    assert "secret" not in captured.err
    assert "cannot read training pool" in captured.err
