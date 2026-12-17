import { describe, expect, it } from 'vitest'
import {
  formatBytes,
  formatDate,
  formatDateTime,
  formatDateTimeShort,
  formatKyat,
  initials,
  titleCase,
} from './format'

describe('format helpers', () => {
  it('renders an em dash for invalid or missing dates', () => {
    expect(formatDate('not-a-date')).toBe('—')
    expect(formatDateTime('not-a-date')).toBe('—')
    expect(formatDateTimeShort('not-a-date')).toBe('—')
  })

  it('formats valid dates without throwing', () => {
    const iso = '2026-12-17T12:00:00Z'
    expect(formatDate(iso)).toContain('2026')
    expect(formatDateTime(iso)).toContain('2026')
    expect(formatDateTimeShort(iso)).toContain(',')
  })

  it('formats kyat amounts with thousands separators', () => {
    expect(formatKyat(0)).toBe('0 Ks')
    expect(formatKyat(50000)).toBe('50,000 Ks')
  })

  it('formats byte sizes across unit boundaries', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(1023)).toBe('1023 B')
    expect(formatBytes(1024)).toBe('1.0 KB')
    expect(formatBytes(1536)).toBe('1.5 KB')
    expect(formatBytes(10 * 1024 * 1024)).toBe('10 MB')
    expect(formatBytes(3 * 1024 * 1024 * 1024)).toBe('3.0 GB')
  })

  it('derives initials and title-cased labels', () => {
    expect(initials('Aung Aung')).toBe('AA')
    expect(initials('  Daw Hla  ')).toBe('DH')
    expect(initials('')).toBe('?')
    expect(titleCase('daily_processing')).toBe('Daily Processing')
  })
})
