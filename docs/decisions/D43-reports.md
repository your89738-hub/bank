# D43 — Reporting and exports (Phase 10)

**Date:** 2026-12-17
**Status:** Accepted

## Decision

The five reports required by §3 are delivered as an **administrator-only** API and a
**Reports** page:

| Report | Kind | Period selection |
|--------|------|------------------|
| Daily Processing Report | `daily_processing` | one local day (`date`, default today) |
| Monthly Processing Report | `monthly_processing` | one local month (`month=YYYY-MM`, default this month) |
| User Activity Report | `user_activity` | date range (default month-to-date) |
| Extraction Accuracy Report | `extraction_accuracy` | date range |
| RPA Success and Failure Report | `rpa_success` | date range |

- `GET /api/reports/{kind}` returns the report; `GET /api/reports/{kind}/export?format=xlsx|pdf`
  returns an Excel workbook or PDF. Invalid parameters/periods return 422. Every export is
  audited as `export` with only kind, format, period and result; report reads are not
  exports.
- Periods are selected in the branch timezone `Asia/Yangon` (UTC+06:30) and converted to
  UTC query bounds. Date ranges are capped at 366 days.
- Reports are built in `app/services/reports.py` from **PII-minimised projections**
  (`app/services/report_repository.py`): timestamps, branch/status enums, confidence
  numbers, validation booleans and verification *field names*; account labels are loaded
  only for the admin-only User Activity Report. Customer PII is never loaded for reports.
- **Extraction Accuracy Report** is a production proxy: among approvals in the period it
  measures how often each of the four machine-read fields (`date_of_birth`,
  `phone_number`, `account_type`, `initial_deposit`) was left unchanged by the human,
  with average extraction confidence. Human-entered fields are excluded by design (D18).
  It is not the D28 200-form corpus threshold, which remains unset.
- **Exports** are dependency-free (`app/services/report_export.py`): XLSX is a multi-sheet
  Open XML workbook written with `zipfile`/XML, preserving Unicode; PDF is a minimal
  landscape PDF 1.4 using built-in Helvetica/Latin-1, replacing non-Latin glyphs with
  `?` and truncating over-long cells. No `openpyxl` or `reportlab` dependency is added.
  Export responses send `Content-Disposition: attachment` and `Cache-Control: no-store`.

## Consequences

PDF exports of Burmese names will show `?` until an embedded Unicode font is added;
the Excel export keeps Unicode. The UI shows summary metrics, per-section tables,
totals, notes and both export buttons.
