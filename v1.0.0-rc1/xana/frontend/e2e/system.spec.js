//
// Copyright (c) 2026 IndustryFusion Foundation
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

import { test, expect } from '@playwright/test'
import { E2E_SPEED, presetControls, setControls, signIn } from './helpers'

test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: false, speed: E2E_SPEED })
})

test('a changed service address is used by the next health check, and can be reset', async ({ page }) => {
  await page.goto('/system')
  const health = page.getByRole('region', { name: 'Dependency health' })
  const broker = health.locator('tr[data-check="message-broker"]')
  const pane = (name) => page.getByRole('tab', { name }).click()
  await expect(broker).toContainText('Reached at mqtt://message-broker.example.org:1883')

  await pane('Configuration')
  const settings = page.getByRole('region', { name: 'Service settings' })
  await settings.getByLabel('Message broker', { exact: true }).fill('not an address')
  await settings.getByRole('button', { name: 'Save settings' }).click()
  await expect(settings.getByLabel('Message broker', { exact: true })).toHaveAttribute('aria-invalid', 'true')

  await settings.getByLabel('Message broker', { exact: true }).fill('mqtt://broker.invalid:1883')
  await settings.getByRole('button', { name: 'Save settings' }).click()
  await expect(settings.locator('[data-setting="messageBroker"]').getByText('Changed')).toBeVisible()
  await pane('Health')
  await expect(broker).toContainText('No response from mqtt://broker.invalid:1883.')
  await expect(broker.getByText('Error')).toBeVisible()
  await expect(health.getByText('Overall health: Degraded')).toBeVisible()

  await page.reload()
  await expect(broker).toContainText('mqtt://broker.invalid:1883')
  await pane('Configuration')
  await settings.getByRole('button', { name: 'Reset to deployment value: Message broker' }).click()
  await expect(settings.getByLabel('Message broker', { exact: true })).toHaveValue('mqtt://message-broker.example.org:1883')
  await pane('Health')
  await expect(broker).toContainText('Reached at mqtt://message-broker.example.org:1883')
  await expect(health.getByText('Overall health: OK')).toBeVisible()
})

test('check again updates the time of the check', async ({ page }) => {
  await page.goto('/system')
  const health = page.getByRole('region', { name: 'Dependency health' })
  const time = health.locator('time')
  await expect(time).toHaveAttribute('datetime', /.+/)
  const first = await time.getAttribute('datetime')
  await expect(async () => {
    await health.getByRole('button', { name: 'Check again' }).click()
    expect(await time.getAttribute('datetime')).not.toBe(first)
  }).toPass()
})

test('the documents (RAG) are on the System screen, with their health check', async ({ page }) => {
  await page.goto('/system')
  await expect(page.locator('tr[data-check="manuals"]')).toContainText('Documents (RAG)')
  await page.getByRole('tab', { name: 'Documents (RAG)' }).click()
  await expect(page).toHaveURL(/\/system#documents$/)
  await expect(page.getByRole('region', { name: 'Documents (RAG)' })).toBeVisible()
})

test('an uploaded document is ingested and found by a test query', async ({ page }) => {
  await page.goto('/system#documents')
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await expect(kb.getByRole('table', { name: 'Documents (RAG)' })).toBeVisible()
  await kb.getByLabel('Or choose files').setInputFiles({
    name: 'Back gauge calibration.md',
    mimeType: 'text/markdown',
    buffer: Buffer.from('# Calibration\nMeasure the reference block with the calliper and enter the offset in menu B-12.\n# Lubrication\nGrease the ball screw every 500 hours.'),
  })
  const row = kb.locator('tr[data-document="Back gauge calibration.md"]')
  await expect(row).toBeVisible()
  await expect(row.getByText('Done')).toBeVisible()
  await expect(row.getByRole('cell', { name: '2', exact: true })).toBeVisible()

  await kb.getByLabel('Question').fill('calliper offset reference block')
  await kb.getByRole('button', { name: 'Run test query' }).click()
  const first = kb.getByRole('list', { name: 'Retrieved passages' }).getByRole('listitem').first()
  await expect(first).toContainText('Back gauge calibration.md')
  await expect(first).toContainText('section Calibration')
  await expect(first).toContainText('Score 1.00')
})

test('a corrupt document fails with the reason and is removed', async ({ page }) => {
  await page.goto('/system#documents')
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await kb.getByLabel('Or choose files').setInputFiles({ name: 'corrupt-scan.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') })
  const row = kb.locator('tr[data-document="corrupt-scan.pdf"]')
  await expect(row.getByText('Failed')).toBeVisible()
  await expect(row).toContainText('could not be parsed')
  await row.getByRole('button', { name: 'Delete corrupt-scan.pdf' }).click()
  await page.getByRole('dialog', { name: 'Delete corrupt-scan.pdf?' }).getByRole('button', { name: 'Delete' }).click()
  await expect(row).toHaveCount(0)
})

