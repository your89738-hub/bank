import { useEffect, useState } from 'react'

import { ApiError, api } from '../api'
import { formatDate, formatKyat } from '../format'
import type { Customer } from '../types'
import { Modal, Notice, StatusPill } from './ui'

type CustomerDetailProps = {
  customerId: string
  onClose: () => void
  onDeleted?: (customerId: string) => void
  canDelete: boolean
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="detail-field">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

export function CustomerDetail({
  customerId,
  onClose,
  onDeleted,
  canDelete,
}: CustomerDetailProps) {
  const [record, setRecord] = useState<Customer | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [confirming, setConfirming] = useState(false)

  useEffect(() => {
    let active = true
    api
      .customer(customerId)
      .then((row) => {
        if (active) {
          setRecord(row)
        }
      })
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof ApiError ? cause.message : 'Could not load the record.')
        }
      })
    return () => {
      active = false
    }
  }, [customerId])

  const remove = async () => {
    setDeleting(true)
    setError(null)
    try {
      await api.deleteCustomer(customerId)
      onDeleted?.(customerId)
      onClose()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not delete the record.')
      setConfirming(false)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <Modal
      title={record ? record.full_name : 'Customer record'}
      subtitle={record ? `${record.customer_id} · ${record.form_id}` : 'Loading…'}
      onClose={onClose}
      wide
      footer={
        confirming ? (
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setConfirming(false)}
              disabled={deleting}
            >
              Keep record
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void remove()}
              disabled={deleting}
            >
              {deleting ? 'Closing…' : 'Confirm close'}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn btn-ghost" onClick={onClose}>
              Close
            </button>
            {canDelete && (
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => setConfirming(true)}
                disabled={!record}
              >
                Close record
              </button>
            )}
          </>
        )
      }
    >
      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      {confirming && (
        <div className="confirm-banner" role="alert">
          <strong>Close this customer record?</strong>
          <span>The record is kept for audit and can no longer be edited.</span>
        </div>
      )}

      {record && (
        <>
          <div className="detail-headline">
            <div>
              <span className="detail-label">Status</span>
              <StatusPill status={record.status} />
            </div>
            <div>
              <span className="detail-label">Opened</span>
              <strong>{formatDate(record.created_at)}</strong>
            </div>
            <div>
              <span className="detail-label">Branch</span>
              <strong>{record.branch}</strong>
            </div>
          </div>

          <div className="detail-grid">
            <Field label="Full name" value={record.full_name} />
            <Field label="NRC number" value={record.nrc_number} />
            <Field label="Date of birth" value={formatDate(record.date_of_birth)} />
            <Field label="Phone number" value={record.phone_number} />
            <Field label="Address" value={record.address} />
            <Field label="Branch" value={record.branch} />
            <Field label="Account type" value={record.account_type} />
            <Field label="Initial deposit" value={formatKyat(record.initial_deposit)} />
          </div>
        </>
      )}

      {!record && !error && <p className="muted">Loading the record…</p>}
    </Modal>
  )
}
