import { useEffect, useRef, useState, type ReactNode } from 'react'

import { initials } from '../format'
import type { User } from '../types'
import {
  BotIcon,
  ChartIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  CloudUploadIcon,
  CloseIcon,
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
  const contentRef = useRef<HTMLDivElement>(null)

  const items = NAV.filter((item) => !item.adminOnly || user.role === 'admin')
  const current = items.find((item) => route.startsWith(item.path)) ?? items[0]

  useEffect(() => {
    document.title = `${current?.label ?? 'Dashboard'} · OpenFlow AI`
  }, [current?.label])

  useEffect(() => {
    if (!profileOpen) {
      return
    }
    const onDown = (event: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(event.target as Node)) {
        setProfileOpen(false)
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setProfileOpen(false)
      }
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [profileOpen])

  useEffect(() => {
    if (!menuOpen) {
      return
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [menuOpen])

  const go = (path: string) => {
    setMenuOpen(false)
    setProfileOpen(false)
    onNavigate(path)
  }

  const skipToContent = () => {
    contentRef.current?.focus()
  }

  return (
    <div className="app-shell">
      <a
        className="skip-link"
        href="#main-content"
        onClick={(event) => {
          event.preventDefault()
          skipToContent()
        }}
      >
        Skip to main content
      </a>

      {menuOpen && (
        <div
          className="sidebar-scrim"
          role="presentation"
          onClick={() => setMenuOpen(false)}
        />
      )}

      <aside id="app-sidebar" className={`sidebar${menuOpen ? ' open' : ''}`}>
        <button
          type="button"
          className="sidebar-close"
          onClick={() => setMenuOpen(false)}
          aria-label="Close navigation"
        >
          <CloseIcon size={20} />
        </button>

        <a
          className="brand"
          href="#/dashboard"
          onClick={(event) => {
            event.preventDefault()
            go('/dashboard')
          }}
          aria-label="OpenFlow AI dashboard"
        >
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

        <nav className="side-nav" aria-label="Primary navigation">
          {items.map((item) => {
            const active = route.startsWith(item.path)
            return (
              <button
                type="button"
                key={item.path}
                className={`nav-link${active ? ' active' : ''}`}
                onClick={() => go(item.path)}
                aria-current={active ? 'page' : undefined}
              >
                <span className="nav-icon">{item.icon}</span>
                <span>{item.label}</span>
              </button>
            )
          })}
          <button type="button" className="nav-link nav-logout" onClick={onSignOut}>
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
            type="button"
            className="mobile-menu"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
            aria-controls="app-sidebar"
            aria-expanded={menuOpen}
          >
            <MenuIcon />
          </button>

          <div className="breadcrumb" aria-label="Breadcrumb">
            <span>Workspace</span>
            <ChevronRightIcon size={14} />
            <strong>{current?.label ?? 'Dashboard'}</strong>
          </div>

          <div className="top-actions">
            <div className="profile" ref={profileRef}>
              <button
                type="button"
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
                <div className="profile-menu" role="menu" aria-label="Account menu">
                  <div className="profile-menu-head">
                    <strong>{user.email}</strong>
                    <span>{user.branch ?? 'All branches'}</span>
                  </div>
                  <button type="button" role="menuitem" onClick={() => go('/settings')}>
                    <GearIcon size={16} /> Account settings
                  </button>
                  <button type="button" role="menuitem" onClick={onSignOut}>
                    <LogoutIcon size={16} /> Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div
          id="main-content"
          className="content-area"
          ref={contentRef}
          tabIndex={-1}
        >
          {children}
        </div>

        <footer className="footer">
          <span>© 2026 OpenFlow AI. All rights reserved.</span>
          <span className="footer-status">
            <span className="status-dot" aria-hidden="true" />
            Secure workspace · Role-based access
          </span>
        </footer>
      </main>
    </div>
  )
}
