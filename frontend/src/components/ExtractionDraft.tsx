import { formatDate, formatKyat } from '../format'
import type { ExtractedFieldValues, Extraction } from '../types'

export const FIELD_ORDER: Array<keyof ExtractedFieldValues> = [
  'full_name',
  'nrc_number',
  'date_of_birth',
  'phone_number',
  'address',
  'branch',
  'account_type',
  'initial_deposit',
]

export const FIELD_LABELS: Record<keyof ExtractedFieldValues, string> = {
  full_name: 'Full name',
  nrc_number: 'NRC number',
  date_of_birth: 'Date of birth',
  phone_number: 'Phone number',
  address: 'Address',
  branch: 'Branch',
  account_type: 'Account type',
  initial_deposit: 'Initial deposit',
}

function missingHint(field: keyof ExtractedFieldValues): string {
  if (field === 'full_name' || field === 'address') {
    return 'Entered at verification'
  }
  if (field === 'nrc_number') {
    return 'Letters entered at verification'
  }
  return 'Not recognised'
}

function fieldText(extraction: Extraction, field: keyof ExtractedFieldValues): string | null {
  const value = extraction.fields[field]
  if (value === null || value === undefined) {
    return null
  }
  if (field === 'initial_deposit') {
    return formatKyat(Number(value))
  }
  if (field === 'date_of_birth') {
    return formatDate(String(value))
  }
  return String(value)
}

export function confidenceText(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : `${Math.round(value * 100)}%`
}

/** Values read below this confidence are highlighted for human checking (D46). */
export const LOW_CONFIDENCE_THRESHOLD = 0.75

export function isLowConfidence(
  extraction: Extraction | null | undefined,
  field: keyof ExtractedFieldValues,
): boolean {
  if (!extraction) {
    return false
  }
  const value = extraction.confidence[field]
  if (value !== null && value !== undefined && value < LOW_CONFIDENCE_THRESHOLD) {
    return true
  }
  return extraction.validation.issues.some(
    (issue) => issue.field === field && issue.code === 'low_confidence_read',
  )
}

export function confidenceTitle(low: boolean): string {
  return low
    ? 'Low recognition confidence — verify against the scan'
    : 'Recognition confidence'
}

export function ExtractionDraft({ extraction }: { extraction: Extraction }) {
  const errors = extraction.validation.issues.filter((issue) => issue.severity === 'error').length
  const warnings = extraction.validation.issues.length - errors
  const badgeClass = extraction.validation.passed ? 'ok' : errors > 0 ? 'error' : 'pending'
  const badgeLabel = extraction.validation.passed
    ? 'Valid'
    : errors > 0
      ? `${errors} error${errors === 1 ? '' : 's'}`
      : 'Needs human entry'
  const hasNrcDigits =
    extraction.nrc_digits.township !== null || extraction.nrc_digits.serial !== null

  return (
    <>
      <div className="extraction-status">
        <span className={`extraction-badge ${badgeClass}`}>{badgeLabel}</span>
        <span className="extraction-counts">
          {extraction.validation.missing_fields.length} missing · {warnings} warning
          {warnings === 1 ? '' : 's'}
        </span>
      </div>

      <div className="extraction-fields">
        {FIELD_ORDER.map((field) => {
          const text = fieldText(extraction, field)
          const confidence = confidenceText(extraction.confidence[field])
          const low = isLowConfidence(extraction, field)
          const badgeClass = `confidence-badge${low ? ' low' : ''}`
          const nrcDigits =
            field === 'nrc_number' && text === null && hasNrcDigits
              ? `Digits read: ${extraction.nrc_digits.township ?? '—'} / ${extraction.nrc_digits.serial ?? '—'}`
              : null
          return (
            <div
              className={`extraction-field${low ? ' low-confidence' : ''}`}
              key={field}
            >
              <span className="extraction-field-label">{FIELD_LABELS[field]}</span>
              <div className="extraction-field-value">
                {text !== null ? (
                  <strong>{text}</strong>
                ) : (
                  <span className="extraction-missing">{missingHint(field)}</span>
                )}
                {text !== null && confidence && (
                  <span className={badgeClass} title={confidenceTitle(low)}>
                    {confidence}
                  </span>
                )}
                {nrcDigits && <span className="extraction-hint">{nrcDigits}</span>}
                {nrcDigits && confidence && (
                  <span className={badgeClass} title={confidenceTitle(low)}>
                    {confidence}
                  </span>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {extraction.validation.issues.length > 0 && (
        <ul className="extraction-issues">
          {extraction.validation.issues.map((issue, index) => (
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

      <div className="extraction-meta">
        <span>Attempt {extraction.attempt}</span>
        <span>{extraction.template_version}</span>
        <span>{extraction.engine_version}</span>
      </div>
      <p className="extraction-note">
        Draft only — human verification and approval are the next stage.
      </p>
    </>
  )
}
