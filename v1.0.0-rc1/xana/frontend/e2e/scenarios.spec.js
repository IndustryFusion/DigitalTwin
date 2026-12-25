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
import { escalate, expectStatus, panel, sendAct, setControls, sendEscalation, startScenario, thread } from './helpers'

// One test per mock scenario: the UI drives the run from start to the
// scenario's documented end state at high playback speed.

test('happy path: confirm the resolution and the run completes', async ({ page }) => {
  await startScenario(page, 'happy_path', { machine: 'laser-cutter-02' })
  const confirm = panel(page, /Did this solve the problem/)
  await expect(page.getByRole('region', { name: 'Decision' })).toContainText('Protective window contaminated by spatter')
  await expect(confirm).toContainText('(confidence 86%)')
  await confirm.getByRole('button', { name: 'Yes — issue resolved' }).click()
  await confirm.getByRole('button', { name: 'Confirm & close incident' }).click()
  await expectStatus(page, 'completed')
  await expect(panel(page, 'Completed')).toContainText(/The incident was logged as incident #\d+/)
})

test('low confidence: clarify, then confirm', async ({ page }) => {
  await startScenario(page, 'low_confidence', { machine: 'press-brake-02' })
  const ask = panel(page, /Insufficient confidence/)
  await expect(ask).toContainText('I cannot reach a confident conclusion')
  await expect(page.getByRole('region', { name: 'Decision' })).toHaveCount(0)
  await expectStatus(page, 'awaiting_input')
  await ask.getByLabel('Additional context').fill('Only on parts longer than 2 m.')
  await ask.getByRole('button', { name: 'Provide more info' }).click()
  await expect(page.getByRole('region', { name: 'Agent steps' })).toContainText('Operator clarified: “Only on parts longer than 2 m.”')
  await panel(page, /Did this solve the problem/).getByRole('button', { name: 'Yes — issue resolved' }).click()
  await panel(page, /Did this solve the problem/).getByRole('button', { name: 'Confirm & close incident' }).click()
  await expectStatus(page, 'completed')
})

test('the input panel comes last, below the decision, and the header button scrolls to it', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 })
  await startScenario(page, 'happy_path', { machine: 'laser-cutter-02' })
  const confirm = panel(page, /Did this solve the problem/)
  await expect(confirm).toBeVisible()
  const decision = page.getByRole('region', { name: 'Decision' })
  const [d, c] = await Promise.all([decision.boundingBox(), confirm.boundingBox()])
  expect(c.y).toBeGreaterThan(d.y)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.getByRole('button', { name: /Your input is needed/ }).click()
  await expect(confirm).toBeInViewport()
  await expect(page.locator('#run-input')).toBeFocused()
})

test('rejected resolution: a new round lists the rejected proposal', async ({ page }) => {
  await startScenario(page, 'rejected_resolution', { machine: 'coating-01' })
  const first = panel(page, /Did this solve the problem/)
  await expect(page.getByRole('region', { name: 'Decision' })).toContainText('Worn electrode in the left spray gun')
  await first.getByRole('button', { name: 'No — still not fixed' }).click()
  await first.getByLabel('What is still wrong?').fill('Electrode replaced yesterday.')
  await first.getByRole('button', { name: 'Analyse again' }).click()
  const second = panel(page, /Did this solve the problem/)
  await second.getByText('Previously rejected (1)').click()
  await expect(second.getByRole('list', { name: 'Previously rejected resolutions' })).toContainText('Electrode replaced yesterday.')
  await expect(page.getByRole('region', { name: 'Decision' })).toContainText('Powder hose partly blocked')
  await second.getByRole('button', { name: 'Yes — issue resolved' }).click()
  await second.getByRole('button', { name: 'Confirm & close incident' }).click()
  await expectStatus(page, 'completed')
})

test('escalation within tier: data is shared automatically and the machine builder answers', async ({ page }) => {
  await startScenario(page, 'escalation_within_tier', { machine: 'chiller-01' })
  await escalate(page)
  await expect(page.getByRole('tab', { name: 'Incident Agent' })).toHaveAttribute('aria-selected', 'true')
  const policy = thread(page).locator('li', { hasText: 'Policy check' })
  await expect(policy).toContainText('were sent automatically')
  await expect(policy).toContainText('Coolant temperature and flow, last 24 h')
  await sendAct(page, 'Request', { text: 'Is a spare part needed?' })
  await expect(thread(page)).toContainText('May our technician open a remote session')
  await expect(thread(page).locator('li', { hasText: 'Is a spare part needed?' })).toContainText('Delivered')
  await expectStatus(page, 'awaiting_machine_builder')
})

