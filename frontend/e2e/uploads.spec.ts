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

  await expect(page.getByText(`uploaded and extracted (attempt 1)`)).toBeVisible()
  const preview = page.getByRole('button', { name: `Preview ${FORM_ID}` })
  await expect(preview).toBeVisible()

  await preview.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('scan.png')
  await expect(dialog.getByRole('img', { name: 'Scanned form scan.png' })).toBeVisible()
  await expect(dialog.getByText('Verify the eight fields')).toBeVisible()

  await expect(dialog.getByLabel(/^Full name/)).toHaveValue('Aung Aung')
  await expect(dialog.getByLabel(/^NRC number/)).toHaveValue('12/ABC(N)123456')
  await expect(dialog.getByLabel(/^Date of birth/)).toHaveValue('1990-05-04')
  await expect(dialog.getByLabel(/^Phone number/)).toHaveValue('09771234567')
  await expect(dialog.getByLabel(/^Address/)).toHaveValue('No. 12, Meiktila')
  await expect(dialog.getByLabel(/^Branch/)).toHaveValue('Meiktila')
  await expect(dialog.getByLabel(/^Account type/)).toHaveValue('Savings')
  await expect(dialog.getByLabel(/^Initial deposit/)).toHaveValue('50000')

  await dialog.getByLabel(/^Note/).fill('Checked against the scan')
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
      initial_deposit: 50_000,
    },
  })
  expect(api.customers).toHaveLength(1)
  expect(api.customers[0]?.customer_id).toBe(CUSTOMER_ID)
})

test('rejects an upload after confirmation and creates no customer', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/forms')

  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded and extracted (attempt 1)')).toBeVisible()

  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Verify the eight fields')).toBeVisible()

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
      confidence: { phone_number: 0.58, initial_deposit: 0.6 },
      warnings: ['digit_low_confidence:phone_number', 'digit_low_confidence:initial_deposit'],
      validation: {
        passed: true,
        missing_fields: [],
        issues: [
          { field: 'phone_number', ...lowIssue },
          { field: 'initial_deposit', ...lowIssue },
        ],
      },
    },
  })
  await seedSession(page)
  await page.goto('/#/forms')

  await page.locator('input[type="file"]').setInputFiles(SCAN)
  await expect(page.getByText('uploaded and extracted (attempt 1)')).toBeVisible()
  await page.getByRole('button', { name: `Preview ${FORM_ID}` }).click()

  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Verify the eight fields')).toBeVisible()
  await expect(dialog.locator('.verify-field.low-confidence')).toHaveCount(2)

  const phoneField = dialog.locator('.verify-field.low-confidence', { hasText: 'Phone number' })
  const phoneBadge = phoneField.locator('.confidence-badge.low')
  await expect(phoneBadge).toHaveText('58%')
  await expect(phoneBadge).toHaveAttribute('title', /Low recognition confidence/)
  const depositField = dialog.locator('.verify-field.low-confidence', {
    hasText: 'Initial deposit',
  })
  await expect(depositField.locator('.confidence-badge.low')).toHaveText('60%')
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
    'Choose a PNG, JPEG, TIFF or WebP image of a scanned form.',
  )
  expect(api.forms).toEqual([])
})