test('allowed contexts: a signed-in admin adds one; without the role or sign-in the list is read-only', async ({ page }) => {
  const list = page.getByRole('list', { name: 'Allowed contexts' })
  const form = page.getByRole('form', { name: 'Allow a context' })
  const readOnly = page.getByText('Only an operator with Factory-Admin on client scorpio can change this list.')
  // With sign-in off, nobody may change the list.
  await page.goto('/system#configuration')
  await expect(list.getByText('Built in: schema.org')).toBeVisible()
  await expect(readOnly).toBeVisible()
  await expect(form).toHaveCount(0)

  await setControls(page, { authEnabled: true })
  await page.reload()
  await signIn(page)
  await form.getByLabel('Context URL').fill('https://contexts.example.net/e2e.jsonld')
  await form.getByRole('button', { name: 'Allow…' }).click()
  await page.getByRole('dialog', { name: 'Allow this context?' }).getByRole('button', { name: 'Allow' }).click()
  await expect(list.getByText('https://contexts.example.net/e2e.jsonld')).toBeVisible()

  await setControls(page, { contextAdmin: false })
  await page.reload()
  await expect(list.getByText('Built in: schema.org')).toBeVisible()
  await expect(readOnly).toBeVisible()
  await expect(form).toHaveCount(0)
  await expect(list.getByRole('button', { name: /^Remove / })).toHaveCount(0)
})

test('the System panes: each has its address, the keyboard moves between them, and back returns', async ({ page }) => {
  await page.goto('/system#logs')
  await expect(page.getByRole('tab', { name: 'Logs' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('region', { name: 'Bulk deletions' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Dependency health' })).toHaveCount(0)

  await page.getByRole('tab', { name: 'Logs' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page).toHaveURL(/#documents$/)
  await expect(page.getByRole('tab', { name: 'Documents (RAG)' })).toBeFocused()
  await page.keyboard.press('Home')
  await expect(page).toHaveURL(/#health$/)
  await expect(page.getByRole('region', { name: 'Dependency health' })).toBeVisible()

  await page.goBack()
  await expect(page).toHaveURL(/#documents$/)
  await expect(page.getByRole('region', { name: 'Documents (RAG)' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('tab', { name: 'Documents (RAG)' })).toHaveAttribute('aria-selected', 'true')

  await page.goto('/system#access')
  await expect(page.getByRole('region', { name: 'Session' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Your access' })).toBeVisible()
  await page.goto('/system#configuration')
  await expect(page.getByRole('region', { name: 'Service settings' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Allowed contexts' })).toBeVisible()
})


// The document that failed: a German name with a space. The limit is 45 MB (45 MiB), as the screen says.
const CUBE = 'Installationsanleitung CUBE.pdf'
const MIB = 1024 * 1024
const pdfOf = (size) => ({ name: CUBE, mimeType: 'application/pdf', buffer: Buffer.concat([Buffer.from('%PDF-1.4\n'), Buffer.alloc(size - 9, 32)]) })

test('a document just under the limit is uploaded, one just over is refused naming the limit', async ({ page }) => {
  test.setTimeout(120_000)
  await page.goto('/system#documents')
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await expect(kb.getByText('up to 45 MB each')).toBeVisible()

  await kb.getByLabel('Or choose files').setInputFiles(pdfOf(45 * MIB + 1))
  await expect(kb.getByRole('alert')).toHaveText(`${CUBE} was refused: the file is larger than 45 MB.`)
  await expect(kb.locator(`tr[data-document="${CUBE}"]`)).toHaveCount(0)

  await kb.getByLabel('Or choose files').setInputFiles(pdfOf(45 * MIB - 1024))
  const row = kb.locator(`tr[data-document="${CUBE}"]`)
  await expect(row).toBeVisible({ timeout: 60_000 })
  await expect(row.getByText(/Queued|Processing|Done/)).toBeVisible()
  await expect(kb.getByRole('alert')).toHaveCount(0)
})

test('an ingestion shows its steps, how long each runs, and the count while indexing', async ({ page }) => {
  await page.goto('/system#documents')
  await setControls(page, { speed: 0.4 })
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await kb.getByLabel('Or choose files').setInputFiles({ name: 'Wartung Abkantpresse.md', mimeType: 'text/markdown', buffer: Buffer.from('# Hydraulik\nÖl alle 2000 Stunden wechseln.\n# Achsen\nKugelgewinde monatlich schmieren.') })
  const row = kb.locator('tr[data-document="Wartung Abkantpresse.md"]')
  await expect(row).toContainText(/Step 1 of 4: Reading the document: text, tables and figures · for \d+ s/)
  await expect(row.getByRole('progressbar', { name: 'Ingestion of Wartung Abkantpresse.md is going on' })).toBeVisible()
  await expect(row).toContainText('Step 2 of 4: Splitting it into sections')
  await expect(row).toContainText(/Step 3 of 4: Indexing sections and figures · 3 of 6/)
  await expect(row.getByRole('progressbar', { name: 'Ingestion progress of Wartung Abkantpresse.md' })).toHaveAttribute('value', '50')
  await expect(row.getByText('Done')).toBeVisible({ timeout: 20_000 })
  await expect(row.locator('.ingest-progress')).toHaveCount(0)
})

test('the test search shows as many passages as chosen', async ({ page }) => {
  await page.goto('/system#documents')
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await kb.getByLabel('Question').fill('hydraulic pressure oil valve cooler')
  await kb.getByLabel('Passages', { exact: true }).fill('1')
  await kb.getByRole('button', { name: 'Run test query' }).click()
  await expect(kb.getByRole('list', { name: 'Retrieved passages' }).getByRole('listitem')).toHaveCount(1)
  await kb.getByLabel('Passages', { exact: true }).fill('3')
  await kb.getByRole('button', { name: 'Run test query' }).click()
  await expect(kb.getByRole('list', { name: 'Retrieved passages' }).getByRole('listitem')).toHaveCount(3)
})
