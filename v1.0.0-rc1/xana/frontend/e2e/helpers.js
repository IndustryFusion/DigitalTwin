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

import { expect } from '@playwright/test'

export const CONTROLS_KEY = 'xana.mock.controls'

/** Presets mock dev controls before the app loads. */
export async function presetControls(page, controls) {
  await page.addInitScript(([key, value]) => {
    if (!sessionStorage.getItem('xana.e2e.preset')) {
      localStorage.setItem(key, JSON.stringify(value))
      sessionStorage.setItem('xana.e2e.preset', '1')
    }
  }, [CONTROLS_KEY, controls])
}

/** Changes mock dev controls in a running page (applies to the next request). */
export async function setControls(page, patch) {
  await page.evaluate(([key, value]) => {
    const current = JSON.parse(localStorage.getItem(key) || '{}')
    localStorage.setItem(key, JSON.stringify({ ...current, ...value }))
  }, [CONTROLS_KEY, patch])
}

/** Signs in with the mock, which has no identity provider to go to: the sign-in button signs in in place. */
export async function signIn(page) {
  await page.getByRole('button', { name: 'Sign in' }).click()
}

/** Opens `path` and signs in, ending on the requested screen. */
export async function openSignedIn(page, path = '/') {
  await page.goto(path)
  await signIn(page)
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
}

export const AREAS = [
  ['/', 'Dashboard'],
  ['/incidents', 'Active incidents'],
  ['/explorer', 'Data explorer'],
  ['/alerts', 'Alerts'],
  ['/history', 'Incident history'],
  ['/dataspace', 'Dataspace'],
  ['/flink', 'Flink'],
  ['/system', 'System'],
]

/** Playback speed used by end-to-end tests, so every scenario finishes in seconds. */
export const E2E_SPEED = 25

/** Starts a run of `scenario` from the new-incident form and waits for its run view. */
export async function startScenario(page, scenario, { machine = 'press-brake-01', issue = `Scenario ${scenario}`, controls = {} } = {}) {
  await presetControls(page, { authEnabled: false, scenario, speed: E2E_SPEED, ...controls })
  await page.goto(`/incidents?new=1&machine=${encodeURIComponent(`urn:ngsi-ld:Machine:${machine}`)}`)
  await page.getByLabel('Issue').fill(issue)
  await page.getByRole('button', { name: 'Start analysis' }).click()
  await expect(page).toHaveURL(/\/incidents\/run-\d+$/)
}

/** Expects the run view to show `status` (the run's state value). */
export async function expectStatus(page, status) {
  await expect(page.locator('.run-header [data-status]')).toHaveAttribute('data-status', status, { timeout: 30_000 })
}

/**
 * Opens the escalation dialog of the shown run: from the clarification panel directly, from the
 * resolution panel after "No — still not fixed".
 */
export async function openEscalation(page) {
  const contact = page.getByRole('button', { name: 'Contact machine builder' })
  const notFixed = page.getByRole('button', { name: 'No — still not fixed' })
  await expect(contact.or(notFixed).first()).toBeVisible({ timeout: 30_000 })
  if (await notFixed.isVisible()) await notFixed.click()
  await contact.click()
}

/**
 * Sends the escalation of the shown run through the pre-flight dialog, without waiting for a status:
 * for scenarios whose machine builder answers at once, so that the run may already have moved past
 * `awaiting_machine_builder` when the test looks.
 */
export async function sendEscalation(page) {
  await openEscalation(page)
  const dialog = page.getByRole('dialog', { name: 'Send a support request to the machine builder' })
  await dialog.getByRole('button', { name: 'Send request' }).click()
  await expect(dialog).toHaveCount(0)
}

/** Escalates the shown run through the pre-flight dialog and waits until it awaits the machine builder. */
export async function escalate(page) {
  await sendEscalation(page)
  await expectStatus(page, 'awaiting_machine_builder')
}

/**
 * Clicks "Check status" until the run shows `status`. Each check waits only briefly, so a check that
 * comes before the simulated machine builder has closed is repeated soon instead of using up the test.
 */
export async function checkStatusUntil(page, status) {
  await expect(async () => {
    await page.getByRole('button', { name: 'Check status' }).click()
    await expect(page.locator('.run-header [data-status]')).toHaveAttribute('data-status', status, { timeout: 1000 })
  }).toPass({ intervals: [250, 500, 1000], timeout: 20_000 })
}

/** Sends a structured act from the conversation composer. */
export async function sendAct(page, act, { text, outcome } = {}) {
  const form = page.getByRole('form', { name: 'Send to the machine builder' })
  await form.getByLabel('Act').selectOption({ label: act })
  if (outcome) await form.getByLabel('Outcome').selectOption({ label: outcome })
  if (text) await form.getByLabel(/^Message/).fill(text)
  await form.getByRole('button', { name: 'Send' }).click()
}

export const panel = (page, name) => page.getByRole('region', { name, exact: true })
export const thread = (page) => page.getByRole('region', { name: 'Message thread' })

/**
 * Buttons that sit in the same row as a text input or select but are not
 * level with it (top or bottom edge off by more than 1 px). Returns a short
 * description of each, so a failing test names the culprits.
 */
export function misalignedControls(page) {
  return page.evaluate(() => {
    const CONTROL = 'input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]), select'
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 }
    const found = []
    for (const row of document.querySelectorAll('body *')) {
      const style = getComputedStyle(row)
      if (!(style.display.includes('flex') && !style.flexDirection.startsWith('column')) && !style.display.includes('grid')) continue
      const kids = [...row.children].filter(shown)
      const controls = kids.flatMap((k) => (k.matches(CONTROL) ? [k] : (k.querySelectorAll(CONTROL).length === 1 && !k.querySelector('button') ? [k.querySelector(CONTROL)] : [])))
      const buttons = kids.filter((k) => k.matches('button, .btn'))
      for (const b of buttons) {
        const br = b.getBoundingClientRect()
        for (const c of controls.filter(shown)) {
          const cr = c.getBoundingClientRect()
          if (!(br.top < cr.bottom && cr.top < br.bottom)) continue
          if (Math.abs(br.top - cr.top) > 1 || Math.abs(br.bottom - cr.bottom) > 1) {
            found.push(`"${(b.textContent || b.getAttribute('aria-label') || '').trim()}" vs "${(c.labels?.[0]?.textContent || c.getAttribute('aria-label') || c.name || '').trim()}"`)
          }
        }
      }
    }
    return [...new Set(found)]
  })
}
