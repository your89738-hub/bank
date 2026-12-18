import { describe, expect, it } from 'vitest'

import {
  DATE_FIELDS,
  ENUM_OPTIONS,
  FIELD_GROUPS,
  FIELD_LABELS,
  FIELD_MAX_LENGTHS,
  FIELD_ORDER,
  MACHINE_FIELDS,
  REQUIRED_FIELDS,
  displayFieldValue,
  isMachineCapable,
  missingHint,
  type FieldKey,
} from './fields'

describe('M CB field metadata', () => {
  it('defines all 45 fields without duplicates', () => {
    expect(FIELD_ORDER).toHaveLength(45)
    expect(new Set(FIELD_ORDER).size).toBe(45)
    for (const field of FIELD_ORDER) {
      expect(FIELD_LABELS[field]).toBeTruthy()
    }
  })

  it('groups every field exactly once', () => {
    const grouped = FIELD_GROUPS.flatMap((group) => group.fields)
    expect(grouped).toHaveLength(45)
    expect(new Set(grouped).size).toBe(45)
    expect(new Set(grouped)).toEqual(new Set(FIELD_ORDER))
  })

  it('keeps every enum option inside the backend vocabulary metadata', () => {
    for (const field of Object.keys(ENUM_OPTIONS) as FieldKey[]) {
      const options = ENUM_OPTIONS[field] ?? []
      expect(options.length).toBeGreaterThan(0)
      expect(options.every((option) => option.trim() !== '')).toBe(true)
    }
    expect(ENUM_OPTIONS.account_type).toEqual(['Savings', 'Current', 'Call'])
    expect(ENUM_OPTIONS.currency).toEqual(['MMK', 'FCY'])
    expect(ENUM_OPTIONS.estimated_annual_income).toEqual([
      '<1 Mil',
      '1-5 Mil',
      '5-10 Mil',
      '10-25 Mil',
      '> 25 Mil',
    ])
  })

  it('limits lengths on the text fields and marks the required subset', () => {
    expect(FIELD_MAX_LENGTHS.full_name).toBe(120)
    expect(FIELD_MAX_LENGTHS.address).toBe(250)
    expect(FIELD_MAX_LENGTHS.email).toBe(254)
    expect(REQUIRED_FIELDS).toEqual([
      'full_name',
      'nrc_number',
      'date_of_birth',
      'phone_number',
      'address',
      'account_type',
    ])
    expect(DATE_FIELDS).toEqual(['date_of_birth', 'form_date', 'minor_date_of_birth'])
  })

  it('distinguishes real-template machine fields from manual fields', () => {
    expect(MACHINE_FIELDS).toHaveLength(14)
    expect(isMachineCapable('account_type', 'v2-mcb-2026')).toBe(true)
    expect(isMachineCapable('phone_number', 'v2-mcb-2026')).toBe(false)
    expect(isMachineCapable('phone_number', 'v1-provisional')).toBe(true)
    expect(isMachineCapable('initial_deposit', 'v1-provisional')).toBe(true)
    expect(missingHint('nrc_number', 'v2-mcb-2026')).toContain('Letters')
    expect(missingHint('phone_number', 'v2-mcb-2026')).toBe('Entered at verification')
    expect(missingHint('initial_deposit', 'v2-mcb-2026')).toContain('Optional')
    expect(missingHint('account_type', 'v2-mcb-2026')).toBe('Not recognised')
    expect(missingHint('branch', 'v2-mcb-2026')).toBe('Fixed from uploader')
  })

  it('formats dates and deposits while preserving masked non-ISO dates', () => {
    expect(displayFieldValue('initial_deposit', 50_000)).toBe('50,000 Ks')
    expect(displayFieldValue('date_of_birth', '1990-05-04')).toContain('1990')
    expect(displayFieldValue('form_date', '20**-****')).toBe('20**-****')
    expect(displayFieldValue('address', '')).toBe('')
    expect(displayFieldValue('currency', 'MMK')).toBe('MMK')
  })
})
