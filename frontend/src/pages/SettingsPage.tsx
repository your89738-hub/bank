import { useState, type FormEvent } from 'react'

import { ApiError, api } from '../api'
import { CheckIcon } from '../components/icons'
import { Notice, PasswordField, RolePill } from '../components/ui'
import { formatDate, initials } from '../format'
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

  const longEnough = newPassword.length >= 12
  const hasLetters = /[A-Za-z]/.test(newPassword)
  const hasDigits = /\d/.test(newPassword)
  const passwordsMatch = confirmPassword !== '' && newPassword === confirmPassword
  const newPasswordValid = longEnough && hasLetters && hasDigits
  const canSubmit =
    currentPassword !== '' && newPasswordValid && passwordsMatch && !saving

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    setNotice(null)

    if (!newPasswordValid) {
      setError('The new password must be at least 12 characters and include letters and digits.')
      return
    }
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
          <div className="profile-header">
            <span className="avatar avatar-lg">{initials(user.full_name)}</span>
            <div className="profile-header-copy">
              <strong>{user.full_name}</strong>
              <span>{user.email}</span>
            </div>
            <RolePill role={user.role} />
          </div>
          <dl className="profile-list">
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
              <dd>
                <span className={`state-pill ${user.is_active ? 'active' : 'closed'}`}>
                  {user.is_active ? 'Active' : 'Closed'}
                </span>
              </dd>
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
            <PasswordField
              label="Current password"
              value={currentPassword}
              onChange={setCurrentPassword}
              autoComplete="current-password"
              required
            />

            <PasswordField
              label="New password"
              value={newPassword}
              onChange={setNewPassword}
              autoComplete="new-password"
              minLength={12}
              required
              hint={
                <ul className="requirements" aria-label="Password requirements">
                  <li className={longEnough ? 'met' : undefined}>
                    <span className="req-mark" aria-hidden="true">
                      {longEnough && <CheckIcon size={12} />}
                    </span>
                    At least 12 characters
                  </li>
                  <li className={hasLetters && hasDigits ? 'met' : undefined}>
                    <span className="req-mark" aria-hidden="true">
                      {hasLetters && hasDigits && <CheckIcon size={12} />}
                    </span>
                    Includes both letters and digits
                  </li>
                </ul>
              }
            />

            <PasswordField
              label="Repeat new password"
              value={confirmPassword}
              onChange={setConfirmPassword}
              autoComplete="new-password"
              minLength={12}
              required
              hint={
                confirmPassword !== '' ? (
                  <span className={passwordsMatch ? 'match-note ok' : 'match-note error'}>
                    {passwordsMatch ? 'Passwords match.' : 'Passwords do not match yet.'}
                  </span>
                ) : undefined
              }
            />

            <button className="btn btn-primary" type="submit" disabled={!canSubmit}>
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
