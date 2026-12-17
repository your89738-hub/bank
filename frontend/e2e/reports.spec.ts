import { expect, test } from '@playwright/test'

import { ADMIN, installMockApi, seedSession } from './mock-api'

test('switches report tabs and applies period parameters and validation', async ({ page }) => {
  const api = await installMockApi(page, { user: ADMIN })
  await seedSession(page)
  await page.goto('/#/reports')

  await expect(page.getByRole('heading', { name: 'Reports', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Daily Processing Report', exact: true })).toBeVisible()
  await expect(page.getByText('Forms uploaded')).toBeVisible()

  // React StrictMode mounts effects twice in development, so the initial fetch may repeat.
  expect(api.reportQueries.length).toBeGreaterThanOrEqual(1)
  expect(api.reportQueries.every((query) => query.kind === 'daily_processing')).toBe(true)
  expect(api.reportQueries.at(-1)?.params.date).toMatch(/^\d{4}-\d{2}-\d{2}$/)

  await page.getByRole('button', { name: 'Monthly Processing', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Monthly Processing Report', exact: true })).toBeVisible()
  const monthly = api.reportQueries.at(-1)
  expect(monthly?.kind).toBe('monthly_processing')
  expect(monthly?.params.month).toMatch(/^\d{4}-\d{2}$/)

  await page.getByRole('button', { name: 'User Activity', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'User Activity Report', exact: true })).toBeVisible()
  const activity = api.reportQueries.at(-1)
  expect(activity?.kind).toBe('user_activity')
  expect(activity?.params.start_date).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  expect(activity?.params.end_date).toMatch(/^\d{4}-\d{2}-\d{2}$/)

  const requestsBeforeInvalid = api.reportQueries.length
  await page.getByLabel('Start date').fill('2026-12-31')
  await page.getByLabel('End date').fill('2026-12-01')
  await expect(page.getByRole('alert')).toContainText(
    'The start date must be on or before the end date.',
  )
  await page.getByRole('button', { name: 'Refresh' }).click()
  expect(api.reportQueries).toHaveLength(requestsBeforeInvalid)

  await page.getByLabel('Start date').fill('2026-12-01')
  await page.getByLabel('End date').fill('2026-12-31')
  await expect(page.getByRole('heading', { name: 'User Activity Report', exact: true })).toBeVisible()
  await expect
    .poll(() => api.reportQueries.at(-1)?.params)
    .toMatchObject({ start_date: '2026-12-01', end_date: '2026-12-31' })
})

test('exports the selected report as Excel and PDF with an audit notice', async ({ page }) => {
  const api = await installMockApi(page, { user: ADMIN })
  await seedSession(page)
  await page.goto('/#/reports')

  await expect(page.getByRole('heading', { name: 'Daily Processing Report', exact: true })).toBeVisible()

  const excelDownload = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export Excel' }).click()
  const xlsx = await excelDownload
  expect(xlsx.suggestedFilename()).toMatch(
    /^openflow-daily_processing-\d{4}-\d{2}-\d{2}-\d{4}-\d{2}-\d{2}\.xlsx$/,
  )
  await expect(
    page.getByText('Exported Excel workbook for this report.'),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: 'Export Excel' })).toBeEnabled()

  const pdfDownload = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export PDF' }).click()
  const pdf = await pdfDownload
  expect(pdf.suggestedFilename()).toMatch(
    /^openflow-daily_processing-\d{4}-\d{2}-\d{2}-\d{4}-\d{2}-\d{2}\.pdf$/,
  )
  await expect(page.getByText('Exported PDF for this report.')).toBeVisible()

  expect(api.exports).toEqual(['daily_processing:xlsx', 'daily_processing:pdf'])
})
