"""Reporting service, builders and parameter validation (Phase 10, D43)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest

from app.models.enums import Branch, ReportKind, RpaStatus
from app.services.report_repository import ReportRowLimitError, UserLabel
from app.services.reports import (
    MAX_RANGE_DAYS,
    ReportParameterError,
    ReportService,
    resolve_period,
)
from tests.fakes import FakeReportRepository

NOW = datetime(2026, 12, 17, 6, 0, tzinfo=UTC)


def local_noon(year: int, month: int, day: int) -> datetime:
    """12:00 Asia/Yangon expressed in UTC (06:30 UTC)."""
    return datetime(year, month, day, 6, 30, tzinfo=UTC)


def seeded() -> FakeReportRepository:
    repo = FakeReportRepository()
    first = local_noon(2026, 12, 17)
    earlier = local_noon(2026, 12, 16)
    later = local_noon(2026, 12, 18)
    repo.forms = [
        {"created_at": first, "branch": Branch.MEIKTILA.value},
        {"created_at": first, "branch": Branch.YANGON.value},
        {"created_at": later, "branch": Branch.YANGON.value},  # outside 17 Dec
    ]
    repo.extractions = [
        {"created_at": first},
        {"created_at": first},
        {"created_at": earlier},
    ]
    repo.customers = [
        {"created_at": first, "branch": Branch.MEIKTILA.value},
        {"created_at": later, "branch": Branch.MANDALAY.value},
    ]
    repo.verifications = [
        {"created_at": first, "action": "approve"},
        {"created_at": first, "action": "reject"},
        {"created_at": later, "action": "reject"},
    ]
    repo.rpa_logs = [
        {"created_at": first, "status": RpaStatus.SUCCEEDED.value},
        {
            "created_at": first,
            "status": RpaStatus.FAILED.value,
            "customer_id": "CUS-1",
            "form_id": "FRM-1",
            "attempt": 2,
            "message": "PortalSubmissionError",
        },
        {"created_at": earlier, "status": RpaStatus.QUEUED.value},
    ]
    repo.attempts = [
        {
            "created_at": first,
            "passed": True,
            "confidence": {
                "date_of_birth": 0.9,
                "phone_number": 0.8,
                "account_type": 0.95,
                "initial_deposit": 0.7,
            },
        },
        {
            "created_at": first,
            "passed": False,
            "confidence": {
                "date_of_birth": 0.7,
                "phone_number": 0.6,
                "account_type": 0.85,
                "initial_deposit": 0.5,
            },
        },
    ]
    repo.approvals = [
        {
            "created_at": first,
            "fields": ["phone_number", "initial_deposit"],
        },
        {"created_at": first, "fields": ["account_type"]},
    ]
    repo.labels = [
        UserLabel(
            id="507f1f77bcf86cd799439011",
            email="clerk@example.com",
            full_name="Daw Hla",
            role="user",
            branch=Branch.MEIKTILA.value,
            is_active=True,
        ),
        UserLabel(
            id="507f1f77bcf86cd799439012",
            email="admin@example.com",
            full_name="U Admin",
            role="admin",
            branch=None,
            is_active=True,
        ),
        UserLabel(
            id="507f1f77bcf86cd799439013",
            email="old@example.com",
            full_name="Former Staff",
            role="user",
            branch=Branch.YANGON.value,
            is_active=False,
            deleted=True,
        ),
    ]
    repo.audit_rows = [
        {
            "created_at": first,
            "actor_id": "507f1f77bcf86cd799439011",
            "action": "login",
        },
        {
            "created_at": first,
            "actor_id": "507f1f77bcf86cd799439011",
            "action": "upload",
        },
        {
            "created_at": first,
            "actor_id": "507f1f77bcf86cd799439012",
            "action": "export",
        },
        {"created_at": first, "actor_id": None, "action": "rpa"},
        {
            "created_at": later,
            "actor_id": "507f1f77bcf86cd799439011",
            "action": "delete",
        },
    ]
    return repo


def build(kind: ReportKind, **kwargs):
    repo = seeded()
    return asyncio.run(
        ReportService(repo).build(kind, now=NOW, **kwargs)  # type: ignore[arg-type]
    )


# --- period validation -----------------------------------------------------------------


def test_daily_period_defaults_to_local_today_and_rejects_extra_parameters() -> None:
    period = resolve_period(ReportKind.DAILY_PROCESSING, now=NOW)
    assert period.start_date == date(2026, 12, 17)
    assert period.end_date == date(2026, 12, 17)
    # Local midnight in Yangon is 17:30 UTC on the previous day.
    assert period.start_utc == datetime(2026, 12, 16, 17, 30, tzinfo=UTC)
    assert period.end_utc == datetime(2026, 12, 17, 17, 30, tzinfo=UTC)

    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.DAILY_PROCESSING, day=date(2026, 12, 17), month="2026-12")
    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.DAILY_PROCESSING, start_date=date(2026, 12, 1))


def test_monthly_period_validation() -> None:
    period = resolve_period(ReportKind.MONTHLY_PROCESSING, month="2026-02", now=NOW)
    assert period.start_date == date(2026, 2, 1)
    assert period.end_date == date(2026, 2, 28)
    assert period.label == "February 2026"

    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.MONTHLY_PROCESSING, month="2026-13")
    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.MONTHLY_PROCESSING, month="202612")
    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.MONTHLY_PROCESSING, month="2026-12", day=date(2026, 12, 1))


def test_range_reports_validate_order_and_maximum_length() -> None:
    period = resolve_period(
        ReportKind.RPA_SUCCESS,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 2),
        now=NOW,
    )
    assert period.end_utc == datetime(2026, 12, 2, 17, 30, tzinfo=UTC)

    with pytest.raises(ReportParameterError, match="after"):
        resolve_period(
            ReportKind.RPA_SUCCESS,
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 1),
        )
    too_long = date(2026, 1, 1) + timedelta(days=MAX_RANGE_DAYS + 1)
    with pytest.raises(ReportParameterError, match="exceed"):
        resolve_period(
            ReportKind.EXTRACTION_ACCURACY,
            start_date=date(2026, 1, 1),
            end_date=too_long,
        )
    with pytest.raises(ReportParameterError):
        resolve_period(ReportKind.USER_ACTIVITY, day=date(2026, 12, 17))


# --- report builders -------------------------------------------------------------------


def test_daily_processing_report_counts_are_isolated_to_the_local_day() -> None:
    report = build(ReportKind.DAILY_PROCESSING, day=date(2026, 12, 17))
    summary = {metric.label: metric.value for metric in report.summary}

    assert report.title == "Daily Processing Report"
    assert report.period_label == "17 Dec 2026"
    assert summary["Forms uploaded"] == 2  # the next day's upload is excluded
    assert summary["Extractions"] == 2  # previous day's extraction excluded
    assert summary["Approved customers"] == 1
    assert summary["Rejected forms"] == 1
    assert summary["RPA succeeded"] == 1
    assert summary["RPA failed"] == 1

    sections = {section.key: section for section in report.sections}
    branch_rows = {
        row["branch"]: row for row in sections["by_branch"].rows
    }
    assert branch_rows["Meiktila"] == {
        "branch": "Meiktila",
        "uploads": 1,
        "approved": 1,
    }
    assert branch_rows["Yangon"] == {"branch": "Yangon", "uploads": 1, "approved": 0}
    assert sections["rpa_outcomes"].totals == {
        "status": "Success rate",
        "attempts": "50.0%",
    }


def test_monthly_processing_report_has_daily_trend_and_totals() -> None:
    report = build(ReportKind.MONTHLY_PROCESSING, month="2026-12")
    trend = next(section for section in report.sections if section.key == "daily_trend")

    assert len(trend.rows) == 31
    assert trend.totals is not None
    assert trend.totals["uploads"] == 3
    assert trend.totals["approved"] == 2
    assert trend.totals["rejected"] == 2
    assert report.period_label == "December 2026"
    summary = {metric.label: metric.value for metric in report.summary}
    assert summary["RPA success rate"] == "50.0%"


def test_user_activity_report_lists_users_unknown_and_system_actors() -> None:
    report = build(
        ReportKind.USER_ACTIVITY,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 31),
    )
    section = report.sections[0]
    rows = {row["user"]: row for row in section.rows}

    assert rows["Daw Hla"]["total"] == 3
    assert rows["Daw Hla"]["login"] == 1
    assert rows["Daw Hla"]["upload"] == 1
    assert rows["U Admin"]["total"] == 1
    assert rows["Former Staff (closed)"]["total"] == 0
    assert rows["System"]["role"] == "system"
    assert rows["System"]["rpa"] == 1
    # The next-day delete is excluded from the single-day selection.
    with_day = build(
        ReportKind.USER_ACTIVITY,
        start_date=date(2026, 12, 17),
        end_date=date(2026, 12, 17),
    )
    day_rows = {row["user"]: row for row in with_day.sections[0].rows}
    assert day_rows["Daw Hla"]["total"] == 2


def test_extraction_accuracy_report_uses_human_corrections() -> None:
    report = build(
        ReportKind.EXTRACTION_ACCURACY,
        start_date=date(2026, 12, 17),
        end_date=date(2026, 12, 17),
    )
    summary = {metric.label: metric.value for metric in report.summary}
    fields = {
        row["field"]: row for row in report.sections[0].rows
    }

    assert summary["Extraction attempts"] == 2
    assert summary["Validation passed"] == "50.0%"
    assert summary["Approved verifications"] == 2
    assert summary["Machine-field agreement"] == "96.4%"  # 27 unchanged of 28 (14 x 2)
    assert set(fields) == {
        "Date of birth",
        "Form date",
        "Account type",
        "Account type 2",
        "Account type 3",
        "Currency",
        "Gender",
        "Marital status",
        "Nationality",
        "Education",
        "Occupation",
        "Source of income",
        "Estimated annual income",
        "Minor date of birth",
    }
    assert fields["Account type"]["corrected"] == 1
    assert fields["Account type"]["agreement"] == "50.0%"
    assert fields["Date of birth"]["corrected"] == 0
    assert fields["Date of birth"]["agreement"] == "100.0%"
    assert fields["Date of birth"]["avg_confidence"] == "0.800"
    assert fields["Form date"]["avg_confidence"] == "n/a"
    assert any("not the D28" in note for note in report.notes)


def test_report_row_limit_is_mapped_to_a_parameter_error(monkeypatch) -> None:
    repo = FakeReportRepository()

    async def too_many(*args, **kwargs):
        raise ReportRowLimitError("row limit exceeded")

    monkeypatch.setattr(repo, "processing_data", too_many)

    with pytest.raises(ReportParameterError, match="narrow the date range"):
        asyncio.run(
            ReportService(repo).build(  # type: ignore[arg-type]
                ReportKind.DAILY_PROCESSING, now=NOW
            )
        )


def test_rpa_success_report_summarises_attempts_and_failures() -> None:
    report = build(
        ReportKind.RPA_SUCCESS,
        start_date=date(2026, 12, 17),
        end_date=date(2026, 12, 17),
    )
    summary = {metric.label: metric.value for metric in report.summary}
    sections = {section.key: section for section in report.sections}

    assert summary["Total attempts"] == 2
    assert summary["Succeeded"] == 1
    assert summary["Failed"] == 1
    assert summary["Success rate"] == "50.0%"
    assert sections["recent_failures"].rows[0]["message"] == "PortalSubmissionError"
    assert sections["recent_failures"].rows[0]["attempt"] == 2
    assert sections["rpa_outcomes"].totals == {
        "status": "Unique approved customers",
        "attempts": 1,
    }
