import { useCallback, useEffect, useState } from 'react'

import { ApiError, api } from '../api'
import { EmptyState, LoadingRows, Notice, Pager } from '../components/ui'
import { formatDateTimeShort, titleCase } from '../format'
import {
  ACTION_LABELS,
  type AuditAction,
  type AuditEvent,
  type Page,
} from '../types'

const ACTIONS = Object.keys(ACTION_LABELS) as AuditAction[]
const PAGE_SIZE = 15

function detailText(detail: Record<string, unknown>): string {
  const entries = Object.entries(detail)
  if (entries.length === 0) {
    return '—'
  }
  return entries
    .map(([key, value]) => `${titleCase(key)}: ${Array.isArray(value) ? value.join(', ') : String(value)}`)
    .join(' · ')
}

export function AuditPage() {
  const [action, setAction] = useState<AuditAction | ''>('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<Page<AuditEvent> | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setPage(1)
  }, [action])

  const load = useCallback(async () => {
    setError(null)
    try {
      setData(await api.audit({ action, page, limit: PAGE_SIZE }))
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load the audit trail.')
    }
  }, [action, page])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Audit trail</h1>
            <span className="scope-badge admin">Read-only</span>
          </div>
          <p>Every sign-in, upload, extraction, RPA run, account change and deletion, newest first. Entries are never edited.</p>
        </div>
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      <section className="panel">
        <div className="toolbar">
          <select
            className="select"
            value={action}
            onChange={(event) => setAction(event.target.value as AuditAction | '')}
            aria-label="Filter by action"
          >
            <option value="">All actions</option>
            {ACTIONS.map((item) => (
              <option key={item} value={item}>
                {ACTION_LABELS[item]}
              </option>
            ))}
          </select>
          {action !== '' && (
            <button
              type="button"
              className="btn btn-ghost btn-sm clear-filters"
              onClick={() => setAction('')}
            >
              Clear filter
            </button>
          )}
          <span className="toolbar-note">Append-only · administrator only</span>
        </div>

        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Entity</th>
                <th>Detail</th>
                <th className="col-hide-narrow">IP</th>
              </tr>
            </thead>
            {data === null ? (
              <LoadingRows columns={6} />
            ) : (
              <tbody>
                {data.items.map((event) => (
                  <tr key={event.id}>
                    <td className="nowrap">{formatDateTimeShort(event.created_at)}</td>
                    <td>
                      <span className="actor">
                        <span className={`actor-role ${event.actor_role ?? 'system'}`}>
                          {event.actor_role ?? 'system'}
                        </span>
                        {event.actor_id ? (
                          <span className="mono">…{event.actor_id.slice(-6)}</span>
                        ) : (
                          <span className="muted">system</span>
                        )}
                      </span>
                    </td>
                    <td>
                      <span className={`action-pill ${event.action}`}>
                        {ACTION_LABELS[event.action]}
                      </span>
                    </td>
                    <td className="mono">{event.entity}</td>
                    <td className="detail-cell">{detailText(event.detail)}</td>
                    <td className="mono col-hide-narrow">{event.ip_address ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {data !== null && data.items.length === 0 && (
          <EmptyState
            title="No entries yet"
            hint="Sign-ins and account changes are recorded here as they happen."
          />
        )}

        {data !== null && data.total > 0 && (
          <Pager page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        )}
      </section>
    </>
  )
}
