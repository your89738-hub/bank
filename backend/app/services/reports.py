"""Report builders for A3 (Phase 10, D43).

All five reports are administrator-only and are built from PII-minimised projections.
Dates are selected in the branch timezone (Asia/Yangon) and converted to UTC query bounds.
Extraction Accuracy reports machine-read field agreement from completed human
verifications; it is a production proxy, not the D28 corpus threshold.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from app.models.enums import Branch, ReportKind, RpaStatus
from app.models.fields import FIELD_LABELS, MACHINE_FIELDS
from app.services.dashboard import LOCAL_TZ
from app.services.report_models import (
    ReportColumn,
    ReportMetric,
    ReportResult,
    ReportSection,
    Scalar,
)
from app.services.report_repository import (
    ExtractionData,
    ProcessingData,
    ReportRepository,
    ReportRowLimitError,
    UserLabel,
)

MAX_RANGE_DAYS = 366
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")


class ReportParameterError(ValueError):
    """The report date selection is missing, malformed or out of range."""


@dataclass(frozen=True)
class ReportPeriod:
    kind: ReportKind
    start_date: date
    end_date: date
    start_utc: datetime
    end_utc: datetime
    label: str


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _local_day(moment: datetime) -> date:
    return _utc(moment).astimezone(LOCAL_TZ).date()


def _day_start_utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=LOCAL_TZ).astimezone(UTC)


def _display_day(day: date) -> str:
    return day.strftime("%d %b %Y")


def _pct(numerator: float, denominator: float) -> float | None:
    if denominator <= 0:
        return None
    return round((numerator / denominator) * 100.0, 1)


def _pct_text(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}%"


def resolve_period(
    kind: ReportKind,
    *,
    day: date | None = None,
    month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    now: datetime | None = None,
) -> ReportPeriod:
    local_now = _utc(now or datetime.now(UTC)).astimezone(LOCAL_TZ)
    today = local_now.date()

    if kind is ReportKind.DAILY_PROCESSING:
        if month or start_date or end_date:
            raise ReportParameterError("Daily report accepts only the date parameter")
        target = day or today
        start_utc = _day_start_utc(target)
        end_utc = start_utc + timedelta(days=1)
        return ReportPeriod(
            kind=kind,
            start_date=target,
            end_date=target,
            start_utc=start_utc,
            end_utc=end_utc,
            label=_display_day(target),
        )

    if kind is ReportKind.MONTHLY_PROCESSING:
        if day or start_date or end_date:
            raise ReportParameterError("Monthly report accepts only the month parameter")
        if month is None:
            year, month_number = local_now.year, local_now.month
        else:
            if not MONTH_PATTERN.match(month):
                raise ReportParameterError("month must use YYYY-MM")
            year, month_number = int(month[:4]), int(month[5:7])
            if not 1 <= month_number <= 12 or not 2000 <= year <= 2100:
                raise ReportParameterError("month is out of range")
        last_day = calendar.monthrange(year, month_number)[1]
        first = date(year, month_number, 1)
        last = date(year, month_number, last_day)
        return ReportPeriod(
            kind=kind,
            start_date=first,
            end_date=last,
            start_utc=_day_start_utc(first),
            end_utc=_day_start_utc(last + timedelta(days=1)),
            label=f"{calendar.month_name[month_number]} {year}",
        )

    if day or month:
        raise ReportParameterError("This report accepts start_date and end_date")
    end = end_date or today
    start = start_date or end.replace(day=1)
    if start > end:
        raise ReportParameterError("start_date must not be after end_date")
    if (end - start).days > MAX_RANGE_DAYS:
        raise ReportParameterError(
            f"Date range must not exceed {MAX_RANGE_DAYS} days"
        )
    return ReportPeriod(
        kind=kind,
        start_date=start,
        end_date=end,
        start_utc=_day_start_utc(start),
        end_utc=_day_start_utc(end + timedelta(days=1)),
        label=f"{_display_day(start)} - {_display_day(end)}",
    )


def _column(key: str, label: str, *, right: bool = False) -> ReportColumn:
    return ReportColumn(key=key, label=label, align="right" if right else "left")


def _days_between(period: ReportPeriod) -> list[date]:
    count = (period.end_date - period.start_date).days + 1
    return [period.start_date + timedelta(days=index) for index in range(count)]


def _empty_day() -> dict[str, int]:
    return {
        "uploads": 0,
        "extractions": 0,
        "approved": 0,
        "rejected": 0,
        "rpa_queued": 0,
        "rpa_running": 0,
        "rpa_succeeded": 0,
        "rpa_failed": 0,
    }


def _bucket_days(period: ReportPeriod, data: ProcessingData) -> dict[date, dict[str, int]]:
    days = {day: _empty_day() for day in _days_between(period)}
    for document in data.forms:
        day = _local_day(document["created_at"])
        if day in days:
            days[day]["uploads"] += 1
    for document in data.extractions:
        day = _local_day(document["created_at"])
        if day in days:
            days[day]["extractions"] += 1
    for document in data.customers:
        day = _local_day(document["created_at"])
        if day in days:
            days[day]["approved"] += 1
    for document in data.verifications:
        if document.get("action") != "reject":
            continue
        day = _local_day(document["created_at"])
        if day in days:
            days[day]["rejected"] += 1
    for document in data.rpa_logs:
        day = _local_day(document["created_at"])
        status = str(document.get("status"))
        if day in days and f"rpa_{status}" in days[day]:
            days[day][f"rpa_{status}"] += 1
    return days


def _totals(days: dict[date, dict[str, int]]) -> dict[str, int]:
    total = _empty_day()
    for values in days.values():
        for key, value in values.items():
            total[key] += value
    return total


def _branch_rows(data: ProcessingData) -> list[dict[str, Scalar]]:
    uploads: dict[str, int] = {}
    approved: dict[str, int] = {}
    for document in data.forms:
        branch = str(document.get("branch", "Unknown"))
        uploads[branch] = uploads.get(branch, 0) + 1
    for document in data.customers:
        branch = str(document.get("branch", "Unknown"))
        approved[branch] = approved.get(branch, 0) + 1
    order = [branch.value for branch in Branch]
    keys = order + sorted((set(uploads) | set(approved)) - set(order))
    return [
        {
            "branch": branch,
            "uploads": uploads.get(branch, 0),
            "approved": approved.get(branch, 0),
        }
        for branch in keys
    ]


def _rpa_rows(data: ProcessingData) -> list[dict[str, Scalar]]:
    counts: dict[str, int] = {status.value: 0 for status in RpaStatus}
    for document in data.rpa_logs:
        status = str(document.get("status"))
        counts[status] = counts.get(status, 0) + 1
    return [
        {"status": status.value, "attempts": counts.get(status.value, 0)}
        for status in RpaStatus
    ]


def _rpa_outcomes(total: dict[str, int]) -> list[dict[str, Scalar]]:
    return [
        {"status": "queued", "attempts": total["rpa_queued"]},
        {"status": "running", "attempts": total["rpa_running"]},
        {"status": "succeeded", "attempts": total["rpa_succeeded"]},
        {"status": "failed", "attempts": total["rpa_failed"]},
    ]


class ReportService:
    def __init__(self, repository: ReportRepository) -> None:
        self._repository = repository

    async def build(
        self,
        kind: ReportKind,
        *,
        day: date | None = None,
        month: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        now: datetime | None = None,
    ) -> ReportResult:
        period = resolve_period(
            kind,
            day=day,
            month=month,
            start_date=start_date,
            end_date=end_date,
            now=now,
        )
        try:
            if kind is ReportKind.DAILY_PROCESSING:
                return await self._daily(period)
            if kind is ReportKind.MONTHLY_PROCESSING:
                return await self._monthly(period)
            if kind is ReportKind.USER_ACTIVITY:
                return await self._user_activity(period)
            if kind is ReportKind.EXTRACTION_ACCURACY:
                return await self._extraction_accuracy(period)
            return await self._rpa_success(period)
        except ReportRowLimitError as error:
            raise ReportParameterError(
                "The selected period contains too much data for one report; "
                "narrow the date range"
            ) from error

    async def _daily(self, period: ReportPeriod) -> ReportResult:
        data = await self._repository.processing_data(
            period.start_utc, period.end_utc
        )
        days = _bucket_days(period, data)
        totals = _totals(days)
        finished = totals["rpa_succeeded"] + totals["rpa_failed"]
        day = period.start_date

        daily_section = ReportSection(
            key="daily_totals",
            title="Daily totals",
            columns=[
                _column("date", "Date"),
                _column("uploads", "Forms uploaded", right=True),
                _column("extractions", "Extractions", right=True),
                _column("approved", "Approved", right=True),
                _column("rejected", "Rejected", right=True),
                _column("rpa_succeeded", "RPA succeeded", right=True),
                _column("rpa_failed", "RPA failed", right=True),
            ],
            rows=[
                {
                    "date": _display_day(day),
                    "uploads": totals["uploads"],
                    "extractions": totals["extractions"],
                    "approved": totals["approved"],
                    "rejected": totals["rejected"],
                    "rpa_succeeded": totals["rpa_succeeded"],
                    "rpa_failed": totals["rpa_failed"],
                }
            ],
        )
        return ReportResult(
            kind=period.kind,
            title="Daily Processing Report",
            period_label=period.label,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            generated_at=datetime.now(UTC),
            summary=[
                ReportMetric(label="Forms uploaded", value=totals["uploads"], hint="created"),
                ReportMetric(
                    label="Extractions", value=totals["extractions"], hint="attempts"
                ),
                ReportMetric(
                    label="Approved customers",
                    value=totals["approved"],
                    hint="saved records",
                ),
                ReportMetric(
                    label="Rejected forms",
                    value=totals["rejected"],
                    hint="human decisions",
                ),
                ReportMetric(
                    label="RPA succeeded",
                    value=totals["rpa_succeeded"],
                    hint="portal submissions",
                ),
                ReportMetric(label="RPA failed", value=totals["rpa_failed"], hint="attempts"),
            ],
            sections=[
                daily_section,
                ReportSection(
                    key="by_branch",
                    title="Processing by branch",
                    columns=[
                        _column("branch", "Branch"),
                        _column("uploads", "Forms uploaded", right=True),
                        _column("approved", "Customers approved", right=True),
                    ],
                    rows=_branch_rows(data),
                ),
                ReportSection(
                    key="rpa_outcomes",
                    title="RPA outcomes",
                    columns=[
                        _column("status", "Status"),
                        _column("attempts", "Attempts", right=True),
                    ],
                    rows=_rpa_outcomes(totals),
                    totals={"status": "Success rate", "attempts": _pct_text(
                        _pct(totals["rpa_succeeded"], finished)
                    )},
                ),
            ],
            notes=[
                "Activity is counted by creation time in Asia/Yangon (UTC+06:30).",
                "RPA outcomes are counted by attempt creation time; retries are separate attempts.",
            ],
        )

    async def _monthly(self, period: ReportPeriod) -> ReportResult:
        data = await self._repository.processing_data(
            period.start_utc, period.end_utc
        )
        days = _bucket_days(period, data)
        totals = _totals(days)
        finished = totals["rpa_succeeded"] + totals["rpa_failed"]
        trend_rows: list[dict[str, Scalar]] = []
        for day in _days_between(period):
            values = days[day]
            trend_rows.append(
                {
                    "date": _display_day(day),
                    "uploads": values["uploads"],
                    "extractions": values["extractions"],
                    "approved": values["approved"],
                    "rejected": values["rejected"],
                    "rpa_succeeded": values["rpa_succeeded"],
                    "rpa_failed": values["rpa_failed"],
                }
            )
        trend_columns = [
            _column("date", "Date"),
            _column("uploads", "Forms uploaded", right=True),
            _column("extractions", "Extractions", right=True),
            _column("approved", "Approved", right=True),
            _column("rejected", "Rejected", right=True),
            _column("rpa_succeeded", "RPA succeeded", right=True),
            _column("rpa_failed", "RPA failed", right=True),
        ]
        return ReportResult(
            kind=period.kind,
            title="Monthly Processing Report",
            period_label=period.label,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            generated_at=datetime.now(UTC),
            summary=[
                ReportMetric(label="Forms uploaded", value=totals["uploads"], hint="month total"),
                ReportMetric(
                    label="Extractions", value=totals["extractions"], hint="month total"
                ),
                ReportMetric(
                    label="Approved customers", value=totals["approved"], hint="month total"
                ),
                ReportMetric(
                    label="Rejected forms", value=totals["rejected"], hint="month total"
                ),
                ReportMetric(
                    label="RPA succeeded", value=totals["rpa_succeeded"], hint="attempts"
                ),
                ReportMetric(
                    label="RPA success rate",
                    value=_pct_text(_pct(totals["rpa_succeeded"], finished)),
                    hint="succeeded / finished",
                ),
            ],
            sections=[
                ReportSection(
                    key="daily_trend",
                    title="Daily trend",
                    columns=trend_columns,
                    rows=trend_rows,
                    totals={
                        "date": "Total",
                        "uploads": totals["uploads"],
                        "extractions": totals["extractions"],
                        "approved": totals["approved"],
                        "rejected": totals["rejected"],
                        "rpa_succeeded": totals["rpa_succeeded"],
                        "rpa_failed": totals["rpa_failed"],
                    },
                ),
                ReportSection(
                    key="by_branch",
                    title="Processing by branch",
                    columns=[
                        _column("branch", "Branch"),
                        _column("uploads", "Forms uploaded", right=True),
                        _column("approved", "Customers approved", right=True),
                    ],
                    rows=_branch_rows(data),
                ),
                ReportSection(
                    key="rpa_outcomes",
                    title="RPA outcomes",
                    columns=[
                        _column("status", "Status"),
                        _column("attempts", "Attempts", right=True),
                    ],
                    rows=_rpa_outcomes(totals),
                ),
            ],
            notes=[
                "Activity is counted by creation time in Asia/Yangon (UTC+06:30).",
                "RPA outcomes are counted by attempt creation time; retries are separate attempts.",
            ],
        )

    async def _user_activity(self, period: ReportPeriod) -> ReportResult:
        activity = await self._repository.audit_activity(
            period.start_utc, period.end_utc
        )
        labels = await self._repository.user_labels()
        by_actor: dict[str | None, dict[str, int]] = {}
        last_seen: dict[str | None, datetime] = {}
        for row in activity:
            actor = row.get("actor_id")
            action = str(row.get("action") or "unknown")
            counts = by_actor.setdefault(actor, {})
            counts[action] = counts.get(action, 0) + int(row.get("count", 0))
            moment = row.get("last_at")
            if isinstance(moment, datetime) and (
                actor not in last_seen or moment > last_seen[actor]
            ):
                last_seen[actor] = moment

        known = {label.id for label in labels}
        rows: list[dict[str, Scalar]] = []

        def add_row(
            label: UserLabel | None,
            actor_id: str | None,
            counts: dict[str, int],
        ) -> None:
            last = last_seen.get(actor_id)
            if label is not None:
                user = label.full_name + (" (closed)" if label.deleted else "")
                email = label.email
                role = label.role
                branch = label.branch or "All branches"
            elif actor_id is None:
                user, email, role, branch = "System", "-", "system", "-"
            else:
                user, email, role, branch = f"Unknown ({actor_id[-6:]})", "-", "unknown", "-"
            rows.append(
                {
                    "user": user,
                    "email": email,
                    "role": role,
                    "branch": branch,
                    "total": sum(counts.values()),
                    "login": counts.get("login", 0),
                    "upload": counts.get("upload", 0),
                    "approve": counts.get("approve", 0),
                    "reject": counts.get("reject", 0),
                    "rpa": counts.get("rpa", 0),
                    "last_activity": (
                        _utc(last).astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
                        if last is not None
                        else "-"
                    ),
                }
            )

        for label in labels:
            add_row(label, label.id, by_actor.get(label.id, {}))
        if None in by_actor:
            add_row(None, None, by_actor[None] or {})
        for actor_id, counts in by_actor.items():
            if actor_id is not None and actor_id not in known:
                add_row(None, actor_id, counts)
        rows.sort(
            key=lambda row: (
                -int(row["total"] or 0),
                str(row["user"]).lower(),
            )
        )
        with_activity = sum(1 for row in rows if int(row["total"] or 0) > 0)
        total_actions = sum(int(row["total"] or 0) for row in rows)
        sign_ins = sum(int(row["login"] or 0) for row in rows)
        return ReportResult(
            kind=period.kind,
            title="User Activity Report",
            period_label=period.label,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            generated_at=datetime.now(UTC),
            summary=[
                ReportMetric(label="Users listed", value=len(rows), hint="accounts + system"),
                ReportMetric(
                    label="Users with activity",
                    value=with_activity,
                    hint="at least one audited action",
                ),
                ReportMetric(label="Total audited actions", value=total_actions, hint="all actions"),
                ReportMetric(label="Sign-ins", value=sign_ins, hint="successful logins"),
            ],
            sections=[
                ReportSection(
                    key="user_activity",
                    title="Activity by user",
                    columns=[
                        _column("user", "User"),
                        _column("email", "Email"),
                        _column("role", "Role"),
                        _column("branch", "Branch"),
                        _column("total", "Total", right=True),
                        _column("login", "Sign-ins", right=True),
                        _column("upload", "Uploads", right=True),
                        _column("approve", "Approvals", right=True),
                        _column("reject", "Rejections", right=True),
                        _column("rpa", "RPA", right=True),
                        _column("last_activity", "Last activity"),
                    ],
                    rows=rows,
                    totals={"user": "All listed users", "total": total_actions},
                )
            ],
            notes=[
                "Built from append-only audit_logs entries inside the selected period.",
                "Times are shown in Asia/Yangon (UTC+06:30); closed accounts stay listed.",
            ],
        )

    async def _extraction_accuracy(self, period: ReportPeriod) -> ReportResult:
        data: ExtractionData = await self._repository.extraction_data(
            period.start_utc, period.end_utc
        )
        attempts = data.attempts
        passed = sum(1 for attempt in attempts if attempt.get("passed") is True)
        approvals = len(data.approvals)
        field_rows: list[dict[str, Scalar]] = []
        total_unchanged = 0
        total_corrected = 0
        for field in MACHINE_FIELDS:
            corrected = sum(
                1 for approval in data.approvals if field in approval.get("fields", [])
            )
            unchanged = max(0, approvals - corrected)
            total_unchanged += unchanged
            total_corrected += corrected
            confidence_values = [
                float(attempt["confidence"][field])
                for attempt in attempts
                if isinstance(attempt.get("confidence"), dict)
                and isinstance(attempt["confidence"].get(field), (int, float))
            ]
            avg_confidence = (
                round(sum(confidence_values) / len(confidence_values), 3)
                if confidence_values
                else None
            )
            field_rows.append(
                {
                    "field": FIELD_LABELS[field],
                    "approved": approvals,
                    "unchanged": unchanged,
                    "corrected": corrected,
                    "agreement": _pct_text(_pct(unchanged, approvals)),
                    "avg_confidence": (
                        "n/a" if avg_confidence is None else f"{avg_confidence:.3f}"
                    ),
                }
            )
        overall_agreement = _pct(total_unchanged, approvals * len(MACHINE_FIELDS))
        return ReportResult(
            kind=period.kind,
            title="Extraction Accuracy Report",
            period_label=period.label,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            generated_at=datetime.now(UTC),
            summary=[
                ReportMetric(label="Extraction attempts", value=len(attempts), hint="all runs"),
                ReportMetric(
                    label="Validation passed",
                    value=_pct_text(_pct(passed, len(attempts))),
                    hint=f"{passed} of {len(attempts)}",
                ),
                ReportMetric(
                    label="Approved verifications",
                    value=approvals,
                    hint="human decisions",
                ),
                ReportMetric(
                    label="Machine-field agreement",
                    value=_pct_text(overall_agreement),
                    hint="unchanged at approval",
                ),
            ],
            sections=[
                ReportSection(
                    key="field_agreement",
                    title="Machine-read field agreement",
                    columns=[
                        _column("field", "Field"),
                        _column("approved", "Approved records", right=True),
                        _column("unchanged", "Unchanged", right=True),
                        _column("corrected", "Corrected", right=True),
                        _column("agreement", "Agreement", right=True),
                        _column("avg_confidence", "Avg confidence", right=True),
                    ],
                    rows=field_rows,
                    totals={
                        "field": "All machine fields",
                        "approved": approvals * len(MACHINE_FIELDS),
                        "unchanged": total_unchanged,
                        "corrected": total_corrected,
                        "agreement": _pct_text(overall_agreement),
                    },
                ),
                ReportSection(
                    key="validation_attempts",
                    title="Validation attempts",
                    columns=[
                        _column("outcome", "Outcome"),
                        _column("attempts", "Attempts", right=True),
                    ],
                    rows=[
                        {"outcome": "Validation passed", "attempts": passed},
                        {
                            "outcome": "Validation incomplete or failed",
                            "attempts": len(attempts) - passed,
                        },
                    ],
                ),
            ],
            notes=[
                "Covers the 14 machine-capable fields of the real M CB template (D48): date of birth, form date, account type, account type 2, account type 3, currency, gender, marital status, nationality, education, occupation, source of income, estimated annual income and minor date of birth.",
                "Phone number, initial deposit, full name, NRC letters, address and the remaining extended fields are human-entered or uploader-owned by design (D18, D48) and are excluded.",
                "Agreement is a production proxy from human corrections, not the D28 200-form corpus accuracy; no pass/fail threshold is set yet.",
            ],
        )

    async def _rpa_success(self, period: ReportPeriod) -> ReportResult:
        rows_raw = await self._repository.rpa_rows(period.start_utc, period.end_utc)
        status_counts: dict[str, int] = {status.value: 0 for status in RpaStatus}
        for row in rows_raw:
            status = str(row.get("status"))
            status_counts[status] = status_counts.get(status, 0) + 1
        finished = status_counts["succeeded"] + status_counts["failed"]
        success_rate = _pct(status_counts["succeeded"], finished)
        unique_customers = {
            str(row.get("customer_id")) for row in rows_raw if row.get("customer_id")
        }
        max_attempt = max((int(row.get("attempt") or 1) for row in rows_raw), default=0)
        by_attempt: list[dict[str, Scalar]] = []
        for attempt in range(1, max_attempt + 1):
            matching = [row for row in rows_raw if int(row.get("attempt") or 1) == attempt]
            by_attempt.append(
                {
                    "attempt": attempt,
                    "total": len(matching),
                    "succeeded": sum(
                        1 for row in matching if row.get("status") == "succeeded"
                    ),
                    "failed": sum(1 for row in matching if row.get("status") == "failed"),
                }
            )
        failures = sorted(
            (row for row in rows_raw if row.get("status") == "failed"),
            key=lambda row: row.get("created_at") or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )[:100]
        failure_rows: list[dict[str, Scalar]] = [
            {
                "created": (
                    _utc(row["created_at"]).astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
                    if isinstance(row.get("created_at"), datetime)
                    else "-"
                ),
                "customer_id": str(row.get("customer_id", "")),
                "form_id": str(row.get("form_id", "")),
                "attempt": int(row.get("attempt") or 1),
                "message": str(row.get("message") or "Submission failed"),
            }
            for row in failures
        ]
        return ReportResult(
            kind=period.kind,
            title="RPA Success and Failure Report",
            period_label=period.label,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            generated_at=datetime.now(UTC),
            summary=[
                ReportMetric(label="Total attempts", value=len(rows_raw), hint="all statuses"),
                ReportMetric(
                    label="Succeeded", value=status_counts["succeeded"], hint="portal accepted"
                ),
                ReportMetric(label="Failed", value=status_counts["failed"], hint="after retries"),
                ReportMetric(
                    label="Success rate",
                    value=_pct_text(success_rate),
                    hint="succeeded / finished",
                ),
            ],
            sections=[
                ReportSection(
                    key="rpa_outcomes",
                    title="Outcome summary",
                    columns=[
                        _column("status", "Status"),
                        _column("attempts", "Attempts", right=True),
                    ],
                    rows=[
                        {"status": status.value, "attempts": status_counts[status.value]}
                        for status in RpaStatus
                    ],
                    totals={
                        "status": "Unique approved customers",
                        "attempts": len(unique_customers),
                    },
                ),
                ReportSection(
                    key="by_attempt",
                    title="Attempts by attempt number",
                    columns=[
                        _column("attempt", "Attempt #", right=True),
                        _column("total", "Total", right=True),
                        _column("succeeded", "Succeeded", right=True),
                        _column("failed", "Failed", right=True),
                    ],
                    rows=by_attempt,
                ),
                ReportSection(
                    key="recent_failures",
                    title="Recent failures (up to 100)",
                    columns=[
                        _column("created", "Created"),
                        _column("customer_id", "Customer"),
                        _column("form_id", "Form"),
                        _column("attempt", "Attempt", right=True),
                        _column("message", "Message"),
                    ],
                    rows=failure_rows,
                ),
            ],
            notes=[
                "Attempts are counted by creation time in Asia/Yangon (UTC+06:30).",
                "Only approved records are ever queued; failure messages contain exception class names only.",
            ],
        )


__all__ = [
    "MACHINE_FIELDS",
    "ReportParameterError",
    "ReportPeriod",
    "ReportService",
    "resolve_period",
]
