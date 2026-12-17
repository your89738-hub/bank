import { useCallback, useEffect, useState, type FormEvent } from 'react'

import { ApiError, api } from '../api'
import { KeyIcon, PencilIcon, PlusIcon, SearchIcon, TrashIcon } from '../components/icons'
import {
  ConfirmDialog,
  EmptyState,
  LoadingRows,
  Modal,
  Notice,
  Pager,
  PasswordField,
  RolePill,
} from '../components/ui'
import {
  BRANCHES,
  type Branch,
  type Page,
  type Role,
  type User,
} from '../types'

type UsersPageProps = {
  currentUser: User
}

type Draft = {
  full_name: string
  email: string
  role: Role
  branch: Branch | ''
  password: string
  is_active: boolean
}

const EMPTY_DRAFT: Draft = {
  full_name: '',
  email: '',
  role: 'user',
  branch: '',
  password: '',
  is_active: true,
}

const PAGE_SIZE = 10

export function UsersPage({ currentUser }: UsersPageProps) {
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [role, setRole] = useState<Role | ''>('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<Page<User> | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [editing, setEditing] = useState<User | null>(null)
  const [creating, setCreating] = useState(false)
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT)
  const [formError, setFormError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState<User | null>(null)
  const [newPassword, setNewPassword] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [closingAccount, setClosingAccount] = useState<User | null>(null)
  const [closingPending, setClosingPending] = useState(false)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    setPage(1)
  }, [debouncedSearch, role])

  const load = useCallback(async () => {
    setError(null)
    try {
      setData(
        await api.users({
          search: debouncedSearch,
          role,
          page,
          limit: PAGE_SIZE,
        }),
      )
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load accounts.')
    }
  }, [debouncedSearch, role, page])

  useEffect(() => {
    void load()
  }, [load])

  const openCreate = () => {
    setDraft(EMPTY_DRAFT)
    setFormError(null)
    setEditing(null)
    setCreating(true)
  }

  const openEdit = (account: User) => {
    setDraft({
      full_name: account.full_name,
      email: account.email,
      role: account.role,
      branch: account.branch ?? '',
      password: '',
      is_active: account.is_active,
    })
    setFormError(null)
    setCreating(false)
    setEditing(account)
  }

  const closeForm = () => {
    setCreating(false)
    setEditing(null)
    setFormError(null)
  }

  const save = async (event: FormEvent) => {
    event.preventDefault()
    setFormError(null)
    if (draft.role === 'user' && draft.branch === '') {
      setFormError('Choose a branch for this General User.')
      return
    }
    setSaving(true)
    try {
      if (creating) {
        await api.createUser({
          email: draft.email.trim(),
          full_name: draft.full_name.trim(),
          role: draft.role,
          branch: draft.branch === '' ? null : draft.branch,
          password: draft.password,
        })
        setNotice(`Account created for ${draft.email.trim()}.`)
      } else if (editing) {
        await api.updateUser(editing.id, {
          full_name: draft.full_name.trim(),
          role: draft.role,
          branch: draft.branch === '' ? null : draft.branch,
          is_active: draft.is_active,
        })
        setNotice(`Account ${editing.email} updated.`)
      }
      closeForm()
      await load()
    } catch (cause) {
      setFormError(cause instanceof ApiError ? cause.message : 'Could not save the account.')
    } finally {
      setSaving(false)
    }
  }

  const resetPassword = async (event: FormEvent) => {
    event.preventDefault()
    if (!resetting) {
      return
    }
    setFormError(null)
    setSaving(true)
    try {
      await api.resetUserPassword(resetting.id, newPassword)
      setNotice(`Password reset for ${resetting.email}.`)
      setResetting(null)
      setNewPassword('')
    } catch (cause) {
      setFormError(cause instanceof ApiError ? cause.message : 'Could not reset the password.')
    } finally {
      setSaving(false)
    }
  }

  const closeAccount = async (account: User) => {
    setError(null)
    setClosingPending(true)
    try {
      await api.deleteUser(account.id)
      setNotice(`Account ${account.email} closed.`)
      setClosingAccount(null)
      await load()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not close the account.')
      setClosingAccount(null)
    } finally {
      setClosingPending(false)
    }
  }

  const formOpen = creating || editing !== null
  const isSelfDraft = editing !== null && editing.id === currentUser.id

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Accounts</h1>
            <span className="scope-badge admin">Administrator only</span>
          </div>
          <p>Create accounts and control who may sign in and which branch they cover.</p>
        </div>
        <button className="btn btn-primary" onClick={openCreate}>
          <PlusIcon size={16} /> New account
        </button>
      </div>

      {notice && (
        <Notice tone="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Notice>
      )}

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
              placeholder="Search name or email"
              aria-label="Search accounts"
            />
          </div>
          <select
            className="select"
            value={role}
            onChange={(event) => setRole(event.target.value as Role | '')}
            aria-label="Filter by role"
          >
            <option value="">All roles</option>
            <option value="admin">Administrators</option>
            <option value="user">General Users</option>
          </select>

          {(debouncedSearch !== '' || role !== '') && (
            <button
              type="button"
              className="btn btn-ghost btn-sm clear-filters"
              onClick={() => {
                setSearch('')
                setRole('')
              }}
            >
              Clear filters
            </button>
          )}
        </div>

        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Account</th>
                <th>Access</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            {data === null ? (
              <LoadingRows columns={4} />
            ) : (
              <tbody>
                {data.items.map((account) => (
                  <tr key={account.id}>
                    <td className="account-cell">
                      <span className="cell-name">
                        {account.full_name}
                        {account.id === currentUser.id && <span className="you-tag">you</span>}
                      </span>
                      <span className="cell-id">{account.email}</span>
                    </td>
                    <td className="access-cell">
                      <RolePill role={account.role} />
                      <span className="access-branch">{account.branch ?? 'All branches'}</span>
                    </td>
                    <td>
                      <span className={`state-pill ${account.is_active ? 'active' : 'closed'}`}>
                        {account.is_active ? 'Active' : 'Closed'}
                      </span>
                    </td>
                    <td className="cell-action">
                      <div className="row-actions">
                        <button
                          type="button"
                          className="icon-action"
                          title="Edit account"
                          aria-label={`Edit ${account.full_name}`}
                          onClick={() => openEdit(account)}
                        >
                          <PencilIcon />
                        </button>
                        <button
                          type="button"
                          className="icon-action"
                          title="Reset password"
                          aria-label={`Reset password for ${account.full_name}`}
                          onClick={() => {
                            setFormError(null)
                            setNewPassword('')
                            setResetting(account)
                          }}
                        >
                          <KeyIcon />
                        </button>
                        <button
                          type="button"
                          className="icon-action danger"
                          title="Close account"
                          aria-label={`Close account for ${account.full_name}`}
                          disabled={account.id === currentUser.id}
                          onClick={() => {
                            setError(null)
                            setClosingAccount(account)
                          }}
                        >
                          <TrashIcon />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {data !== null && data.items.length === 0 && (
          <EmptyState
            title="No matching accounts"
            hint="Try a different search term or create a new account."
          />
        )}

        {data !== null && data.total > 0 && (
          <Pager page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        )}
      </section>

      {formOpen && (
        <Modal
          title={creating ? 'New account' : 'Edit account'}
          subtitle={
            creating
              ? 'The person signs in with this email and password.'
              : 'A change revokes that account’s existing sessions.'
          }
          onClose={closeForm}
          footer={
            <>
              <button className="btn btn-ghost" onClick={closeForm} type="button">
                Cancel
              </button>
              <button className="btn btn-primary" type="submit" form="account-form" disabled={saving}>
                {saving ? 'Saving…' : creating ? 'Create account' : 'Save changes'}
              </button>
            </>
          }
        >
          <form id="account-form" className="form-grid" onSubmit={save}>
            {formError && (
              <div className="span-2">
                <Notice tone="error" onDismiss={() => setFormError(null)}>
                  {formError}
                </Notice>
              </div>
            )}

            <label className="field">
              <span>Full name</span>
              <input
                value={draft.full_name}
                onChange={(event) => setDraft({ ...draft, full_name: event.target.value })}
                minLength={1}
                required
              />
            </label>

            <label className="field">
              <span>Email</span>
              <input
                type="email"
                value={draft.email}
                onChange={(event) => setDraft({ ...draft, email: event.target.value })}
                disabled={!creating}
                required
              />
            </label>

            <label className="field">
              <span>Role</span>
              <select
                value={draft.role}
                disabled={isSelfDraft}
                onChange={(event) => setDraft({ ...draft, role: event.target.value as Role })}
              >
                <option value="user">General User</option>
                <option value="admin">Administrator</option>
              </select>
            </label>

            <label className="field">
              <span>Branch</span>
              <select
                value={draft.branch}
                onChange={(event) => setDraft({ ...draft, branch: event.target.value as Branch | '' })}
              >
                <option value="">{draft.role === 'admin' ? 'All branches (optional)' : 'Select a branch'}</option>
                {BRANCHES.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>

            {draft.role === 'user' && draft.branch === '' && (
              <p className="field-hint span-2">
                A General User needs a branch: uploaded forms take their branch from the uploader.
              </p>
            )}

            {creating && (
              <PasswordField
                label="Initial password"
                value={draft.password}
                onChange={(value) => setDraft({ ...draft, password: value })}
                minLength={12}
                autoComplete="new-password"
                required
                hint="At least 12 characters, with letters and digits."
              />
            )}

            {!creating && (
              <label className="field checkbox-field">
                <input
                  type="checkbox"
                  checked={draft.is_active}
                  disabled={isSelfDraft}
                  onChange={(event) => setDraft({ ...draft, is_active: event.target.checked })}
                />
                <span>Account can sign in</span>
              </label>
            )}
          </form>
        </Modal>
      )}

      {resetting && (
        <Modal
          title="Reset password"
          subtitle={`Set a new password for ${resetting.email}.`}
          onClose={() => setResetting(null)}
          footer={
            <>
              <button className="btn btn-ghost" onClick={() => setResetting(null)} type="button">
                Cancel
              </button>
              <button className="btn btn-primary" type="submit" form="reset-form" disabled={saving}>
                {saving ? 'Saving…' : 'Reset password'}
              </button>
            </>
          }
        >
          <form id="reset-form" onSubmit={resetPassword}>
            {formError && (
              <Notice tone="error" onDismiss={() => setFormError(null)}>
                {formError}
              </Notice>
            )}
            <PasswordField
              label="New password"
              value={newPassword}
              onChange={setNewPassword}
              minLength={12}
              autoComplete="new-password"
              required
              hint="At least 12 characters, with letters and digits."
            />
            <p className="field-hint">
              The account’s existing sessions stop working as soon as the password changes.
            </p>
          </form>
        </Modal>
      )}

      {closingAccount && (
        <ConfirmDialog
          title="Close account"
          message={`Close the account ${closingAccount.email}? The person will no longer be able to sign in. The record is kept for audit.`}
          confirmLabel="Close account"
          pendingLabel="Closing…"
          pending={closingPending}
          onConfirm={() => void closeAccount(closingAccount)}
          onCancel={() => setClosingAccount(null)}
        />
      )}
    </>
  )
}
