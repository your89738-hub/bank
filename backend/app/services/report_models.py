"""API and exporter models for the A3 reports (Phase 10, D43)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.enums import ReportKind

Scalar = str | int | float | None


class ReportColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    align: Literal["left", "right"] = "left"


class ReportSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    title: str
    columns: list[ReportColumn]
    rows: list[dict[str, Scalar]]
    totals: dict[str, Scalar] | None = None


class ReportMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    value: Scalar
    hint: str | None = None


class ReportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ReportKind
    title: str
    period_label: str
    start_date: str
    end_date: str
    generated_at: datetime
    summary: list[ReportMetric]
    sections: list[ReportSection]
    notes: list[str]


__all__ = [
    "ReportColumn",
    "ReportMetric",
    "ReportResult",
    "ReportSection",
    "Scalar",
]
