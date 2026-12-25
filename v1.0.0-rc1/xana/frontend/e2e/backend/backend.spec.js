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

// The UI on the backend data source against a running backend with the scripted
// language model and the sample data (see playwright.config.js, `backend` project).
// Scripted runs ask one question first and propose a diagnosis after a clarification.
import { test, expect } from '@playwright/test'
import { expectStatus, presetControls } from '../helpers'

const MACHINE = 'laser-cutter-01'

test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: false })
})

const steps = (page) => page.getByRole('region', { name: 'Agent steps' })
const stepNodes = (scope) => scope.locator('[data-node]').evaluateAll((items) => items.map((i) => i.dataset.node))

/** Starts an incident from the new-incident form and waits for its run view. */
async function startIncident(page, issue) {
  await page.goto('/incidents?new=1')
  await page.getByLabel('Machine ID').fill(MACHINE)
  await page.getByLabel('Issue').fill(issue)
  await page.getByRole('button', { name: 'Start analysis' }).click()
  await expect(page).toHaveURL(/\/incidents\/[0-9a-f-]{36}$/)
  return new URL(page.url()).pathname.split('/').pop()
}

async function clarify(page, text) {
  await expectStatus(page, 'awaiting_input')
  const ask = page.getByRole('region', { name: /Insufficient confidence/ })
  await ask.getByLabel('Additional context').fill(text)
  await ask.getByRole('button', { name: 'Provide more info' }).click()
  await expectStatus(page, 'awaiting_confirmation')
}

/** The decision section of the run view, with its root cause. */
const decision = (page) => page.getByRole('region', { name: 'Decision' })

const unique = (text) => `${text} (${Date.now().toString(36)})`

test('start → steps → clarify → confirm → archive → history with the full trace', async ({ page }) => {
  const issue = unique('Cut edges show burrs')
  await startIncident(page, issue)

  await expectStatus(page, 'awaiting_input')
  await expect.poll(() => stepNodes(steps(page))).toEqual(['observe', 'hypothesize', 'validate', 'decide'])
  await expect(steps(page).locator('[data-node="observe"]')).toContainText(/Found \d+ entities/)
  await expect(page.getByRole('region', { name: /Insufficient confidence/ })).toBeVisible()
  await expect(decision(page)).toHaveCount(0) // below the threshold the run asks, without a decision card

  await clarify(page, 'The nozzle was changed this morning.')
  await expect(steps(page)).toContainText('Operator clarified: “The nozzle was changed this morning.”')
  await expect(decision(page)).toContainText('Wear of a moving component')

  await page.getByRole('region', { name: /Did this solve the problem/ }).getByRole('button', { name: 'Yes — issue resolved' }).click()

  await page.getByRole('button', { name: 'Confirm & close incident' }).click()
  await expectStatus(page, 'completed')
  await expect(steps(page).locator('[data-node="act"]')).toContainText('Incident logged with the confirmed resolution')

  await page.getByRole('button', { name: 'Archive…' }).click()
  await page.getByRole('dialog', { name: 'Archive this run?' }).getByRole('button', { name: 'Archive' }).click()
  await expect(page).toHaveURL(/\/incidents$/)
  await expect(page.getByRole('region', { name: 'Open runs' })).not.toContainText(issue)

  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Incident history' }).click()
  await page.getByRole('region', { name: 'Past incidents' }).getByRole('link', { name: issue }).click()
  const trace = page.getByRole('region', { name: 'Agent trace' })
  await expect.poll(() => stepNodes(trace)).toEqual([
    'observe', 'hypothesize', 'validate', 'decide', 'clarification',
    'observe', 'hypothesize', 'validate', 'decide', 'resolution', 'act',
  ])
  await expect(page.getByRole('region', { name: 'Summary' })).toContainText('Wear of a moving component')
})

