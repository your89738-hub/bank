import { AuthProvider, useAuth } from './auth'
import { AppShell } from './components/AppShell'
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
    <section className="panel">
      <div className="panel-heading">
        <h2>Administrator permission is required</h2>
      </div>
      <p className="muted">
        Your account is a General User, so account management and the audit trail are not
        available.
      </p>
      <button className="btn btn-primary" onClick={onBack}>
        Back to dashboard
      </button>
    </section>
  )
}

function Screen() {
  const { user, loading, signIn, signOut, applyToken } = useAuth()
  const { route, navigate } = useHashRoute()

  if (loading) {
    return (
      <div className="boot-screen">
        <span className="boot-mark" aria-hidden="true" />
        <span>Loading OpenFlow AI…</span>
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
      {page}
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
