/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
import { test, expect } from '@playwright/test'
import { openSignedIn, presetControls } from './helpers'

const NO_READ = "You may not read the factory's data: that needs Factory-Admin or Factory-Reader on client scorpio."
const NO_WRITE = "You may not change the factory's data: that needs Factory-Admin on client scorpio."

test('an operator without a read role finds the Data explorer greyed out, with the reason', async ({ page }) => {
  await presetControls(page, { noReadRole: true })
  await openSignedIn(page, '/')
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav.getByRole('link', { name: 'Data explorer' })).toHaveCount(0)
  const item = nav.getByText('Data explorer')
  await expect(item).toHaveAttribute('aria-disabled', 'true')
  await expect(item).toHaveAttribute('title', NO_READ)
  await page.goto('/explorer')
  await expect(page.getByText(NO_READ)).toBeVisible()
})

test('an operator who reads but may not change the data finds the changes greyed out', async ({ page }) => {
  await presetControls(page, { noWriteRole: true })
  await openSignedIn(page, `/explorer/${encodeURIComponent('urn:ngsi-ld:Machine:press-brake-01')}`)
  const del = page.getByRole('button', { name: 'Delete entity Press brake 01' })
  await expect(del).toHaveAttribute('aria-disabled', 'true')
  await expect(del).toHaveAttribute('title', NO_WRITE)
  await del.click({ force: true })
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Import…' })).toHaveAttribute('title', NO_WRITE)
})

test('without a read role the broker is healthy, access says the role is missing, and nothing is degraded', async ({ page }) => {
  await presetControls(page, { noReadRole: true })
  await openSignedIn(page, '/system')
  const health = page.getByRole('region', { name: 'Dependency health' })
  await expect(health.getByText('Overall health: OK')).toBeVisible()
  await expect(health.locator('tr[data-check="context-broker"]').getByText('OK', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Access' }).click()
  const access = page.getByRole('region', { name: 'Your access' })
  await expect(access.locator('tr[data-access="broker_read"]').getByText('No access (role missing)')).toBeVisible()
  await page.goto('/')
  await expect(page.getByText('No read access (role missing)')).toBeVisible()
  await expect(page.getByText('Overall: ok')).toBeVisible()
})

test('a context broker outage is degraded, with or without a role', async ({ page }) => {
  await presetControls(page, { noReadRole: true, failure: { entities: 'unavailable' } })
  await openSignedIn(page, '/system')
  const health = page.getByRole('region', { name: 'Dependency health' })
  await expect(health.getByText('Overall health: Degraded')).toBeVisible()
  await expect(health.locator('tr[data-check="context-broker"]').getByText('Error')).toBeVisible()
})

test('a dataspace that is not configured is shown as such and leaves the health OK', async ({ page }) => {
  await presetControls(page, { connection: 'not_configured' })
  await openSignedIn(page, '/system')
  const health = page.getByRole('region', { name: 'Dependency health' })
  await expect(health.getByText('Overall health: OK')).toBeVisible()
  await expect(health.locator('tr[data-check="gateway"]').getByText('Not configured', { exact: true })).toBeVisible()
})
