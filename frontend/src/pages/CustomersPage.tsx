import { useCallback, useEffect, useMemo, useState } from 'react'

import { ApiError, api } from '../api'
import { CustomerDetail } from '../components/CustomerDetail'
import { SearchIcon } from '../components/icons'
import {
  EmptyState,
  LoadingRows,
  Notice,
  Pager,
  StatusPill,
} from '../components/ui'
import { formatKyat } from '../format'
import { BRANCHES, type Branch, type Customer, type Page, type RecordStatus, type User } from '../types'

type CustomersPageProps = {
  user: User
}

const PAGE_SIZE = 10

export function CustomersPage({ user }: CustomersPageProps) {
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [branch, setBranch] = useState<Branch | ''>('')
  const [status, setStatus] = useState<RecordStatus | ''>('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<Page<Customer> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Customer | null>(null)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    setPage(1)
  }, [debouncedSearch, branch, status])

  const load = useCallback(async () => {
    setError(null)
    try {
      const result = await api.customers({
        search: debouncedSearch,
        branch,
        status,
        page,
        limit: PAGE_SIZE,
      })
      setData(result)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load customers.')
    }
  }, [debouncedSearch, branch, status, page])

  useEffect(() => {
    void load()
  }, [load])

  const hasFilters = useMemo(
    () => debouncedSearch !== '' || branch !== '' || status !== '',
    [debouncedSearch, branch, status],
  )

  const canDeleteSelected =
    selected !== null &&
    (user.role === 'admin' || selected.created_by === user.id)

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Customers</h1>
            <span className={`scope-badge ${user.role === 'admin' ? 'admin' : 'user'}`}>
              {user.role === 'admin' ? 'All branches' : 'Your records only'}
            </span>
          </div>
          <p>
            {user.role === 'admin'
              ? 'Every approved customer record, newest first.'
              : 'The records you created, newest first.'}
          </p>
        </div>
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      <section className="panel">
        <div className="toolbar">
          <div className="table-search">
            <SearchIcon />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search customer or form ID"
              aria-label="Search customers"
            />
          </div>

          <select
            className="select"
            value={branch}
            onChange={(event) => setBranch(event.target.value as Branch | '')}
            aria-label="Filter by branch"
          >
            <option value="">All branches</option>
            {BRANCHES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>

          <select
            className="select"
            value={status}
            onChange={(event) => setStatus(event.target.value as RecordStatus | '')}
            aria-label="Filter by status"
          >
            <option value="">All statuses</option>
            <option value="draft">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>

          {hasFilters && (
            <button
              type="button"
              className="btn btn-ghost btn-sm clear-filters"
              onClick={() => {
                setSearch('')
                setBranch('')
                setStatus('')
              }}
            >
              Clear filters
            </button>
          )}
        </div>

        <div className="table-wrap">
          <table className="table customer-table">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Branch</th>
                <th>Account</th>
                <th>Deposit</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            {data === null ? (
              <LoadingRows columns={6} />
            ) : (
              <tbody>
                {data.items.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <span className="cell-id mono">{row.customer_id}</span>
                      <span className={row.masked ? 'cell-name masked' : 'cell-name'}>
                        {row.full_name}
                      </span>
                    </td>
                    <td>{row.branch}</td>
                    <td>{row.account_type}</td>
                    <td className="nowrap">
                      {row.initial_deposit === null ? '—' : formatKyat(row.initial_deposit)}
                    </td>
                    <td>
                      <StatusPill status={row.status} />
                    </td>
                    <td className="cell-action">
                      <button className="link-btn" onClick={() => setSelected(row)}>
                        View
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {data !== null && data.items.length === 0 && (
          <EmptyState
            title={hasFilters ? 'No matching customers' : 'No customer records yet'}
            hint={
              hasFilters
                ? 'Try a different search term or clear the filters.'
                : 'Records appear here once a form has been verified and approved.'
            }
          />
        )}

        {data !== null && data.total > 0 && (
          <Pager page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        )}

        {data?.items.some((row) => row.masked) && (
          <p className="mask-note">
            Values you did not enter are masked. Open a record to see the real details.
          </p>
        )}
      </section>

      {selected && (
        <CustomerDetail
          customerId={selected.id}
          canDelete={canDeleteSelected}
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
