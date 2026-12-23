import { Buffer } from 'node:buffer'

import { expect, test } from '@playwright/test'

import { CLERK, CUSTOMER_ID, FORM_ID, installMockApi, seedSession } from './mock-api'

const SCAN = 'e2e/fixtures/scan.png'

test('uploads a scan, extracts a draft, and approves it into a customer', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')

  await expect(page.getByRole('heading', { name: 'Uploads', exact: true })).toBeVisible()
  await expect(page.getByText('No forms uploaded yet')).toBeVisible()

  await page.locator('input[type="file"]').setInputFiles(SCAN)

  await expect(page.getByText(`uploaded with 1 page(s) and extracted (attempt 1)`)).toBeVisible()
  const preview = page.getByRole('button', { name: `Preview ${FORM_ID}` })
  await expect(preview).toBeVisible()

  await preview.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('scan.png')
  await expect(dialog.getByRole('img', { name: 'Scanned form scan.png' })).toBeVisible()
  await expect(dialog.getByText('Verify the 45 fields')).toBeVisible()

  await expect(dialog.getByLabel('Full name', { exact: true })).toHaveValue('Aung Aung')
  await expect(dialog.getByLabel('NRC number', { exact: true })).toHaveValue('12/ABC(N)123456')
  await expect(dialog.getByLabel('Date of birth', { exact: true })).toHaveValue('1990-05-04')
  await expect(dialog.getByLabel('Phone number', { exact: true })).toHaveValue('09771234567')
  await expect(dialog.getByLabel('Address', { exact: true })).toHaveValue('No. 12, Meiktila')
  await expect(dialog.getByLabel('Branch', { exact: true })).toHaveValue('Meiktila')
  await expect(dialog.getByLabel('Account type', { exact: true })).toHaveValue('Savings')
  await expect(
    dialog.getByLabel('Account type', { exact: true }).locator('option'),
  ).toHaveText(['Select account type', 'Savings', 'Current', 'Call'])
  await expect(dialog.getByLabel('Initial deposit', { exact: true })).toHaveValue('50000')
  await expect(dialog.getByLabel('Form date', { exact: true })).toHaveValue('2026-12-17')
  await expect(dialog.getByLabel('Currency', { exact: true })).toHaveValue('MMK')
  await expect(dialog.getByLabel("Father's name", { exact: true })).toHaveValue('U Ba')
  await expect(dialog.getByLabel('Occupation', { exact: true })).toHaveValue('Employed')
  await expect(dialog.getByLabel('Estimated annual income', { exact: true })).toHaveValue(
    '1-5 Mil',
  )
  await expect(dialog.getByLabel('Nominee name', { exact: true })).toHaveValue('Daw Mya')

  await dialog.getByLabel('Initial deposit', { exact: true }).fill('')
  await dialog.getByLabel('Note', { exact: false }).fill('Checked against the scan')
  await dialog.getByRole('button', { name: 'Approve and save' }).click()

  await expect(dialog).toBeHidden()
  await expect(page.getByText(`approved and saved as ${CUSTOMER_ID}`)).toBeVisible()
  await expect(page.locator('tbody tr', { hasText: FORM_ID }).getByText('Approved')).toBeVisible()

  expect(api.verificationBodies).toHaveLength(1)
  expect(api.verificationBodies[0]).toMatchObject({
    decision: 'approve',
    note: 'Checked against the scan',
    fields: {
      full_name: 'Aung Aung',
      nrc_number: '12/ABC(N)123456',
      date_of_birth: '1990-05-04',
      phone_number: '09771234567',
      address: 'No. 12, Meiktila',
      branch: 'Meiktila',
      account_type: 'Savings',
      initial_deposit: null,
      form_date: '2026-12-17',
      currency: 'MMK',
      account_type_2: null,
      occupation: 'Employed',
      estimated_annual_income: '1-5 Mil',
      nominee_name: 'Daw Mya',
    },
  })
  expect(api.customers).toHaveLength(1)
  expect(api.customers[0]?.customer_id).toBe(CUSTOMER_ID)
  expect(api.customers[0]?.initial_deposit).toBeNull()
  expect(api.forms[0]?.training_consent).toBe(false)
})

test('opts an upload into the local training pool only when the checkbox is checked', async ({
  page,
}) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')

  const consent = page.getByLabel('Allow this scan in the local training pool (optional)')
  await expect(consent).not.toBeChecked()
  await consent.check()
  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded with 1 page(s) and extracted (attempt 1)')).toBeVisible()

  expect(api.forms[0]?.training_consent).toBe(true)
  await expect(consent).not.toBeChecked()
  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()
  await expect(page.getByRole('dialog')).toContainText('Consent given')
})

