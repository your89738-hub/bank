import { useState, type FormEvent } from 'react'

import { ApiError, api } from '../api'
import {
  DATE_FIELDS,
  ENUM_OPTIONS,
  FIELD_GROUPS,
  FIELD_LABELS,
  FIELD_MAX_LENGTHS,
  FIELD_ORDER,
  MAX_DEPOSIT_MMK,
  NRC_PATTERN,
  PHONE_PATTERN,
  REQUIRED_FIELDS,
  isMachineCapable,
  isMultiLineField,
  isRequiredField,
  type FieldKey,
} from '../fields'
import { formatDate } from '../format'
import type { Extraction, FormRow, VerificationFields, VerificationResult } from '../types'
import { confidenceText, confidenceTitle, isLowConfidence } from './ExtractionDraft'
import { Notice } from './ui'

type VerificationFormProps = {
  row: FormRow
  extraction: Extraction | null
  onVerified: (result: VerificationResult) => void
}

type DraftValues = Record<FieldKey, string>

function initialValues(extraction: Extraction | null): DraftValues {
  const values = {} as DraftValues
  for (const field of FIELD_ORDER) {
    const value = extraction?.fields[field]
    values[field] = value === null || value === undefined ? '' : String(value)
  }
  return values
}

function fieldConfidence(field: FieldKey, extraction: Extraction | null) {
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

  const set = (field: FieldKey, value: string) => {
    setValues((current) => ({ ...current, [field]: value }))
  }

  const buildFields = (): VerificationFields | null => {
    const missing = REQUIRED_FIELDS.filter((field) => values[field].trim() === '')
    if (missing.length > 0) {
      setError(
        `Fill in all required fields before approving: ${missing
          .map((field) => FIELD_LABELS[field])
          .join(', ')}.`,
      )
      return null
    }
    if (!NRC_PATTERN.test(values.nrc_number.trim())) {
      setError('NRC number must look like 12/ABC(N)123456.')
      return null
    }
    if (!PHONE_PATTERN.test(values.phone_number.trim())) {
      setError('Phone number must be 09 followed by 7–9 digits, or +959.')
      return null
    }

    let deposit: number | null = null
    if (values.initial_deposit.trim() !== '') {
      const parsed = Number(values.initial_deposit)
      if (!Number.isInteger(parsed) || parsed < 0 || parsed > MAX_DEPOSIT_MMK) {
        setError(
          'Initial deposit must be a whole number of kyat between 0 and 1,000,000,000.',
        )
        return null
      }
      deposit = parsed
    }

    const fields: Partial<Record<FieldKey, unknown>> = {}
    for (const field of FIELD_ORDER) {
      if (field === 'branch') {
        fields.branch = row.branch
        continue
      }
      if (field === 'initial_deposit') {
        fields.initial_deposit = deposit
        continue
      }
      const raw = values[field].trim()
      fields[field] = raw === '' ? null : raw
    }
    return fields as VerificationFields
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
  const today = new Date().toISOString().slice(0, 10)
  const issues = extraction?.validation.issues ?? []
  const nrcDigits = extraction?.nrc_digits
  const hasNrcDigits = nrcDigits && (nrcDigits.township || nrcDigits.serial)

  const renderInput = (field: FieldKey) => {
    const inputId = `verify-${row.form_id}-${field}`
    const required = isRequiredField(field)
    const maxLength = FIELD_MAX_LENGTHS[field]
    const options = ENUM_OPTIONS[field]

    if (field === 'branch') {
      return <input id={inputId} type="text" value={row.branch} disabled readOnly />
    }

    if (options) {
      return (
        <select
          id={inputId}
          value={values[field]}
          onChange={(event) => set(field, event.target.value)}
          required={required}
          disabled={busy}
        >
          <option value="">{required ? `Select ${FIELD_LABELS[field].toLowerCase()}` : 'Not provided'}</option>
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      )
    }

    if (DATE_FIELDS.includes(field)) {
      return (
        <input
          id={inputId}
          type="date"
          value={values[field]}
          onChange={(event) => set(field, event.target.value)}
          max={field === 'form_date' ? undefined : today}
          required={required}
          disabled={busy}
        />
      )
    }

    if (field === 'initial_deposit') {
      return (
        <input
          id={inputId}
          type="number"
          min={0}
          max={MAX_DEPOSIT_MMK}
          step={1}
          value={values[field]}
          onChange={(event) => set(field, event.target.value)}
          placeholder="Optional"
          disabled={busy}
        />
      )
    }

    if (isMultiLineField(field)) {
      return (
        <textarea
          id={inputId}
          value={values[field]}
          onChange={(event) => set(field, event.target.value)}
          rows={2}
          maxLength={maxLength}
          required={required}
          disabled={busy}
        />
      )
    }

    return (
      <input
        id={inputId}
        type={field === 'phone_number' ? 'tel' : 'text'}
        value={values[field]}
        onChange={(event) => set(field, event.target.value)}
        placeholder={
          field === 'nrc_number'
            ? '12/ABC(N)123456'
            : field === 'phone_number'
              ? '09771234567'
              : undefined
        }
        maxLength={maxLength}
        required={required}
        disabled={busy}
      />
    )
  }

  return (
    <form className="verification-form" onSubmit={approve}>
      {!extraction && (
        <p className="extraction-empty">
          No extraction draft is available. Enter the M CB fields from the scanned form.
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
                    ? (FIELD_LABELS[issue.field as FieldKey] ?? issue.field)
                    : 'Form'}
                  :
                </strong>{' '}
                {issue.message}
              </span>
            </li>
          ))}
        </ul>
      )}

      {FIELD_GROUPS.map((group) => (
        <section className="verify-group" key={group.id}>
          <h4 className="verify-group-title">{group.title}</h4>
          <div className="verify-fields">
            {group.fields.map((field) => {
              const label = FIELD_LABELS[field]
              const inputId = `verify-${row.form_id}-${field}`
              const low = isLowConfidence(extraction, field)
              const wide = isMultiLineField(field)
              const extracted = extraction?.fields[field]
              const showMachineHint =
                extraction !== null &&
                extraction !== undefined &&
                DATE_FIELDS.includes(field) &&
                isMachineCapable(field, extraction.template_version) &&
                extracted !== null &&
                extracted !== undefined
              return (
                <div
                  className={`verify-field${low ? ' low-confidence' : ''}${wide ? ' verify-wide' : ''}`}
                  key={field}
                >
                  <div className="verify-label">
                    <label htmlFor={inputId}>{label}</label>
                    {fieldConfidence(field, extraction)}
                  </div>
                  {renderInput(field)}
                  {field === 'nrc_number' && hasNrcDigits && (
                    <small className="verify-hint">
                      Digits read on the form: {nrcDigits.township ?? '—'} /{' '}
                      {nrcDigits.serial ?? '—'}. Add the NRC type letters.
                    </small>
                  )}
                  {showMachineHint && (
                    <small className="verify-hint">
                      Machine read{low ? ' (low confidence)' : ''}:{' '}
                      {formatDate(String(extracted))}
                    </small>
                  )}
                </div>
              )
            })}
          </div>
        </section>
      ))}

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
        Approving encrypts and saves the 45 M CB fields to Customers. Optional fields may be
        left blank. RPA is not started.
      </p>
    </form>
  )
}
