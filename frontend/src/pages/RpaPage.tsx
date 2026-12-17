import { useCallback, useEffect, useState } from 'react'

import { ApiError, api } from '../api'
import { EmptyState, LoadingRows, Notice, Pager } from '../components/ui'
import { formatDateTimeShort, titleCase } from '../format'
import type { Page, RpaLog, RpaStatus, RpaSummary, User } from '../types'

const PAGE_SIZE = 15

const STATUS_LABELS: Record<RpaStatus, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Succeeded',
  failed: 'Failed',
}

type RpaPageProps = {
  user: User
}

export function RpaPage({ user }: RpaPageProps) {
  const [status, setStatus] = useState<RpaStatus | ''>('')
  const [page, setPage] = useState(1)
  const [summary, setSummary] = useState<RpaSummary | null>(null)
  const [logs, setLogs] = useState<Page<RpaLog> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)

  useEffect(() => {
    setPage(1)
  }, [status])

  const load = useCallback(async () => {
    setError(null)
    try {
      const [nextSummary, nextLogs] = await Promise.all([
        api.rpaSummary(),
        api.rpaLogs({ status, page, limit: PAGE_SIZE }),
      ])
      setSummary(nextSummary)
      setLogs(nextLogs)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load RPA activity.')
    }
  }, [status, page])

  useEffect(() => {
    void load()
  }, [load])

  const sync = async () => {
    setSyncing(true)
    setError(null)
    setMessage(null)
    try {
      const result = await api.syncRpa()
      setMessage(
        `Queue synchronised: ${result.queued} queued, ${result.retries} retried, ${result.scanned} approved records scanned. No banking portal was contacted.`,
      )
      await load()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not synchronise the RPA queue.')
    } finally {
      setSyncing(false)
    }
  }

  const rate = summary?.success_rate === null || summary?.success_rate === undefined
    ? '—'
    : `${(summary.success_rate * 100).toFixed(1)}%`

  const cards = [
    { label: 'Queued', value: summary?.queued ?? 0, tone: 'amber' },
    { label: 'Running', value: summary?.running ?? 0, tone: 'purple' },
    { label: 'Succeeded', value: summary?.succeeded ?? 0, tone: 'teal' },
    { label: 'Success rate', value: rate, tone: 'blue' },
  ]

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>RPA activity</h1>
            <span className={`scope-badge ${user.role === 'admin' ? 'admin' : 'user'}`}>
              {user.role === 'admin' ? 'All approved records' : 'Your records only'}
            </span>
          </div>
          <p>
            Banking-software submissions for approved records only. Every attempt is logged and
            retried automatically by the queue policy.
          </p>
        </div>
        {user.role === 'admin' && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void sync()}
            disabled={syncing}
          >
            {syncing ? 'Synchronising…' : 'Sync approved queue'}
          </button>
        )}
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}
      {message && (
        <Notice tone="success" onDismiss={() => setMessage(null)}>
          {message}
        </Notice>
      )}

      <section className="stat-grid">
        {cards.map((card) => (
          <div className="stat-card" key={card.label}>
            <span className={`stat-icon ${card.tone}`}>
              <span className="rpa-card-dot" aria-hidden="true" />
            </span>
            <div>
              <span className="stat-label">{card.label}</span>
              <strong>{card.value}</strong>
              <small>{summary?.scope === 'admin' ? 'all users' : 'your records'}</small>
            </div>
          </div>
        ))}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>Attempt history</h2>
          <span className="panel-note">
            {summary ? `${summary.failed} failed attempt${summary.failed === 1 ? '' : 's'} in scope` : 'scoped to your access'}
          </span>
        </div>

        <div className="toolbar">
          <select
            className="select"
            value={status}
            onChange={(event) => setStatus(event.target.value as RpaStatus | '')}
            aria-label="Filter by RPA status"
          >
            <option value="">All statuses</option>
            {(Object.keys(STATUS_LABELS) as RpaStatus[]).map((item) => (
              <option key={item} value={item}>
                {STATUS_LABELS[item]}
              </option>
            ))}
          </select>
          {status !== '' && (
            <button
              type="button"
              className="btn btn-ghost btn-sm clear-filters"
              onClick={() => setStatus('')}
            >
              Clear filter
            </button>
          )}
          <span className="toolbar-note">Approved records only</span>
        </div>

        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Created</th>
                <th>Customer</th>
                <th>Form</th>
                <th>Attempt</th>
                <th>Status</th>
                <th>Message</th>
                <th>Finished</th>
              </tr>
            </thead>
            {logs === null ? (
              <LoadingRows columns={7} />
            ) : (
              <tbody>
                {logs.items.map((row) => (
                  <tr key={row.id}>
                    <td className="nowrap">{formatDateTimeShort(row.created_at)}</td>
                    <td className="mono">{row.customer_id}</td>
                    <td className="mono">{row.form_id}</td>
                    <td>#{row.attempt}</td>
                    <td>
                      <span className={`rpa-pill ${row.status}`}>
                        {STATUS_LABELS[row.status]}
                      </span>
                    </td>
                    <td className="detail-cell">{row.message ? titleCase(row.message) : '—'}</td>
                    <td className="nowrap">
                      {row.finished_at ? formatDateTimeShort(row.finished_at) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {logs !== null && logs.items.length === 0 && (
          <EmptyState
            title="No RPA attempts yet"
            hint={
              user.role === 'admin'
                ? 'Approved records appear here after the queue is synchronised and the worker claims them.'
                : 'Your approved records will appear here after the RPA worker processes them.'
            }
          />
        )}

        {logs !== null && logs.total > 0 && (
          <Pager page={logs.page} pages={logs.pages} total={logs.total} onChange={setPage} />
        )}
      </section>
    </>
  )
}
