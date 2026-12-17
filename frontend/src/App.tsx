import { useEffect } from 'react'

import { AuthProvider, useAuth } from './auth'
import { AppShell } from './components/AppShell'
import { ShieldIcon } from './components/icons'
import { AuditPage } from './pages/AuditPage'
import { CustomersPage } from './pages/CustomersPage'
import { DashboardPage } from './pages/DashboardPage'
import { LoginPage } from './pages/LoginPage'
import { ReportsPage } from './pages/ReportsPage'
import { RpaPage } from './pages/RpaPage'
import { SettingsPage } from './pages/SettingsPage'
import { UploadsPage } from './pages/UploadsPage'
import { UsersPage } from './pages/UsersPage'
import { useHashRoute } from './router'

function Forbidden({ onBack }: { onBack: () => void }) {
  return (
    <section className="panel forbidden-panel">
      <span className="forbidden-icon" aria-hidden="true">
        <ShieldIcon size={28} />
      </span>
      <h2>Administrator permission is required</h2>
      <p className="muted">
        Your account is a General User, so account management, reports and the audit trail are not
        available.
      </p>
      <button type="button" className="btn btn-primary" onClick={onBack}>
        Back to dashboard
      </button>
    </section>
  )
}

function Screen() {
  const { user, loading, signIn, signOut, applyToken } = useAuth()
  const { route, navigate } = useHashRoute()

  useEffect(() => {
    if (!loading && !user) {
      document.title = 'Sign in · OpenFlow AI'
    }
  }, [loading, user])

  if (loading) {
    return (
      <div className="boot-screen" role="status" aria-live="polite">
        <span className="boot-logo" aria-hidden="true">
          <svg width="52" height="52" viewBox="0 0 48 48" fill="none">
            <path
              d="M6 30c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
              stroke="currentColor"
              strokeWidth="3.4"
              strokeLinecap="round"
            />
            <path
              d="M6 38c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
              stroke="currentColor"
              strokeWidth="3.4"
              strokeLinecap="round"
              opacity="0.55"
            />
            <path
              d="M6 22c5.5 0 5.5-9 11-9s5.5 9 11 9 5.5-9 11-9"
              stroke="currentColor"
              strokeWidth="3.4"
              strokeLinecap="round"
              opacity="0.3"
            />
          </svg>
        </span>
        <span>Loading OpenFlow AI…</span>
        <span className="boot-bar" aria-hidden="true" />
      </div>
    )
  }

  if (!user) {
    return <LoginPage onSignIn={signIn} />
  }

  const isAdmin = user.role === 'admin'
  const needsAdmin =
    route.startsWith('/users') || route.startsWith('/audit') || route.startsWith('/reports')

  let page
  if (needsAdmin && !isAdmin) {
    page = <Forbidden onBack={() => navigate('/dashboard')} />
  } else if (route.startsWith('/forms')) {
    page = <UploadsPage user={user} />
  } else if (route.startsWith('/customers')) {
    page = <CustomersPage user={user} />
  } else if (route.startsWith('/rpa')) {
    page = <RpaPage user={user} />
  } else if (route.startsWith('/reports')) {
    page = <ReportsPage />
  } else if (route.startsWith('/users')) {
    page = <UsersPage currentUser={user} />
  } else if (route.startsWith('/audit')) {
    page = <AuditPage />
  } else if (route.startsWith('/settings')) {
    page = <SettingsPage user={user} onToken={applyToken} />
  } else {
    page = <DashboardPage user={user} onNavigate={navigate} />
  }

  return (
    <AppShell
      user={user}
      route={route}
      onNavigate={navigate}
      onSignOut={() => {
        void signOut()
        navigate('/dashboard')
      }}
    >
      <div className="page-view" key={route}>
        {page}
      </div>
    </AppShell>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <Screen />
    </AuthProvider>
  )
}
