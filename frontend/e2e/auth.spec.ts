import { expect, test } from '@playwright/test'

import { CLERK, PASSWORD, installMockApi, seedSession } from './mock-api'

test('signs in with the mocked API, keeps the token in sessionStorage, and signs out', async ({
  page,
}) => {
  const api = await installMockApi(page, { user: CLERK })

  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible()

  await page.getByLabel('Email').fill('clerk@example.com')
  await page.getByLabel('Password', { exact: true }).fill('wrong-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('Invalid email or password')

  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()

  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
  await expect(page.getByText('Your records only')).toBeVisible()
  expect(api.loginAttempts).toBe(2)

  const stored = await page.evaluate(() => ({
    session: sessionStorage.getItem('openflow.token'),
    local: localStorage.getItem('openflow.token'),
  }))
  expect(stored.session).toBe('e2e-session-token')
  expect(stored.local).toBeNull()

  await page.getByRole('button', { name: /Daw Hla/ }).click()
  const menu = page.getByRole('menu', { name: 'Account menu' })
  await expect(menu).toBeVisible()
  await expect(menu).toContainText('clerk@example.com')
  await menu.getByRole('menuitem', { name: 'Sign out' }).click()

  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
  expect(await page.evaluate(() => sessionStorage.getItem('openflow.token'))).toBeNull()
})

test('restores a session from sessionStorage on reload', async ({ page }) => {
  const api = await installMockApi(page, { user: CLERK })
  await seedSession(page)

  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /Daw Hla/ })).toBeVisible()
  expect(api.loginAttempts).toBe(0)
})