test('a rejected resolution is not proposed again and is listed with its reason', async ({ page }) => {
  await startIncident(page, unique('Cut quality dropped'))
  await clarify(page, 'Only on stainless steel.')
  await expect(decision(page)).toContainText('Wear of a moving component')

  const proposal = page.getByRole('region', { name: /Did this solve the problem/ })
  await proposal.getByRole('button', { name: 'No — still not fixed' }).click()
  await proposal.getByLabel('What is still wrong?').fill('The axis bearings were replaced last week.')
  await proposal.getByRole('button', { name: 'Analyse again' }).click()

  await expect(steps(page)).toContainText('Operator rejected “Wear of a moving component”: The axis bearings were replaced last week.')
  await expect.poll(() => stepNodes(steps(page)).then((nodes) => nodes.filter((n) => n === 'decide').length)).toBe(3)
  await expectStatus(page, 'awaiting_confirmation')
  await expect(decision(page)).toContainText('Cooling or supply problem')
  await proposal.getByText(/Previously rejected/).click()
  const rejected = proposal.getByRole('list', { name: 'Previously rejected resolutions' })
  await expect(rejected).toContainText('Wear of a moving component')
  await expect(rejected).toContainText('The axis bearings were replaced last week.')
})

test('a support request is not offered without a dataspace: the dialog gives the backend reason', async ({ page }) => {
  test.skip(!!process.env.XANA_E2E_DATASPACE_URL, 'this backend has a dataspace')
  await startIncident(page, unique('Gas pressure warning'))
  await expectStatus(page, 'awaiting_input')
  await page.getByRole('region', { name: /Insufficient confidence/ }).getByRole('button', { name: 'Contact machine builder' }).click()
  const dialog = page.getByRole('dialog', { name: 'Send a support request to the machine builder' })
  await expect(dialog).toContainText('A support request is not possible.')
  await expect(dialog).toContainText('No dataspace is configured for this installation.')
  await expect(dialog.getByRole('button', { name: 'Send request', exact: true })).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expectStatus(page, 'awaiting_input')
})

test('a run archived elsewhere shows that it is no longer active', async ({ page }) => {
  const runId = await startIncident(page, unique('Fan noise'))
  await expectStatus(page, 'awaiting_input')
  expect((await page.request.post(`/api/agent/stop/${runId}`, { data: {} })).status()).toBe(200)
  await expectStatus(page, 'stopped')
  expect((await page.request.post(`/api/agent/archive/${runId}`)).status()).toBe(204)
  await expect(page.getByRole('heading', { name: 'This run is not active' })).toBeVisible()
})

test('a stopped backend affects only its areas: active incidents, the explorer, alerts and the dataspace show errors', async ({ page }) => {
  await page.route('**/api/**', (route) => route.abort('connectionrefused'))
  await page.goto('/incidents')
  const error = page.getByRole('alert').filter({ hasText: 'Could not load open runs' })
  await expect(error).toContainText('The backend cannot be reached.')
  await expect(error.getByRole('button', { name: 'Retry' })).toBeVisible()

  await page.goto('/explorer')
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load entity types' })).toContainText('The backend cannot be reached.')

  await page.goto('/alerts')
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load alerts' })).toContainText('The backend cannot be reached.')

  await page.goto('/dataspace')
  await expect(page.getByRole('heading', { name: 'Dataspace', exact: true })).toBeVisible()
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load the dataspace connection' })).toContainText('The backend cannot be reached.')

  await page.unroute('**/api/**')
  await page.goto('/incidents')
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load open runs' })).toHaveCount(0)
})

test('system health shows the backend checks', async ({ page }) => {
  await page.goto('/system')
  const health = page.getByRole('table', { name: 'Dependencies and their health' })
  for (const check of ['Memory database', 'Time-series store', 'Context broker', 'Language model', 'Dataspace gateway', 'Dataspace connector']) await expect(health).toContainText(check)
  await expect(health).toContainText('Scripted answers, no model')
})
