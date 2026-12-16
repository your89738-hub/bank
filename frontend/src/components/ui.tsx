import { useEffect, type ReactNode } from 'react'

import { STATUS_LABELS, type RecordStatus } from '../types'
import { AlertIcon, ArrowRightIcon, CheckIcon, CloseIcon } from './icons'

export function StatusPill({ status }: { status: RecordStatus }) {
  return <span className={`status-pill ${status}`}>{STATUS_LABELS[status]}</span>
}

export function RolePill({ role }: { role: 'admin' | 'user' }) {
  return <span className={`role-pill ${role}`}>{role === 'admin' ? 'Administrator' : 'General User'}</span>
}

type NoticeProps = {
  tone: 'success' | 'error'
  children: ReactNode
  onDismiss?: () => void
}

export function Notice({ tone, children, onDismiss }: NoticeProps) {
  return (
    <div className={`notice ${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <span className="notice-icon">
        {tone === 'success' ? <CheckIcon size={16} /> : <AlertIcon size={16} />}
      </span>
      <span>{children}</span>
      {onDismiss && (
        <button className="notice-close" onClick={onDismiss} aria-label="Dismiss">
          <CloseIcon size={14} />
        </button>
      )}
    </div>
  )
}

type ModalProps = {
  title: string
  subtitle?: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
}

export function Modal({ title, subtitle, onClose, children, footer, wide }: ModalProps) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <div
        className={`modal${wide ? ' wide' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="modal-head">
          <div>
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <CloseIcon />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer && <footer className="modal-foot">{footer}</footer>}
      </div>
    </div>
  )
}

type PagerProps = {
  page: number
  pages: number
  total: number
  onChange: (page: number) => void
}

export function Pager({ page, pages, total, onChange }: PagerProps) {
  return (
    <div className="pager">
      <span className="pager-count">
        {total === 0 ? 'No records' : `${total.toLocaleString('en-US')} record${total === 1 ? '' : 's'}`}
      </span>
      <div className="pager-controls">
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => onChange(page - 1)}
          disabled={page <= 1}
        >
          Previous
        </button>
        <span className="pager-page">
          Page {page} of {Math.max(pages, 1)}
        </span>
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => onChange(page + 1)}
          disabled={page >= pages}
        >
          Next
        </button>
      </div>
    </div>
  )
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="empty-state">
      <strong>{title}</strong>
      {hint && <span>{hint}</span>}
    </div>
  )
}

export function LoadingRows({ columns }: { columns: number }) {
  return (
    <tbody>
      {[0, 1, 2].map((row) => (
        <tr key={row} className="skeleton-row">
          {Array.from({ length: columns }, (_, cell) => (
            <td key={cell}>
              <span className="skeleton" />
            </td>
          ))}
        </tr>
      ))}
    </tbody>
  )
}

export function ViewAllLink({ onClick }: { onClick: () => void }) {
  return (
    <button className="view-all" onClick={onClick}>
      View all <ArrowRightIcon size={14} />
    </button>
  )
}
