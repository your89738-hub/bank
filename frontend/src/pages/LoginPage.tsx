import { useState, type FormEvent } from 'react'

import { ApiError } from '../api'
import { CheckIcon, ShieldIcon } from '../components/icons'
import { Notice, PasswordField, Spinner } from '../components/ui'

type LoginPageProps = {
  onSignIn: (email: string, password: string) => Promise<void>
}

const POINTS = [
  'Structured extraction — digits, checkboxes and fixed values read locally',
  'Every record verified by a person before approval',
  'Customer data encrypted at field level and scoped by role',
]

export function LoginPage({ onSignIn }: LoginPageProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    setPending(true)
    try {
      await onSignIn(email.trim(), password)
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Sign in failed. Please try again.',
      )
      setPending(false)
    }
  }

  return (
    <div className="login-shell">
      <section className="login-brand" aria-label="About OpenFlow AI">
        <div className="login-brand-glow" aria-hidden="true" />
        <div className="login-brand-inner">
          <span className="brand-mark">
            <svg width="56" height="56" viewBox="0 0 48 48" fill="none" aria-hidden="true">
              <path
                d="M6 32c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
                stroke="currentColor"
                strokeWidth="3.4"
                strokeLinecap="round"
              />
              <path
                d="M6 40c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
                stroke="currentColor"
                strokeWidth="3.4"
                strokeLinecap="round"
                opacity="0.55"
              />
              <path
                d="M6 24c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
                stroke="currentColor"
                strokeWidth="3.4"
                strokeLinecap="round"
                opacity="0.3"
              />
            </svg>
          </span>
          <h1>OpenFlow AI</h1>
          <p className="login-tagline">Banking automation for the four branches.</p>
          <ul className="login-points">
            {POINTS.map((point) => (
              <li key={point}>
                <span className="point-check">
                  <CheckIcon size={14} />
                </span>
                {point}
              </li>
            ))}
          </ul>
          <p className="login-foot">Smarter Processing · Brighter Banking</p>
        </div>
        <div className="login-wave" aria-hidden="true" />
      </section>

      <section className="login-panel">
        <form className="login-card" onSubmit={submit} aria-busy={pending}>
          <span className="login-card-badge">
            <ShieldIcon size={14} /> Secure sign in
          </span>
          <h2>Welcome back</h2>
          <p className="login-sub">
            Use the account your administrator created. There is no self-registration.
          </p>

          {error && (
            <Notice tone="error" onDismiss={() => setError(null)}>
              {error}
            </Notice>
          )}

          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="username"
              placeholder="you@bank.example"
              autoFocus
              disabled={pending}
              required
            />
          </label>

          <PasswordField
            label="Password"
            value={password}
            onChange={setPassword}
            autoComplete="current-password"
            placeholder="At least 12 characters"
            disabled={pending}
            required
          />

          <button className="btn btn-primary btn-block" type="submit" disabled={pending}>
            {pending && <Spinner label="Signing in" />}
            {pending ? 'Signing in…' : 'Sign in'}
          </button>

          <p className="login-help">
            Locked out? Ask an administrator to reset your password.
          </p>
        </form>
      </section>
    </div>
  )
}
