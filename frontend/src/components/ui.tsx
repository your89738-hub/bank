import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { STATUS_LABELS, type RecordStatus } from '../types'
import {
  AlertIcon,
  ArrowRightIcon,
  CheckIcon,
  CloseIcon,
  EyeIcon,
  InboxIcon,
} from './icons'

export function StatusPill({ status }: { status: RecordStatus }) {
  return <span className={`status-pill ${status}`}>{STATUS_LABELS[status]}</span>
}

export function RolePill({ role }: { role: 'admin' | 'user' }) {
  return <span className={`role-pill ${role}`}>{role === 'admin' ? 'Administrator' : 'General User'}</span>
}

export function Spinner({ label = 'Working' }: { label?: string }) {
  return <span className="spinner" role="status" aria-label={label} />
}

type NoticeProps = {
  tone: 'success' | 'error'
  children: ReactNode
  onDismiss?: () => void
}

export function Notice({ tone, children, onDismiss }: NoticeProps) {
  return (
    <div className={`notice ${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <span className="notice-icon" aria-hidden="true">
        {tone === 'success' ? <CheckIcon size={16} /> : <AlertIcon size={16} />}
      </span>
      <span className="notice-body">{children}</span>
      {onDismiss && (
        <button
          type="button"
          className="notice-close"
          onClick={onDismiss}
          aria-label="Dismiss notification"
        >
          <CloseIcon size={14} />
        </button>
      )}
    </div>
  )
}

type PasswordFieldProps = {
  label: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  placeholder?: string
  minLength?: number
  maxLength?: number
  required?: boolean
  disabled?: boolean
  hint?: ReactNode
}

export function PasswordField({
  label,
  value,
  onChange,
  autoComplete,
  placeholder,
  minLength,
  maxLength,
  required,
  disabled,
  hint,
}: PasswordFieldProps) {
  const id = useId()
  const [visible, setVisible] = useState(false)

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="password-control">
        <input
          id={id}
          type={visible ? 'text' : 'password'}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          autoComplete={autoComplete}
          placeholder={placeholder}
          minLength={minLength}
          maxLength={maxLength}
          required={required}
          disabled={disabled}
        />
        <button
          type="button"
          className="password-toggle"
          onClick={() => setVisible((open) => !open)}
          aria-label={visible ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
          aria-pressed={visible}
          disabled={disabled}
        >
          <EyeIcon size={15} />
          <span>{visible ? 'Hide' : 'Show'}</span>
        </button>
      </div>
      {hint && <div className="password-hint">{hint}</div>}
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
  const titleId = useId()
  const subtitleId = useId()
  const dialogRef = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    document.body.classList.add('modal-open')
    dialogRef.current?.focus()

    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onCloseRef.current()
        return
      }
      if (event.key !== 'Tab') {
        return
      }
      const dialog = dialogRef.current
      if (!dialog) {
        return
      }
      const focusable = Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => !element.hasAttribute('hidden'))
      if (focusable.length === 0) {
        event.preventDefault()
        dialog.focus()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      const active = document.activeElement
      if (event.shiftKey) {
        if (active === first || active === dialog) {
          event.preventDefault()
          last?.focus()
        }
      } else if (active === last) {
        event.preventDefault()
        first?.focus()
      }
    }

    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.classList.remove('modal-open')
      previouslyFocused?.focus?.()
    }
  }, [])

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        ref={dialogRef}
        className={`modal${wide ? ' wide' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={subtitle ? subtitleId : undefined}
        tabIndex={-1}
      >
        <header className="modal-head">
          <div>
            <h2 id={titleId}>{title}</h2>
            {subtitle && <p id={subtitleId}>{subtitle}</p>}
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close dialog">
            <CloseIcon />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer && <footer className="modal-foot">{footer}</footer>}
      </div>
    </div>
  )
}

type ConfirmDialogProps = {
  title: string
  message: string
  confirmLabel: string
  pendingLabel?: string
  tone?: 'danger' | 'primary'
  pending?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  pendingLabel = 'Working…',
  tone = 'danger',
  pending = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  return (
    <Modal
      title={title}
      onClose={() => {
        if (!pending) {
          onCancel()
        }
      }}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onCancel} disabled={pending}>
            Cancel
          </button>
          <button
            type="button"
            className={`btn ${tone === 'primary' ? 'btn-primary' : 'btn-danger'}`}
            onClick={onConfirm}
            disabled={pending}
          >
            {pending && <Spinner />}
            {pending ? pendingLabel : confirmLabel}
          </button>
        </>
      }
    >
      <p className="confirm-message">{message}</p>
    </Modal>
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
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => onChange(page - 1)}
          disabled={page <= 1}
        >
          Previous
        </button>
        <span className="pager-page" aria-live="polite">
          Page {page} of {Math.max(pages, 1)}
        </span>
        <button
          type="button"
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
      <span className="empty-icon" aria-hidden="true">
        <InboxIcon size={22} />
      </span>
      <strong>{title}</strong>
      {hint && <span>{hint}</span>}
    </div>
  )
}

export function LoadingRows({ columns, label = 'Loading records' }: { columns: number; label?: string }) {
  return (
    <tbody aria-busy="true" aria-label={label}>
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

export function ViewAllLink({ onClick, label = 'View all' }: { onClick: () => void; label?: string }) {
  return (
    <button type="button" className="view-all" onClick={onClick}>
      {label} <ArrowRightIcon size={14} />
    </button>
  )
}
