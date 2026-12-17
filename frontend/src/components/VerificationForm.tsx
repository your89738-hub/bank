import { useState, type FormEvent } from 'react'

import { ApiError, api } from '../api'
import { formatDate } from '../format'
import type {
  AccountType,
  ExtractedFieldValues,
  Extraction,
  FormRow,
  VerificationFields,
  VerificationResult,
} from '../types'
import {
  confidenceText,
  confidenceTitle,
  FIELD_LABELS,
  FIELD_ORDER,
  isLowConfidence,
} from './ExtractionDraft'
import { Notice } from './ui'

type VerificationFormProps = {
  row: FormRow
  extraction: Extraction | null
  onVerified: (result: VerificationResult) => void
}

type DraftValues = {
  full_name: string
  nrc_number: string
  date_of_birth: string
  phone_number: string
  address: string
  account_type: AccountType | ''
  initial_deposit: string
}

function initialValues(extraction: Extraction | null): DraftValues {
  const fields = extraction?.fields
  return {
    full_name: fields?.full_name ?? '',
    nrc_number: fields?.nrc_number ?? '',
    date_of_birth: fields?.date_of_birth ?? '',
    phone_number: fields?.phone_number ?? '',
    address: fields?.address ?? '',
    account_type: fields?.account_type ?? '',
    initial_deposit:
      fields?.initial_deposit === null || fields?.initial_deposit === undefined
        ? ''
        : String(fields.initial_deposit),
  }
}

function fieldConfidence(field: keyof ExtractedFieldValues, extraction: Extraction | null) {
  const text = confidenceText(extraction?.confidence[field])
  if (!text) {
    return null
  }
  const low = isLowConfidence(extraction, field)
  return (
    <span className={`confidence-badge${low ? ' low' : ''}`} title={confidenceTitle(low)}>
      {text}
    </span>
  )
}

