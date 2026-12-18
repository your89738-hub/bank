import {
  FIELD_GROUPS,
  FIELD_LABELS,
  LOW_CONFIDENCE_THRESHOLD,
  displayFieldValue,
  missingHint,
  type FieldKey,
} from '../fields'
import type { Extraction } from '../types'

function fieldText(extraction: Extraction, field: FieldKey): string | null {
  const value = displayFieldValue(field, extraction.fields[field])
  return value === '' ? null : value
}

export function confidenceText(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : `${Math.round(value * 100)}%`
}

/** Values read below this confidence are highlighted for human checking (D46). */
export { LOW_CONFIDENCE_THRESHOLD }

export function isLowConfidence(
  extraction: Extraction | null | undefined,
  field: FieldKey,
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

      {FIELD_GROUPS.map((group) => (
        <section className="extraction-group" key={group.id}>
          <h4 className="extraction-group-title">{group.title}</h4>
          <div className="extraction-fields">
            {group.fields.map((field) => {
              const text = fieldText(extraction, field)
              const confidence = confidenceText(extraction.confidence[field])
              const low = isLowConfidence(extraction, field)
              const badge = `confidence-badge${low ? ' low' : ''}`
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
                      <span className="extraction-missing">
                        {missingHint(field, extraction.template_version)}
                      </span>
                    )}
                    {confidence && (text !== null || nrcDigits) && (
                      <span className={badge} title={confidenceTitle(low)}>
                        {confidence}
                      </span>
                    )}
                    {nrcDigits && <span className="extraction-hint">{nrcDigits}</span>}
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      ))}

      {extraction.validation.issues.length > 0 && (
        <ul className="extraction-issues">
          {extraction.validation.issues.map((issue, index) => (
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
