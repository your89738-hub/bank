import { useEffect, useRef, useState, type ReactNode } from 'react'

import { initials } from '../format'
import type { User } from '../types'
import {
  BotIcon,
  ChartIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  CloudUploadIcon,
  GearIcon,
  HomeIcon,
  LogoutIcon,
  MenuIcon,
  PeopleIcon,
  ShieldIcon,
  UserIcon,
} from './icons'

type NavItem = {
  path: string
  label: string
  icon: ReactNode
  adminOnly?: boolean
}

const NAV: NavItem[] = [
  { path: '/dashboard', label: 'Dashboard', icon: <HomeIcon /> },
  { path: '/forms', label: 'Uploads', icon: <CloudUploadIcon /> },
  { path: '/customers', label: 'Customers', icon: <PeopleIcon /> },
  { path: '/rpa', label: 'RPA activity', icon: <BotIcon /> },
  { path: '/reports', label: 'Reports', icon: <ChartIcon />, adminOnly: true },
  { path: '/users', label: 'Accounts', icon: <UserIcon />, adminOnly: true },
  { path: '/audit', label: 'Audit trail', icon: <ShieldIcon />, adminOnly: true },
  { path: '/settings', label: 'Settings', icon: <GearIcon /> },
]

type AppShellProps = {
  user: User
  route: string
  onNavigate: (path: string) => void
  onSignOut: () => void
  children: ReactNode
}

export function AppShell({ user, route, onNavigate, onSignOut, children }: AppShellProps) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const profileRef = useRef<HTMLDivElement>(null)

  const items = NAV.filter((item) => !item.adminOnly || user.role === 'admin')
  const current = items.find((item) => route.startsWith(item.path)) ?? items[0]

  useEffect(() => {
    if (!profileOpen) {
      return
    }
    const onDown = (event: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(event.target as Node)) {
        setProfileOpen(false)
      }
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [profileOpen])

  const go = (path: string) => {
    setMenuOpen(false)
    setProfileOpen(false)
    onNavigate(path)
  }

  return (
    <div className="app-shell">
      {menuOpen && <div className="sidebar-scrim" onClick={() => setMenuOpen(false)} />}

      <aside className={`sidebar${menuOpen ? ' open' : ''}`}>
        <a className="brand" href="#/dashboard" onClick={() => setMenuOpen(false)}>
          <span className="brand-mark">
            <svg width="44" height="44" viewBox="0 0 48 48" fill="none" aria-hidden="true">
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
          <span>
            <strong>OpenFlow AI</strong>
            <small>Banking Automation</small>
          </span>
        </a>

        <nav className="side-nav">
          {items.map((item) => (
            <button
              key={item.path}
              className={`nav-link${route.startsWith(item.path) ? ' active' : ''}`}
              onClick={() => go(item.path)}
            >
              <span className="nav-icon">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
          <button className="nav-link nav-logout" onClick={onSignOut}>
            <span className="nav-icon">
              <LogoutIcon />
            </span>
            <span>Sign out</span>
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-wave" aria-hidden="true" />
          <p>
            Smarter Processing
            <br />
            Brighter Banking
          </p>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <button
            className="mobile-menu"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label="Open menu"
          >
            <MenuIcon />
          </button>

          <div className="breadcrumb">
            <span>Workspace</span>
            <ChevronRightIcon size={14} />
            <strong>{current?.label ?? 'Dashboard'}</strong>
          </div>

          <div className="top-actions">
            <div className="profile" ref={profileRef}>
              <button
                className="profile-button"
                onClick={() => setProfileOpen((open) => !open)}
                aria-haspopup="menu"
                aria-expanded={profileOpen}
              >
                <span className="avatar">{initials(user.full_name)}</span>
                <span className="profile-text">
                  <strong>{user.full_name}</strong>
                  <small>{user.role === 'admin' ? 'Administrator' : 'General User'}</small>
                </span>
                <ChevronDownIcon size={14} />
              </button>

              {profileOpen && (
                <div className="profile-menu" role="menu">
                  <div className="profile-menu-head">
                    <strong>{user.email}</strong>
                    <span>{user.branch ?? 'All branches'}</span>
                  </div>
                  <button role="menuitem" onClick={() => go('/settings')}>
                    <GearIcon size={16} /> Account settings
                  </button>
                  <button role="menuitem" onClick={onSignOut}>
                    <LogoutIcon size={16} /> Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div className="content-area">{children}</div>

        <footer className="footer">
          <span>© 2026 OpenFlow AI. All rights reserved.</span>
          <span>Sandbox environment / Sample data only</span>
        </footer>
      </main>
    </div>
  )
}
