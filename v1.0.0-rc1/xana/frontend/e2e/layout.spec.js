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
import { AREAS, expectStatus, misalignedControls, presetControls, startScenario } from './helpers'

test.use({ viewport: { width: 800, height: 900 } })

test('below 900 px every area fits without horizontal scrolling', async ({ page }) => {
  await presetControls(page, { authEnabled: false })
  for (const [path, label] of AREAS) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1, name: label })).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow, `${path} overflows horizontally`).toBeLessThanOrEqual(0)
  }
})

test('run view, conversation and incident detail fit and stack below 900 px', async ({ page }) => {
  await presetControls(page, { authEnabled: false })
  for (const [path, heading] of [['/incidents/run-1002', 'Incident #42'], ['/incidents/run-1003', 'Incident #43'], ['/history/32', 'Incident #32']]) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 2, name: heading })).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow, `${path} overflows horizontally`).toBeLessThanOrEqual(0)
    const [list, main] = await Promise.all(['.split__side', '.split__main'].map((sel) => page.locator(sel).evaluate((el) => el.getBoundingClientRect())))
    expect(main.top).toBeGreaterThan(list.top)
    expect(Math.round(main.left)).toBe(Math.round(list.left))
  }
})

test('dashboard tiles are in one column below 900 px', async ({ page }) => {
  await presetControls(page, { authEnabled: false })
  await page.goto('/')
  const tiles = page.locator('.dashboard-grid > .card')
  await expect(tiles).toHaveCount(5)
  const lefts = await tiles.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left)))
  expect(new Set(lefts).size).toBe(1)
})

test('entity view, history and alert detail fit and stack below 900 px', async ({ page }) => {
  await presetControls(page, { authEnabled: false, newAlerts: false })
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)

  await page.goto('/explorer/urn%3Angsi-ld%3ASensor%3Achiller-01-flow?type=Sensor')
  await page.getByRole('button', { name: '2 sub-attributes of value' }).click()
  await page.getByRole('button', { name: 'Expand urn:ngsi-ld:Machine:chiller-01 in place' }).click()
  await expect(page.locator('.attr-line__nested [data-entity="urn:ngsi-ld:Machine:chiller-01"] [data-attribute="status"]')).toBeVisible()
  await page.getByRole('button', { name: 'History of value' }).click()
  await expect(page.getByRole('region', { name: 'History of value' }).getByRole('table')).toBeVisible()
  expect(await overflow(), 'entity view overflows horizontally').toBeLessThanOrEqual(0)
  const [query, list] = await Promise.all(['.query-bar', '.entity-list'].map((sel) => page.locator(sel).first().evaluate((el) => el.getBoundingClientRect())))
  expect(list.top).toBeGreaterThan(query.top)
  expect(Math.round(list.left)).toBe(Math.round(query.left))

  await page.goto('/alerts/alert-001')
  await expect(page.getByRole('article', { name: 'Alert alert-001' })).toBeVisible()
  expect(await overflow(), 'alerts overflow horizontally').toBeLessThanOrEqual(0)
  const [table, detail] = await Promise.all(['.alert-list', '.alert-detail'].map((sel) => page.locator(sel).evaluate((el) => el.getBoundingClientRect())))
  expect(detail.top).toBeGreaterThan(table.top)
})

test('dataspace and system sections stack below 900 px', async ({ page }) => {
  await presetControls(page, { authEnabled: false })
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  const box = (sel) => page.locator(sel).first().evaluate((el) => el.getBoundingClientRect())

  await page.goto('/dataspace?peer=peer-formwerk')
  await expect(page.getByRole('table', { name: 'What Formwerk Press Technology may access here' })).toBeVisible()
  expect(await overflow(), 'dataspace overflows horizontally').toBeLessThanOrEqual(0)
  const [connection, tier, list, detail] = await Promise.all(['.dataspace-connection', '.sharing-tier', '.peer-list', '.peers__detail'].map(box))
  // The tier is a line inside the gateway card.
  expect(tier.top).toBeGreaterThan(connection.top)
  expect(tier.left).toBeGreaterThanOrEqual(connection.left)
  expect(tier.bottom).toBeLessThanOrEqual(connection.bottom)
  expect(list.top).toBeGreaterThan(connection.bottom)
  expect(detail.top).toBeGreaterThan(list.top)

  await page.goto('/system')
  await expect(page.getByRole('button', { name: 'Check again' })).toBeVisible()
  expect(await overflow(), 'system overflows horizontally').toBeLessThanOrEqual(0)
  await page.goto('/system#configuration')
  await expect(page.getByRole('region', { name: 'Allowed contexts' })).toBeVisible()
  expect(await overflow(), 'system configuration overflows horizontally').toBeLessThanOrEqual(0)
  const [settings, contexts] = await Promise.all(['.service-settings', '.allowed-contexts'].map(box))
  expect(contexts.top).toBeGreaterThan(settings.top)
  expect(Math.round(contexts.left)).toBe(Math.round(settings.left))
})