test('uploads two scans as one form with two pages', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')
  const firstPage = { name: 'scan.png', mimeType: 'image/png', buffer: Buffer.from('page-01') }
  const secondPage = {
    name: 'page-04.png',
    mimeType: 'image/png',
    buffer: Buffer.concat([Buffer.from('page-04'), Buffer.from([0, 1, 2])]),
  }

  await page.locator('input[type="file"]').setInputFiles([firstPage, secondPage])

  await expect(page.getByText('uploaded with 2 page(s) and extracted')).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  expect(api.forms).toHaveLength(1)
  expect(api.forms[0]?.page_count).toBe(2)

  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('tab', { name: 'Page 1' })).toBeVisible()
  await expect(dialog.getByRole('tab', { name: 'Page 2' })).toBeVisible()
  await dialog.getByRole('tab', { name: 'Page 2' }).click()
  await expect(
    dialog.getByRole('img', { name: 'Scanned form page-04.png' }),
  ).toBeVisible()
  expect(api.pageRequests).toContain(`/api/forms/${FORM_ID}/pages/1/file`)
})

test('adds another page from the form preview', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')
  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded with 1 page(s) and extracted')).toBeVisible()
  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('tab', { name: 'Page 1' })).toBeVisible()

  await dialog.locator('input[type="file"]').setInputFiles({
    name: 'page-04.png',
    mimeType: 'image/png',
    buffer: Buffer.from('page-04-bytes'),
  })

  await expect(dialog.getByRole('tab', { name: 'Page 2' })).toBeVisible()
  await expect(
    dialog.getByRole('img', { name: 'Scanned form page-04.png' }),
  ).toBeVisible()
  expect(api.forms[0]?.page_count).toBe(2)
})

test('rejects an upload after confirmation and creates no customer', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')

  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded with 1 page(s) and extracted (attempt 1)')).toBeVisible()

  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Verify the 45 fields')).toBeVisible()

  await dialog.getByLabel(/^Note/).fill('Scan is unreadable')
  await dialog.getByRole('button', { name: 'Reject form' }).click()
  await expect(dialog.getByRole('alert')).toContainText('Reject this form?')
  await dialog.getByRole('button', { name: 'Confirm reject' }).click()

  await expect(dialog).toBeHidden()
  await expect(page.getByText('rejected. No customer record was created.')).toBeVisible()
  await expect(page.locator('tbody tr', { hasText: FORM_ID }).getByText('Rejected')).toBeVisible()

  expect(api.verificationBodies).toEqual([
    { decision: 'reject', note: 'Scan is unreadable' },
  ])
  expect(api.customers).toEqual([])
})

test('highlights low-confidence reads in the verification form', async ({ page }) => {
  const lowIssue = {
    code: 'low_confidence_read',
    message: 'One or more digits were read with low confidence; verify against the scan.',
    severity: 'warning' as const,
  }
  await installMockApi(page, {
    user: CLERK,
    extraction: {
      confidence: { date_of_birth: 0.58, estimated_annual_income: 0.6 },
      warnings: [
        'digit_low_confidence:date_of_birth',
        'checkbox_low_confidence:estimated_annual_income',
      ],
      validation: {
        passed: true,
        missing_fields: [],
        issues: [
          { field: 'date_of_birth', ...lowIssue },
          { field: 'estimated_annual_income', ...lowIssue },
        ],
      },
    },
  })
  await seedSession(page)
  await page.goto('/#/forms')

  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded with 1 page(s) and extracted (attempt 1)')).toBeVisible()
  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()

  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Verify the 45 fields')).toBeVisible()
  await expect(dialog.locator('.verify-field.low-confidence')).toHaveCount(2)

  const birthField = dialog.locator(`#verify-${FORM_ID}-date_of_birth`).locator('..')
  await expect(birthField).toHaveClass(/low-confidence/)
  const birthBadge = birthField.locator('.confidence-badge.low')
  await expect(birthBadge).toHaveText('58%')
  await expect(birthBadge).toHaveAttribute('title', /Low recognition confidence/)

  const incomeField = dialog
    .locator(`#verify-${FORM_ID}-estimated_annual_income`)
    .locator('..')
  await expect(incomeField).toHaveClass(/low-confidence/)
  await expect(incomeField.locator('.confidence-badge.low')).toHaveText('60%')
  await expect(dialog.locator('.extraction-issues')).toContainText('low confidence')
})

test('rejects a non-image file before calling the API', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')
  await expect(page.getByText('No forms uploaded yet')).toBeVisible()

  await page.locator('input[type="file"]').setInputFiles({
    name: 'notes.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('not an image'),
  })

  await expect(page.getByRole('alert')).toContainText(
    'Choose PNG, JPEG, TIFF or WebP images of the scanned form pages.',
  )
  expect(api.forms).toEqual([])
})
