"""Reporting API (A3, Phase 10, D43).

All five reports are administrator-only. They are built from PII-minimised projections,
and every Excel/PDF export is written to the append-only audit trail as an `export`
action with only the report kind, format and selected period.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response

from app.api.deps import get_audit, get_reports
from app.core.permissions import AdminUser
from app.models.enums import AuditAction, ReportKind
from app.services.audit import AuditRepository
from app.services.report_export import export_filename, to_pdf, to_xlsx
from app.services.report_models import ReportResult
from app.services.report_repository import ReportRepository
from app.services.reports import ReportParameterError, ReportService

router = APIRouter(prefix="/reports", tags=["reports"])

_DAILY_QUERY = Query(
    alias="date", description="Local calendar day (YYYY-MM-DD); defaults to today"
)
_MONTH_QUERY = Query(
    pattern=r"^\d{4}-\d{2}$", description="Local calendar month (YYYY-MM); defaults to this month"
)


def _client_ip(request: Request) -> str | None:
    return None if request.client is None else request.client.host


def _bad_parameters(error: ReportParameterError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail=str(error),
    )


async def _build(
    reports: ReportRepository,
    kind: ReportKind,
    *,
    day: date | None,
    month: str | None,
    start_date: date | None,
    end_date: date | None,
) -> ReportResult:
    try:
        return await ReportService(reports).build(
            kind,
            day=day,
            month=month,
            start_date=start_date,
            end_date=end_date,
        )
    except ReportParameterError as error:
        raise _bad_parameters(error) from error


@router.get("/{kind}", response_model=ReportResult)
async def read_report(
    kind: ReportKind,
    admin: AdminUser,
    reports: Annotated[ReportRepository, Depends(get_reports)],
    day: Annotated[date | None, _DAILY_QUERY] = None,
    month: Annotated[str | None, _MONTH_QUERY] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
) -> ReportResult:
    return await _build(
        reports,
        kind,
        day=day,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/{kind}/export")
async def export_report(
    request: Request,
    kind: ReportKind,
    admin: AdminUser,
    reports: Annotated[ReportRepository, Depends(get_reports)],
    audit: Annotated[AuditRepository, Depends(get_audit)],
    export_format: Annotated[Literal["xlsx", "pdf"], Query(alias="format")],
    day: Annotated[date | None, _DAILY_QUERY] = None,
    month: Annotated[str | None, _MONTH_QUERY] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
) -> Response:
    try:
        report = await _build(
            reports,
            kind,
            day=day,
            month=month,
            start_date=start_date,
            end_date=end_date,
        )
        if export_format == "xlsx":
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            payload = to_xlsx(report)
        else:
            media_type = "application/pdf"
            payload = to_pdf(report)
    except HTTPException:
        raise
    except Exception as error:  # audited, mapped to a stable 500
        await audit.record(
            action=AuditAction.EXPORT,
            entity="reports",
            entity_id=kind.value,
            actor_id=admin.id,
            actor_role=admin.role,
            detail={
                "kind": kind.value,
                "format": export_format,
                "result": "failed",
                "error_type": type(error).__name__,
            },
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The report could not be exported",
        ) from error

    await audit.record(
        action=AuditAction.EXPORT,
        entity="reports",
        entity_id=report.kind.value,
        actor_id=admin.id,
        actor_role=admin.role,
        detail={
            "kind": report.kind.value,
            "format": export_format,
            "start_date": report.start_date,
            "end_date": report.end_date,
            "result": "success",
        },
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    filename = export_filename(report, export_format)
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