test('buttons next to inputs and selects are level with them', async ({ page }) => {
  await presetControls(page, { authEnabled: false })
  await page.goto('/')
  await expect(page.getByRole('button', { name: 'Refresh now' })).toBeVisible()
  expect(await misalignedControls(page)).toEqual([])
})

for (const [name, path, open] of [
  ['explorer toolbar and query conditions', '/explorer?type=Machine', async (page) => {
    await page.getByRole('button', { name: 'More filters' }).click()
    await page.getByRole('button', { name: 'Add condition' }).click()
  }],
  ['explorer value editor', '/explorer/urn%3Angsi-ld%3AMachine%3Apress-brake-01?type=Machine', async (page) => page.getByRole('button', { name: /^Edit status/ }).first().click()],
  ['import from a URL', '/explorer', async (page) => {
    await page.getByRole('button', { name: 'Import…' }).click()
    await page.getByRole('dialog').getByLabel('URL', { exact: true }).check()
    await expect(page.getByRole('button', { name: 'Fetch' })).toBeVisible()
  }],
  ['alert filters', '/alerts', async (page) => expect(page.locator('tbody tr').first()).toBeVisible()],
  ['system forms', '/system#documents', async (page) => expect(page.getByRole('button', { name: 'Run test query' })).toBeVisible()],
  ['dataspace', '/dataspace?peer=peer-formwerk', async (page) => expect(page.getByRole('table', { name: 'What Formwerk Press Technology may access here' })).toBeVisible()],
  ['dataspace connect form', '/dataspace', async (page) => {
    await page.getByRole('button', { name: 'Disconnect…' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Disconnect' }).click()
    await expect(page.getByRole('form', { name: 'Connect to the dataspace' })).toBeVisible()
  }],
]) {
  test(`${name}: buttons are level with the inputs next to them`, async ({ page }) => {
    await presetControls(page, { authEnabled: false, newAlerts: false })
    await page.goto(path)
    await open(page)
    await expect(page.getByText(/^Loading/)).toHaveCount(0)
    expect(await misalignedControls(page)).toEqual([])
  })
}

test('an issue with a long IRI stays inside its card in the list and in the run view, at any width', async ({ page }) => {
  const issue = 'Model validation for relationship https://industryfusion.github.io/contexts/example/v0.1/hasFilterCartridgeWithAVeryLongName failed for urn:filter:2. Found 0 relationships instead of [1, 1]! why is that?'
  await startScenario(page, 'confident', { issue })
  for (const width of [1280, 800]) {
    await page.setViewportSize({ width, height: 900 })
    const item = page.locator('.run-list__item', { hasText: 'Model validation for relationship' }).first()
    await expect(item).toBeVisible()
    const text = item.locator('.run-list__issue')
    await expect(text).toHaveAttribute('title', issue)
    const [box, card] = await Promise.all([text.boundingBox(), page.locator('.run-list').first().boundingBox()])
    expect(box.x + box.width, `the issue overflows its card at ${width} px`).toBeLessThanOrEqual(card.x + card.width + 1)
    expect(await text.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    // The run header shows the issue on one line, cut with an ellipsis, and all of it as the tooltip.
    const header = page.locator('.run-header__issue')
    await expect(header).toHaveAttribute('title', issue)
    const [h, bar] = await Promise.all([header.boundingBox(), page.locator('.run-header').boundingBox()])
    expect(h.x + h.width).toBeLessThanOrEqual(bar.x + bar.width + 1)
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
  }
})

test('a past incident with a long IRI stays inside its card in the history list and in the incident detail', async ({ page }) => {
  const iri = 'https://industryfusion.github.io/contexts/example/v0.1/hasFilterCartridgeWithAVeryLongNameThatDoesNotBreak'
  const issue = `Model validation for relationship ${iri} failed for urn:filter:2. Found 0 relationships instead of [1, 1]!`
  const rootCause = `The relationship ${iri} points to no cartridge`
  await presetControls(page, { authEnabled: false })
  // The mock keeps its store in sessionStorage: load it once, give incident 32 the long issue and root cause, and
  // load again.
  await page.goto('/history')
  await expect(page.getByRole('heading', { level: 1, name: 'Incident history' })).toBeVisible()
  await page.evaluate(([long]) => {
    const state = JSON.parse(sessionStorage.getItem('xana.mock.store.v1'))
    Object.assign(state.incidents.find((i) => i.id === '32'), { issue: long.issue, rootCause: long.rootCause })
    sessionStorage.setItem('xana.mock.store.v1', JSON.stringify(state))
  }, [{ issue, rootCause }])
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  for (const width of [1280, 800]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/history')
    const text = page.locator('.incident-list .run-list__issue', { hasText: 'Model validation for relationship' })
    await expect(text).toHaveAttribute('title', issue)
    const [box, card] = await Promise.all([text.boundingBox(), page.locator('.incident-list').boundingBox()])
    expect(box.x + box.width, `the issue overflows its card at ${width} px`).toBeLessThanOrEqual(card.x + card.width + 1)
    expect(await text.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    expect(await overflow(), `the history list scrolls sideways at ${width} px`).toBeLessThanOrEqual(0)

    await page.goto('/history/32')
    await expect(page.getByRole('heading', { level: 2, name: 'Incident #32' })).toBeVisible()
    const value = page.locator('.details dd', { hasText: rootCause })
    await expect(value).toBeVisible()
    const summary = page.getByRole('region', { name: 'Summary' })
    const [v, s] = await Promise.all([value.boundingBox(), summary.boundingBox()])
    expect(v.x + v.width, `the root cause overflows the detail at ${width} px`).toBeLessThanOrEqual(s.x + s.width + 1)
    expect(await value.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    expect(await overflow(), `the incident detail scrolls sideways at ${width} px`).toBeLessThanOrEqual(0)
  }
})

test('a long machine ID stays inside its card and clear of the status badge: dashboard, active and past incidents', async ({ page }) => {
  await startScenario(page, 'confident')  // the demo keeps its data from the first change on
  await expectStatus(page, 'awaiting_confirmation')
  await page.evaluate(() => {
    const key = 'xana.mock.store.v1'
    const long = (id) => `urn:ifric:example-site-machine-00000000-0000-4000-8000-${id.split(':').at(-1)}-000000000000`
    const state = JSON.parse(sessionStorage.getItem(key))
    const ids = new Set([...state.runs, ...state.incidents].map((r) => r.machineId))
    let text = JSON.stringify(state)
    for (const id of ids) text = text.replaceAll(`"${id}"`, `"${long(id)}"`)
    sessionStorage.setItem(key, text)
  })
  for (const [path, card] of [['/', '.tile__item--toned'], ['/incidents/run-1003', '.run-header'], ['/history/32', '.run-header']]) {
    for (const width of [1500, 1000, 480]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto(path)
      await expect(page.locator(`${card} .entity-ref__link`).first()).toBeVisible()
      const problems = await page.evaluate((selector) => {
        const found = []
        for (const el of document.querySelectorAll(selector)) {
          const box = el.getBoundingClientRect()
          const badges = [...el.querySelectorAll('.badge')].map((b) => b.getBoundingClientRect())
          for (const link of el.querySelectorAll('.entity-ref__link')) {
            for (const r of link.getClientRects()) {
              if (r.right > box.right + 1) found.push(`outside: ${link.textContent}`)
              if (badges.some((b) => r.left < b.right && b.left < r.right && r.top < b.bottom && b.top < r.bottom)) found.push(`under a badge: ${link.textContent}`)
            }
          }
          if (badges.some((b) => b.right > box.right + 1)) found.push('a badge is outside')
        }
        return found
      }, card)
      expect(problems, `${path} at ${width} px`).toEqual([])
    }
  }
  await page.setViewportSize({ width: 1500, height: 700 })
  await page.goto('/')
  await expect(page.locator('.tile__item--toned .entity-ref__link').first()).toBeVisible()
  if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT })
})
