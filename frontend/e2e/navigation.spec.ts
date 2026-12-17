import { expect, test } from '@playwright/test'

import { ADMIN, CLERK, installMockApi, seedSession } from './mock-api'

test('administrator navigation reaches every workspace area', async ({ page }) => {
  await installMockApi(page, { user: ADMIN })
  await seedSession(page)
  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
  await expect(page.getByText('Administrator view')).toBeVisible()

  const nav = page.getByRole('navigation', { name: 'Primary navigation' })
  for (const label of [
    'Dashboard',
    'Uploads',
    'Customers',
    'RPA activity',
    'Reports',
    'Accounts',
    'Audit trail',
    'Settings',
    'Sign out',
  ]) {
    await expect(nav.getByRole('button', { name: label, exact: true })).toBeVisible()
  }

  await nav.getByRole('button', { name: 'Reports', exact: true }).click()
  await expect(page).toHaveURL(/#\/reports$/)
  await expect(page.getByRole('heading', { name: 'Reports', exact: true })).toBeVisible()

  await nav.getByRole('button', { name: 'Customers', exact: true }).click()
  await expect(page).toHaveURL(/#\/customers$/)
  await expect(page.getByRole('heading', { name: 'Customers', exact: true })).toBeVisible()

  await page.getByRole('button', { name: /U Admin/ }).click()
  await expect(page.getByRole('menu', { name: 'Account menu' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu', { name: 'Account menu' })).toBeHidden()
})

test('general user navigation hides admin areas and direct access is refused', async ({
  page,
}) => {
  await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/#/reports')

  await expect(
    page.getByRole('heading', { name: 'Administrator permission is required' }),
  ).toBeVisible()

  const nav = page.getByRole('navigation', { name: 'Primary navigation' })
  await expect(nav.getByRole('button', { name: 'Reports', exact: true })).toHaveCount(0)
  await expect(nav.getByRole('button', { name: 'Accounts', exact: true })).toHaveCount(0)
  await expect(nav.getByRole('button', { name: 'Audit trail', exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: 'Back to dashboard' }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
})

test('mobile navigation opens, closes with Escape and reveals the user menu', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await installMockApi(page, { user: CLERK })
  await seedSession(page)
  await page.goto('/')

  const toggle = page.locator('button.mobile-menu')
  await expect(toggle).toHaveAccessibleName('Open navigation')
  await toggle.click()
  await expect(toggle).toHaveAccessibleName('Close navigation')
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')

  await page.keyboard.press('Escape')
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(toggle).toHaveAccessibleName('Open navigation')
})
