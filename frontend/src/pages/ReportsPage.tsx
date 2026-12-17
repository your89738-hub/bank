import { useCallback, useEffect, useMemo, useState } from 'react'

import { ApiError, api } from '../api'
import { Notice } from '../components/ui'
import { formatDateTime } from '../format'
import type { ReportKind, ReportResult, ReportSection } from '../types'

const KINDS: { kind: ReportKind; label: string; hint: string }[] = [
  {
    kind: 'daily_processing',
    label: 'Daily Processing',
    hint: 'Uploads, extractions, approvals, rejections and RPA outcomes for one day',
  },
  {
    kind: 'monthly_processing',
    label: 'Monthly Processing',
    hint: 'Daily trend, branch totals and RPA outcomes for a month',
  },
  {
    kind: 'user_activity',
    label: 'User Activity',
    hint: 'Audited actions by account for a date range',
  },
  {
    kind: 'extraction_accuracy',
    label: 'Extraction Accuracy',
    hint: 'Machine-read field agreement from human corrections',
  },
  {
    kind: 'rpa_success',
    label: 'RPA Success & Failure',
    hint: 'Attempt outcomes, retries and recent failures',
  },
]

type ReportQuery = {
  date?: string
  month?: string
  start_date?: string
  end_date?: string
}

function isoDay(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function defaultPeriod(): { day: string; month: string; start: string; end: string } {
  const today = new Date()
  const first = new Date(today.getFullYear(), today.getMonth(), 1)
  return {
    day: isoDay(today),
    month: isoDay(today).slice(0, 7),
    start: isoDay(first),
    end: isoDay(today),
  }
}

function queryFor(kind: ReportKind, period: { day: string; month: string; start: string; end: string }): ReportQuery {
  if (kind === 'daily_processing') {
    return { date: period.day }
  }
  if (kind === 'monthly_processing') {
    return { month: period.month }
  }
  return { start_date: period.start, end_date: period.end }
}

function cellText(value: string | number | null): string {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  return String(value)
}

function needsDateRange(kind: ReportKind): boolean {
  return (
    kind === 'user_activity' || kind === 'extraction_accuracy' || kind === 'rpa_success'
  )
}

function SectionTable({ section }: { section: ReportSection }) {
  return (
    <div className="report-section">
      <div className="panel-heading">
        <h2>{section.title}</h2>
        <span className="panel-note">
          {section.rows.length} row{section.rows.length === 1 ? '' : 's'}
        </span>
      </div>
      <div className="table-wrap">
        <table className="table report-table">
          <thead>
            <tr>
              {section.columns.map((column) => (
                <th key={column.key} className={column.align === 'right' ? 'num' : undefined}>
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {section.rows.map((row, index) => (
              <tr key={index}>
                {section.columns.map((column) => (
                  <td
                    key={column.key}
                    className={column.align === 'right' ? 'num' : 'detail-cell'}
                  >
                    {cellText(row[column.key])}
                  </td>
                ))}
              </tr>
            ))}
            {section.rows.length === 0 && (
              <tr>
                <td colSpan={section.columns.length} className="report-empty">
                  No data in this period.
                </td>
              </tr>
            )}
          </tbody>
          {section.totals && (
            <tfoot>
              <tr>
                {section.columns.map((column) => (
                  <td
                    key={column.key}
                    className={column.align === 'right' ? 'num' : undefined}
                  >
                    {cellText(section.totals?.[column.key] ?? null)}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  )
}

export function ReportsPage() {
  const [kind, setKind] = useState<ReportKind>('daily_processing')
  const [period, setPeriod] = useState(defaultPeriod)
  const [report, setReport] = useState<ReportResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [exporting, setExporting] = useState<'xlsx' | 'pdf' | null>(null)

  const query = useMemo(() => queryFor(kind, period), [kind, period])
  const queryKey = JSON.stringify(query)

  const load = useCallback(async () => {
    setError(null)
    if (needsDateRange(kind) && period.start > period.end) {
      setReport(null)
      setLoading(false)
      setError('The start date must be on or before the end date.')
      return
    }
    setLoading(true)
    try {
      setReport(await api.report(kind, query))
    } catch (cause) {
      setReport(null)
      setError(cause instanceof ApiError ? cause.message : 'Could not build the report.')
    } finally {
      setLoading(false)
    }
    // queryKey keeps the effect stable when period fields are unrelated to the kind.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, queryKey])

  useEffect(() => {
    void load()
  }, [load])

  const download = async (format: 'xlsx' | 'pdf') => {
    setExporting(format)
    setError(null)
    setNotice(null)
    try {
      const blob = await api.reportExport(kind, format, query)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      const from = report?.start_date ?? period.start
      const to = report?.end_date ?? period.end
      link.href = url
      link.download = `openflow-${kind}-${from}-${to}.${format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
      setNotice(`Exported ${format === 'xlsx' ? 'Excel workbook' : 'PDF'} for this report. The export is recorded in the audit trail.`)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not export the report.')
    } finally {
      setExporting(null)
    }
  }

  const activeMeta = KINDS.find((item) => item.kind === kind) ?? KINDS[0]

  if (!activeMeta) {
    return null
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Reports</h1>
            <span className="scope-badge admin">Administrator only</span>
          </div>
          <p>
            Processing, activity, extraction accuracy and RPA reports built from PII-minimised
            projections. Exports are audited.
          </p>
        </div>
        <div className="report-actions">
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => void download('xlsx')}
            disabled={exporting !== null || loading || report === null}
          >
            {exporting === 'xlsx' ? 'Exporting…' : 'Export Excel'}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void download('pdf')}
            disabled={exporting !== null || loading || report === null}
          >
            {exporting === 'pdf' ? 'Exporting…' : 'Export PDF'}
          </button>
        </div>
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}
      {notice && (
        <Notice tone="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Notice>
      )}

      <div className="report-tabs" role="group" aria-label="Report type">
        {KINDS.map((item) => (
          <button
            type="button"
            key={item.kind}
            aria-pressed={kind === item.kind}
            className={`report-tab${kind === item.kind ? ' active' : ''}`}
            onClick={() => {
              setKind(item.kind)
              setNotice(null)
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      <section className="panel report-controls">
        <div className="panel-heading">
          <h2>{activeMeta.label} report</h2>
          <span className="panel-note">{activeMeta.hint}</span>
        </div>
        <div className="report-period">
          {kind === 'daily_processing' && (
            <label className="field">
              <span>Date (Asia/Yangon)</span>
              <input
                type="date"
                value={period.day}
                onChange={(event) => setPeriod({ ...period, day: event.target.value })}
              />
            </label>
          )}
          {kind === 'monthly_processing' && (
            <label className="field">
              <span>Month (Asia/Yangon)</span>
              <input
                type="month"
                value={period.month}
                onChange={(event) => setPeriod({ ...period, month: event.target.value })}
              />
            </label>
          )}
          {needsDateRange(kind) && (
            <>
              <label className="field">
                <span>Start date</span>
                <input
                  type="date"
                  value={period.start}
                  onChange={(event) => setPeriod({ ...period, start: event.target.value })}
                />
              </label>
              <label className="field">
                <span>End date</span>
                <input
                  type="date"
                  value={period.end}
                  onChange={(event) => setPeriod({ ...period, end: event.target.value })}
                />
              </label>
            </>
          )}
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => void load()}
            disabled={loading}
          >
            Refresh
          </button>
        </div>
      </section>

      {loading && report === null && (
        <section className="panel report-loading">Building report…</section>
      )}

      {report && (
        <>
          <section className="report-headline">
            <div>
              <h2>{report.title}</h2>
              <p>
                {report.period_label} · generated {formatDateTime(report.generated_at)}
              </p>
            </div>
          </section>

          <section className="report-metrics">
            {report.summary.map((metric) => (
              <div className="report-metric" key={metric.label}>
                <span>{metric.label}</span>
                <strong>{cellText(metric.value)}</strong>
                {metric.hint && <small>{metric.hint}</small>}
              </div>
            ))}
          </section>

          <section className="panel report-body">
            {report.sections.map((section) => (
              <SectionTable key={section.key} section={section} />
            ))}

            {report.notes.length > 0 && (
              <div className="report-notes">
                <strong>Notes</strong>
                <ul>
                  {report.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        </>
      )}
    </>
  )
}