test('request beyond tier: nothing beyond the tier is sent until the operator approves', async ({ page }) => {
  await startScenario(page, 'request_beyond_tier', { machine: 'laser-cutter-01' })
  await sendEscalation(page) // the run moves on past awaiting_machine_builder quickly
  await expectStatus(page, 'awaiting_operator_approval')
  const approval = panel(page, 'Data request needs your approval')
  await expect(approval.getByRole('region', { name: 'Needs approval' })).toContainText('Laser source service log')
  const firstCheck = thread(page).locator('li', { hasText: 'Policy check' }).first()
  await expect(firstCheck).toContainText('wait for the operator’s approval')
  await expect(firstCheck.locator('dd').first()).not.toContainText('Laser source service log')
  await approval.getByRole('button', { name: 'Approve and send' }).click()
  await expectStatus(page, 'awaiting_machine_builder')
  await expect(thread(page).locator('li', { hasText: 'Approved by the operator and sent.' })).toContainText('Laser source service log')
  await expect(thread(page)).toContainText('It confirms our assessment')
})

test('machine-builder recommendation: answered as resolved', async ({ page }) => {
  await startScenario(page, 'mb_recommendation', { machine: 'deburring-01' })
  await sendEscalation(page) // the run moves on past awaiting_machine_builder quickly
  await expectStatus(page, 'awaiting_recommendation_review')
  const review = panel(page, 'Recommendation from SurfaceTec Finishing')
  await expect(review.getByRole('listitem')).toHaveCount(4)
  await review.getByRole('button', { name: 'Resolved' }).click()
  await expectStatus(page, 'completed')
  await expect(panel(page, 'Completed')).toContainText('SurfaceTec Finishing')
})

test('machine builder closes: seen after a status check', async ({ page }) => {
  await startScenario(page, 'mb_closes', { machine: 'extractor-01' })
  await escalate(page)
  await expect(thread(page)).toContainText('service technician is on site')
  const closed = panel(page, 'Closed by the machine builder')
  await expect(async () => {
    await page.getByRole('button', { name: 'Check status' }).click()
    await expect(closed).toBeVisible({ timeout: 1000 })
  }).toPass()
  await expectStatus(page, 'mb_closed')
  await expect(closed).toContainText('Our technician replaced the worn part on site')
  await expect(closed.getByRole('button', { name: 'Reopen…' })).toBeVisible()
})

test('stop and reopen: the conversation continues', async ({ page }) => {
  await startScenario(page, 'stop_and_reopen', { machine: 'press-brake-01' })
  await escalate(page)
  await page.getByRole('button', { name: 'Stop run…' }).click()
  await page.getByRole('dialog', { name: 'Stop this run?' }).getByRole('button', { name: 'Stop run' }).click()
  await expectStatus(page, 'stopped')
  await panel(page, 'Stopped').getByRole('button', { name: 'Reopen…' }).click()
  await page.getByRole('dialog', { name: 'Reopen this run?' }).getByRole('button', { name: 'Reopen' }).click()
  await expectStatus(page, 'awaiting_machine_builder')
  await expect(thread(page)).toContainText('Conversation reopened by the operator.')
  await expect(thread(page)).toContainText('What has changed since?')
})

test('direct contact: close as escalated, not reopenable', async ({ page }) => {
  await startScenario(page, 'direct_contact', { machine: 'laser-cutter-01' })
  await escalate(page)
  await sendAct(page, 'Request direct contact')
  await expect(page.getByText('Direct contact requested by you')).toBeVisible()
  await sendAct(page, 'Close with outcome', { outcome: 'Escalated: continued elsewhere' })
  await expectStatus(page, 'stopped')
  const stopped = panel(page, 'Stopped')
  await expect(stopped).toContainText('This run cannot be reopened.')
  await expect(stopped.getByRole('button', { name: 'Reopen…' })).toHaveCount(0)
})

