import { useCallback, useEffect, useState } from 'react'

import { ApiError, api } from '../api'
import { CustomerDetail } from '../components/CustomerDetail'
import {
  BuildingIcon,
  CalendarIcon,
  ClockIcon,
  CloudUploadIcon,
  PeopleIcon,
  UserIcon,
} from '../components/icons'
import {
  EmptyState,
  LoadingRows,
  Notice,
  StatusPill,
  ViewAllLink,
} from '../components/ui'
import { formatDate } from '../format'
import type { Customer, DashboardSummary, User } from '../types'

const WORKFLOW = [
  { title: 'Upload', hint: 'Receive forms' },
  { title: 'Preprocess', hint: 'Clean the scan' },
  { title: 'Extract', hint: 'Field boxes' },
  { title: 'Validate', hint: 'Format checks' },
  { title: 'Staff review', hint: 'Human check' },
  { title: 'Approval', hint: 'Record saved' },
  { title: 'RPA entry', hint: 'Approved only' },
]

type DashboardProps = {
  user: User
  onNavigate: (path: string) => void
}

export function DashboardPage({ user, onNavigate }: DashboardProps) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [recent, setRecent] = useState<Customer[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [nextSummary, page] = await Promise.all([
        api.summary(),
        api.customers({ limit: 5, page: 1 }),
      ])
      setSummary(nextSummary)
      setRecent(page.items)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load the dashboard.')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const isAdmin = user.role === 'admin'
  const largestBranch = Math.max(1, ...(summary?.branches.map((item) => item.count) ?? [1]))

  const cards = [
    {
      label: 'Customers',
      value: summary?.total_customers ?? 0,
      hint: isAdmin ? 'all branches' : 'your records',
      icon: <PeopleIcon />,
      tone: 'blue',
    },
    {
      label: 'Added today',
      value: summary?.customers_today ?? 0,
      hint: 'since local midnight',
      icon: <CalendarIcon />,
      tone: 'purple',
    },
    {
      label: 'Pending review',
      value: summary?.pending_customers ?? 0,
      hint: 'waiting for a person',
      icon: <ClockIcon />,
      tone: 'amber',
    },
    isAdmin
      ? {
          label: 'Accounts',
          value: summary?.users?.total ?? 0,
          hint: `${summary?.users?.active ?? 0} active`,
          icon: <UserIcon />,
          tone: 'teal',
        }
      : {
          label: 'Approved',
          value: summary?.approved_customers ?? 0,
          hint: 'records in the register',
          icon: <BuildingIcon />,
          tone: 'teal',
        },
  ]

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Dashboard</h1>
            <span className={`scope-badge ${isAdmin ? 'admin' : 'user'}`}>
              {isAdmin ? 'Administrator view' : 'Your records only'}
            </span>
          </div>
          <p>
            {isAdmin
              ? 'Customer management and document processing across the four branches.'
              : 'Your own customer records and processing status.'}
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => onNavigate('/forms')}>
          <CloudUploadIcon size={16} /> Upload a form
        </button>
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      <section className="stat-grid" aria-busy={summary === null}>
        {cards.map((card) => (
          <div className="stat-card" key={card.label}>
            <span className={`stat-icon ${card.tone}`} aria-hidden="true">
              {card.icon}
            </span>
            <div className="stat-copy">
              <span className="stat-label">{card.label}</span>
              {summary === null ? (
                <span className="skeleton stat-skeleton" aria-hidden="true" />
              ) : (
                <strong>{card.value.toLocaleString('en-US')}</strong>
              )}
              <small>{card.hint}</small>
            </div>
          </div>
        ))}
      </section>

      <div className="dashboard-grid">
        <section className="panel">
          <div className="panel-heading">
            <h2>Branch overview</h2>
            <span className="panel-note">{isAdmin ? 'all records' : 'your records'}</span>
          </div>
          <div className="table-wrap">
            <table className="table branch-table">
              <thead>
                <tr>
                  <th>Branch</th>
                  <th>Customers</th>
                  <th className="bar-cell" />
                </tr>
              </thead>
              <tbody>
                {(summary?.branches ?? []).map((row) => (
                  <tr key={row.branch}>
                    <td>{row.branch}</td>
                    <td>{row.count.toLocaleString('en-US')}</td>
                    <td>
                      <progress
                        className="progress"
                        max={largestBranch}
                        value={row.count}
                        aria-label={`${row.branch}: ${row.count} customer${row.count === 1 ? '' : 's'}`}
                      />
                    </td>
                  </tr>
                ))}
                {!summary &&
                  [0, 1, 2, 3].map((row) => (
                    <tr key={row} className="skeleton-row">
                      <td>
                        <span className="skeleton" />
                      </td>
                      <td>
                        <span className="skeleton short" />
                      </td>
                      <td>
                        <span className="skeleton" />
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="panel">
          <div className="panel-heading">
            <h2>{isAdmin ? 'Team' : 'Register'}</h2>
            <span className="panel-note">{isAdmin ? 'accounts' : 'status'}</span>
          </div>

          {isAdmin ? (
            <>
              <div className="tally-grid">
                <div className="tally">
                  <span>Accounts</span>
                  <strong>{summary?.users?.total ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>Active</span>
                  <strong>{summary?.users?.active ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>Admins</span>
                  <strong>{summary?.users?.admins ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>General</span>
                  <strong>{summary?.users?.general_users ?? 0}</strong>
                </div>
              </div>
              <button className="btn btn-ghost btn-block" onClick={() => onNavigate('/users')}>
                Manage accounts
              </button>
            </>
          ) : (
            <>
              <div className="tally-grid">
                <div className="tally">
                  <span>Approved</span>
                  <strong>{summary?.approved_customers ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>Pending</span>
                  <strong>{summary?.pending_customers ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>Rejected</span>
                  <strong>{summary?.rejected_customers ?? 0}</strong>
                </div>
                <div className="tally">
                  <span>Branch</span>
                  <strong className="tally-text">{user.branch ?? '—'}</strong>
                </div>
              </div>
              <button className="btn btn-ghost btn-block" onClick={() => onNavigate('/customers')}>
                Open your records
              </button>
            </>
          )}
        </section>
      </div>

      <section className="panel">
        <div className="panel-heading">
          <h2>Recent records</h2>
          <ViewAllLink onClick={() => onNavigate('/customers')} />
        </div>

        <div className="table-wrap">
          <table className="table customer-table">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Branch</th>
                <th>Opened</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            {recent === null ? (
              <LoadingRows columns={5} />
            ) : (
              <tbody>
                {recent.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <span className="cell-id mono">{row.customer_id}</span>
                      <span className={row.masked ? 'cell-name masked' : 'cell-name'}>
                        {row.full_name}
                      </span>
                    </td>
                    <td>{row.branch}</td>
                    <td className="nowrap">{formatDate(row.created_at)}</td>
                    <td>
                      <StatusPill status={row.status} />
                    </td>
                    <td className="cell-action">
                      <button className="link-btn" onClick={() => setSelected(row.id)}>
                        View
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {recent !== null && recent.length === 0 && (
          <EmptyState
            title="No customer records yet"
            hint="Records appear here once a form has been verified and approved."
          />
        )}
      </section>

      <section className="panel workflow-panel">
        <div className="panel-heading">
          <h2>Processing workflow</h2>
          <span className="panel-note">stages are read-only here</span>
        </div>
        <div className="workflow">
          {WORKFLOW.map((step, index) => (
            <div className="workflow-step" key={step.title}>
              <span className="step-index">{index + 1}</span>
              <strong>{step.title}</strong>
              <small>{step.hint}</small>
            </div>
          ))}
        </div>
      </section>

      {selected && (
        <CustomerDetail
          customerId={selected}
          canDelete={isAdmin || recent?.some((row) => row.id === selected && row.created_by === user.id) === true}
          onClose={() => setSelected(null)}
          onDeleted={() => {
            setSelected(null)
            void load()
          }}
        />
      )}
    </>
  )
}
