import { useState, type FormEvent } from 'react'

import { ApiError, api } from '../api'
import { Notice } from '../components/ui'
import { formatDate } from '../format'
import type { User } from '../types'

type SettingsPageProps = {
  user: User
  onToken: (token: string) => void
}

export function SettingsPage({ user, onToken }: SettingsPageProps) {
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    setNotice(null)

    if (newPassword !== confirmPassword) {
      setError('The new passwords do not match.')
      return
    }

    setSaving(true)
    try {
      const result = await api.changePassword(currentPassword, newPassword)
      onToken(result.access_token)
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      setNotice('Password changed. Every other session for this account has been signed out.')
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not change the password.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Settings</h1>
          <p>Your account details and password.</p>
        </div>
      </div>

      <div className="settings-grid">
        <section className="panel">
          <div className="panel-heading">
            <h2>Profile</h2>
          </div>
          <dl className="profile-list">
            <div>
              <dt>Full name</dt>
              <dd>{user.full_name}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{user.email}</dd>
            </div>
            <div>
              <dt>Role</dt>
              <dd>{user.role === 'admin' ? 'Administrator' : 'General User'}</dd>
            </div>
            <div>
              <dt>Branch</dt>
              <dd>{user.branch ?? 'All branches'}</dd>
            </div>
            <div>
              <dt>Member since</dt>
              <dd>{formatDate(user.created_at)}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{user.is_active ? 'Active' : 'Closed'}</dd>
            </div>
          </dl>
          <p className="field-hint">
            Name, role and branch are managed by an administrator on the Accounts page.
          </p>
        </section>

        <section className="panel">
          <div className="panel-heading">
            <h2>Change password</h2>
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

          <form className="form-stack" onSubmit={submit}>
            <label className="field">
              <span>Current password</span>
              <input
                type="password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                autoComplete="current-password"
                required
              />
            </label>
            <label className="field">
              <span>New password</span>
              <input
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                autoComplete="new-password"
                minLength={12}
                required
              />
              <small>At least 12 characters, with letters and digits.</small>
            </label>
            <label className="field">
              <span>Repeat new password</span>
              <input
                type="password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                autoComplete="new-password"
                minLength={12}
                required
              />
            </label>

            <button className="btn btn-primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : 'Change password'}
            </button>
          </form>

          <p className="field-hint">
            Changing the password signs out every other session that uses this account.
          </p>
        </section>
      </div>
    </>
  )
}
