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
import { presetControls } from './helpers'

// Companion-specification types are longer than the Data overview tile is wide (#214).
const LONG_TYPES = [
  'http://opcfoundation.org/UA/Machinery/MachineryItemState_StateMachineType',
  'http://opcfoundation.org/UA/Machinery/Jobs/ISA95JobOrderReceiverObjectType',
]
const STORE_KEY = 'xana.mock.store.v1'

test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: false, newAlerts: false })
  // The mock keeps its store in sessionStorage: load it once, add entities of the long types
  // (more than of any seeded type, so they are listed first), and load the dashboard again.
  await page.goto('/')
  await expect(page.getByRole('region', { name: 'Data overview' })).toBeVisible()
  await page.evaluate(([key, types]) => {
    const state = JSON.parse(sessionStorage.getItem(key))
    types.forEach((type, t) => {
      for (let n = 0; n < 40; n++) state.entities.push({ id: `urn:ngsi-ld:e2e:${t}:${n}`, type })
    })
    sessionStorage.setItem(key, JSON.stringify(state))
  }, [STORE_KEY, LONG_TYPES])
  await page.reload()
})

/** The boxes of the Data overview tile, its rows, their names and counts, and of the other tiles. */
const boxes = (tile) => tile.evaluate((region) => {
  const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom } }
  const card = region.closest('.tile') ?? region
  return {
    tile: box(card),
    others: [...document.querySelectorAll('.tile')].filter((t) => t !== card && !card.contains(t) && !t.contains(card)).map(box),
    rows: [...card.querySelectorAll('.tile__item')].map((li) => ({
      row: box(li),
      name: box(li.querySelector('.tile__type')),
      count: box(li.querySelector('.tile__count')),
      countText: li.querySelector('.tile__count').textContent,
      title: li.querySelector('.tile__type').getAttribute('title'),
    })),
  }
})

const overlaps = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5

for (const [label, viewport] of [['wide', { width: 1440, height: 900 }], ['narrow', { width: 760, height: 900 }]]) {
  test(`${label} window: every row of the Data overview stays inside its tile, with its count, and over no other tile`, async ({ page }) => {
    await page.setViewportSize(viewport)
    const tile = page.getByRole('region', { name: 'Data overview' })
    for (const type of LONG_TYPES) await expect(tile.locator(`.tile__type[title="${type}"]`)).toBeVisible()
    const b = await boxes(tile)
    expect(b.rows.length).toBeGreaterThan(0)
    for (const r of b.rows) {
      expect(r.row.right, r.title).toBeLessThanOrEqual(b.tile.right + 0.5)
      expect(r.name.right, r.title).toBeLessThanOrEqual(r.count.left + 0.5)
      expect(r.count.right, r.title).toBeLessThanOrEqual(b.tile.right + 0.5)
      expect(r.count.right - r.count.left, r.title).toBeGreaterThan(0)
      expect(r.countText, r.title).toMatch(/^\d+$/)
    }
    for (const other of b.others) expect(overlaps(b.tile, other)).toBe(false)
  })
}