test('failure: the run ends as failed with the error', async ({ page }) => {
  await startScenario(page, 'failure', { machine: 'coating-01' })
  await expectStatus(page, 'failed')
  const failed = panel(page, 'The run failed')
  await expect(failed).toContainText('The language model did not respond')
  await expect(failed.getByRole('button', { name: 'Archive…' })).toBeVisible()
  await expect(failed.getByRole('button', { name: 'Reopen…' })).toHaveCount(0)
})

test('degraded data: observe names the unavailable source and the run continues', async ({ page }) => {
  await startScenario(page, 'degraded_data', { machine: 'chiller-01' })
  const feed = page.getByRole('region', { name: 'Agent steps' })
  await expect(feed).toContainText('continuing with partial data')
  await feed.getByRole('button', { name: 'Show details of Observe step' }).click()
  const details = feed.getByRole('region', { name: 'Output of Observe step' })
  await expect(details.locator('li', { hasText: 'Time-series database' })).toContainText('unavailable')
  await panel(page, /Did this solve the problem/).getByRole('button', { name: 'Yes — issue resolved' }).click()
  await panel(page, /Did this solve the problem/).getByRole('button', { name: 'Confirm & close incident' }).click()
  await expectStatus(page, 'completed')
})

test('when a proposed resolution did not help, the machine builder can be contacted', async ({ page }) => {
  await startScenario(page, 'happy_path')
  await expectStatus(page, 'awaiting_confirmation')
  await expect(panel(page, /Did this solve the problem/).getByRole('button', { name: 'No — still not fixed' })).toBeVisible()
  await escalate(page)
  await expect(page.getByText(/^Support request ESC-/)).toBeVisible()
})

test('support request, then a request of the operator withdrawn: the protocol\'s cancel, the conversation goes on', async ({ page }) => {
  await startScenario(page, 'direct_contact', { machine: 'laser-cutter-01' })
  await escalate(page)
  await expect(page.getByText(/^Support request ESC-/)).toBeVisible()
  const form = page.getByRole('form', { name: 'Send to the machine builder' })
  await expect(form.getByLabel('Act').locator('option', { hasText: 'Request direct contact' })).toHaveCount(1)
  await expect(thread(page)).toContainText('are reviewing the shared data')
  // The demo's machine builder answers a request by asking for direct contact; it must not do so before the withdrawal.
  await setControls(page, { speed: 0.1 })
  await sendAct(page, 'Request', { text: 'Please send the service manual of the cutting head.' })
  await expect(thread(page)).toContainText('Please send the service manual of the cutting head.')
  await form.getByLabel('Act').selectOption({ label: 'Withdraw a request' })
  await expect(form.getByLabel('Request to withdraw')).toContainText('Please send the service manual')
  await form.getByLabel('Request to withdraw').selectOption({ label: 'Please send the service manual of the cutting head.' })
  await form.getByRole('button', { name: 'Send' }).click()
  await expect(thread(page)).toContainText('We withdraw this request.')
  await expectStatus(page, 'awaiting_machine_builder')
  await expect(form.getByLabel('Act').locator('option', { hasText: 'Inform' })).toHaveCount(1)
  await expect(form.getByLabel('Act').locator('option', { hasText: 'Withdraw a request' })).toHaveCount(0)
})

test('the messages with the machine builder open from every tab and fit a narrow window', async ({ page }) => {
  await startScenario(page, 'escalation_within_tier', { machine: 'chiller-01' })
  await escalate(page)
  await page.getByRole('tab', { name: 'AI Diagnostics' }).click()
  // the tab's content keeps the card's padding
  const [card, feed] = await Promise.all([page.locator('.run-view').boundingBox(), page.getByRole('region', { name: 'Agent steps' }).boundingBox()])
  expect(feed.x - card.x).toBeGreaterThan(8)
  const bar = page.getByRole('group', { name: /^Messages with/ })
  await bar.getByRole('button', { name: /^Outbox/ }).click()
  await expect(page.getByRole('dialog').getByRole('region', { name: 'Sent messages' })).toContainText('Support request')
  expect((await page.getByRole('dialog').boundingBox()).width).toBeGreaterThan(700)
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 480, height: 800 })
  await bar.getByRole('button', { name: 'History' }).click()
  const box = await page.getByRole('dialog').boundingBox()
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(480)
})
