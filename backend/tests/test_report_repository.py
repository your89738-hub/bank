"""Bounded report projections (D45). No database is touched."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.services.report_repository import ReportRepository, ReportRowLimitError

NOW = datetime(2026, 12, 17, 6, 0, tzinfo=UTC)


class _FakeCursor:
    def __init__(self, rows: list[dict[str, Any]], requested: list[int | None]) -> None:
        self._rows = rows
        self._requested = requested

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        self._requested.append(length)
        return self._rows if length is None else self._rows[:length]


class _FakeCollection:
    def __init__(self, rows: list[dict[str, Any]], requested: list[int | None]) -> None:
        self._rows = rows
        self._requested = requested

    def find(
        self, query: dict[str, Any], projection: dict[str, Any] | None = None
    ) -> _FakeCursor:
        return _FakeCursor(self._rows, self._requested)


class _FakeDatabase:
    def __init__(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        self._rows = rows
        self.requested: list[int | None] = []

    def __getitem__(self, name: str) -> _FakeCollection:
        return _FakeCollection(self._rows.get(name, []), self.requested)


def test_repository_bounds_each_projection_to_max_rows_plus_one() -> None:
    rows = [{"created_at": NOW} for _ in range(3)]
    database = _FakeDatabase({"bank_forms": rows})
    repository = ReportRepository(database, max_rows=2)  # type: ignore[arg-type]

    with pytest.raises(ReportRowLimitError):
        asyncio.run(
            repository.processing_data(NOW - timedelta(days=1), NOW + timedelta(days=1))
        )

    assert database.requested == [3]


def test_repository_accepts_exactly_max_rows() -> None:
    rows = [{"created_at": NOW, "branch": "Meiktila"} for _ in range(3)]
    database = _FakeDatabase({"bank_forms": rows})
    repository = ReportRepository(database, max_rows=3)  # type: ignore[arg-type]

    data = asyncio.run(
        repository.processing_data(NOW - timedelta(days=1), NOW + timedelta(days=1))
    )

    assert len(data.forms) == 3
    assert database.requested[0] == 4