export function VerificationForm({ row, extraction, onVerified }: VerificationFormProps) {
  const [values, setValues] = useState<DraftValues>(() => initialValues(extraction))
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<'approve' | 'reject' | null>(null)
  const [confirmingReject, setConfirmingReject] = useState(false)

  const set = <K extends keyof DraftValues>(key: K, value: DraftValues[K]) => {
    setValues((current) => ({ ...current, [key]: value }))
  }

  const buildFields = (): VerificationFields | null => {
    const required = [
      values.full_name,
      values.nrc_number,
      values.date_of_birth,
      values.phone_number,
      values.address,
    ]
    if (required.some((value) => value.trim() === '')) {
      setError('Fill in all eight fields before approving the form.')
      return null
    }
    if (!values.account_type) {
      setError('Choose Savings or Current for the account type.')
      return null
    }
    const deposit = Number(values.initial_deposit)
    if (values.initial_deposit.trim() === '' || !Number.isInteger(deposit) || deposit < 0) {
      setError('Initial deposit must be a whole number of kyat.')
      return null
    }
    return {
      full_name: values.full_name.trim(),
      nrc_number: values.nrc_number.trim(),
      date_of_birth: values.date_of_birth,
      phone_number: values.phone_number.trim(),
      address: values.address.trim(),
      branch: row.branch,
      account_type: values.account_type,
      initial_deposit: deposit,
    }
  }

  const approve = async (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    const fields = buildFields()
    if (!fields) {
      return
    }
    setPending('approve')
    try {
      const result = await api.verifyForm(row.form_id, {
        decision: 'approve',
        fields,
        note: note.trim() || undefined,
      })
      onVerified(result)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not approve the form.')
      setPending(null)
    }
  }

  const reject = async () => {
    setError(null)
    setPending('reject')
    try {
      const result = await api.verifyForm(row.form_id, {
        decision: 'reject',
        note: note.trim() || undefined,
      })
      onVerified(result)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not reject the form.')
      setPending(null)
      setConfirmingReject(false)
    }
  }

  const busy = pending !== null
  const issues = extraction?.validation.issues ?? []
  const nrcDigits = extraction?.nrc_digits
  const hasNrcDigits = nrcDigits && (nrcDigits.township || nrcDigits.serial)

  return (
    <form className="verification-form" onSubmit={approve}>
      {!extraction && (
        <p className="extraction-empty">
          No extraction draft is available. Enter the eight fields from the scanned form.
        </p>
      )}
      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      {issues.length > 0 && (
        <ul className="extraction-issues">
          {issues.map((issue, index) => (
            <li key={`${issue.code}-${issue.field ?? 'form'}-${index}`}>
              <span className={`issue-pill ${issue.severity}`}>{issue.severity}</span>
              <span>
                <strong>
                  {issue.field
                    ? (FIELD_LABELS[issue.field as keyof ExtractedFieldValues] ?? issue.field)
                    : 'Form'}
                  :
                </strong>{' '}
                {issue.message}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="verify-fields">
        {FIELD_ORDER.map((field) => {
          const label = FIELD_LABELS[field]
          const inputId = `verify-${row.form_id}-${field}`
          const low = isLowConfidence(extraction, field)
          if (field === 'branch') {
            return (
              <div className="verify-field" key={field}>
                <label htmlFor={inputId}>
                  {label}
                  <span className="verify-tag">Fixed from uploader profile</span>
                </label>
                <input id={inputId} type="text" value={row.branch} disabled readOnly />
              </div>
            )
          }

          let input
          if (field === 'full_name') {
            input = (
              <input
                id={inputId}
                type="text"
                value={values.full_name}
                onChange={(event) => set('full_name', event.target.value)}
                maxLength={120}
                required
                disabled={busy}
              />
            )
          } else if (field === 'nrc_number') {
            input = (
              <>
                <input
                  id={inputId}
                  type="text"
                  value={values.nrc_number}
                  onChange={(event) => set('nrc_number', event.target.value)}
                  placeholder="12/ABC(N)123456"
                  maxLength={40}
                  required
                  disabled={busy}
                />
                {hasNrcDigits && (
                  <small className="verify-hint">
                    Digits read on the form: {nrcDigits.township ?? '—'} /{' '}
                    {nrcDigits.serial ?? '—'}. Add the NRC type letters.
                  </small>
                )}
              </>
            )
          } else if (field === 'date_of_birth') {
            input = (
              <input
                id={inputId}
                type="date"
                value={values.date_of_birth}
                onChange={(event) => set('date_of_birth', event.target.value)}
                max={new Date().toISOString().slice(0, 10)}
                required
                disabled={busy}
              />
            )
          } else if (field === 'phone_number') {
            input = (
              <input
                id={inputId}
                type="tel"
                value={values.phone_number}
                onChange={(event) => set('phone_number', event.target.value)}
                placeholder="09771234567"
                maxLength={15}
                required
                disabled={busy}
              />
            )
          } else if (field === 'address') {
            input = (
              <textarea
                id={inputId}
                value={values.address}
                onChange={(event) => set('address', event.target.value)}
                rows={2}
                maxLength={250}
                required
                disabled={busy}
              />
            )
          } else if (field === 'account_type') {
            input = (
              <select
                id={inputId}
                value={values.account_type}
                onChange={(event) =>
                  set('account_type', event.target.value as AccountType | '')
                }
                required
                disabled={busy}
              >
                <option value="">Select account type</option>
                <option value="Savings">Savings</option>
                <option value="Current">Current</option>
              </select>
            )
          } else {
            input = (
              <input
                id={inputId}
                type="number"
                min={0}
                step={1}
                value={values.initial_deposit}
                onChange={(event) => set('initial_deposit', event.target.value)}
                placeholder="50000"
                required
                disabled={busy}
              />
            )
          }

          const extractedText =
            field === 'date_of_birth' && extraction?.fields.date_of_birth
              ? formatDate(extraction.fields.date_of_birth)
              : null

          return (
            <div
              className={`verify-field${low ? ' low-confidence' : ''}`}
              key={field}
            >
              <label htmlFor={inputId}>
                {label}
                {fieldConfidence(field, extraction)}
              </label>
              {input}
              {extractedText && (
                <small className="verify-hint">
                  Machine read{low ? ' (low confidence)' : ''}: {extractedText}
                </small>
              )}
            </div>
          )
        })}
      </div>

      <div className="verify-note">
        <label htmlFor={`verification-note-${row.form_id}`}>
          Note <span className="verify-tag">Optional</span>
        </label>
        <input
          id={`verification-note-${row.form_id}`}
          type="text"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          maxLength={500}
          placeholder="Reason for rejection or a short correction note"
          disabled={busy}
        />
      </div>

      {confirmingReject && (
        <div className="confirm-banner" role="alert">
          <strong>Reject this form?</strong>
          <span>No customer record will be created. This cannot be undone.</span>
        </div>
      )}

      <div className="verify-actions">
        {confirmingReject ? (
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setConfirmingReject(false)}
              disabled={busy}
            >
              Keep form
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void reject()}
              disabled={busy}
            >
              {pending === 'reject' ? 'Rejecting…' : 'Confirm reject'}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => setConfirmingReject(true)}
              disabled={busy}
            >
              Reject form
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {pending === 'approve' ? 'Saving…' : 'Approve and save'}
            </button>
          </>
        )}
      </div>
      <p className="extraction-note">
        Approving encrypts and saves the eight fields to Customers. RPA is not started.
      </p>
    </form>
  )
}
