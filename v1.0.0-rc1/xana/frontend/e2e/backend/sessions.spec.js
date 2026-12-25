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

// One session per operator, against the real Keycloak of the local environment's `auth` profile and its context
// broker: an administrator (`operator`) and a reader (`reader`) of the development realm at once, in two browsers.
// Runs only when asked: XANA_E2E_SIGNIN=1 with sign-in on. The restart needs XANA_E2E_BACKEND_RESTART, a command that
// restarts the backend and returns once it answers; live updates with nobody signed in need the `live` profile, a
// service client (KEYCLOAK_SERVICE_CLIENT_ID=xana-events) and XANA_E2E_BROKER_URL, the context broker's own address.
import { expect, test } from '@playwright/test'
import { execSync } from 'node:child_process'
import { signIn, signOut } from './keycloak'

test.skip(!process.env.XANA_E2E_SIGNIN, 'Set XANA_E2E_SIGNIN=1 with a backend that has sign-in on')
test.describe.configure({ mode: 'serial' })

const HEADER = { 'X-XANA-Request': '1' }
const ADMIN = { username: 'operator', password: 'operator', name: 'Sample Operator' }
const READER = { username: 'reader', password: 'reader', name: 'Sample Reader' }
const tag = () => Date.now().toString(36)
const node = (page, id) => page.locator(`[data-entity="${id}"]`).first()
const attribute = (page, id, name) => node(page, id).locator(`[data-attribute="${name}"]`).first()
const access = (page, id) => page.locator(`[data-access="${id}"]`)
const entityPath = (id) => `/api/ngsi/entities/${encodeURIComponent(id)}`

/** A browser of its own, with its own cookies. */
async function browserFor(browser, baseURL) {
  const context = await browser.newContext({ baseURL })
  return { context, page: await context.newPage() }
}

async function createEntity(request, attributes) {
  const id = `urn:ngsi-ld:E2e:sessions-${tag()}`
  const created = await request.post('/api/ngsi/import', { headers: HEADER, data: [{ id, type: 'E2e', ...attributes }] })
  expect(created.status()).toBe(200)
  return id
}

test('an administrator and a reader at once: each their own user and rights, the reader refused, the admin not', async ({ browser }, info) => {
  const baseURL = info.project.use.baseURL
  const admin = await browserFor(browser, baseURL)
  const reader = await browserFor(browser, baseURL)
  try {
    await signIn(admin.page, ADMIN, '/system#access')
    await signIn(reader.page, READER, '/system#access')

    // Each browser shows its own operator, also after the other signed in.
    await admin.page.reload()
    await expect(admin.page.getByRole('region', { name: 'Session' }).getByText(ADMIN.name)).toBeVisible()
    await expect(reader.page.getByRole('region', { name: 'Session' }).getByText(READER.name)).toBeVisible()
    await expect(admin.page.getByText(READER.name)).toHaveCount(0)
    await expect(reader.page.getByText(ADMIN.name)).toHaveCount(0)

    // And its own rights, in the status and in "Your access".
    const adminStatus = await (await admin.context.request.get('/api/auth/status')).json()
    const readerStatus = await (await reader.context.request.get('/api/auth/status')).json()
    expect(adminStatus).toMatchObject({ valid: true, user: { username: ADMIN.username }, may_read_data: true, may_write_data: true })
    expect(readerStatus).toMatchObject({ valid: true, user: { username: READER.username }, may_read_data: true, may_write_data: false })
    await expect(access(admin.page, 'broker_write')).toContainText('Allowed')
    await expect(access(reader.page, 'broker_write')).toContainText('No access (role missing)')
    await expect(access(reader.page, 'broker_read')).toContainText('Allowed')
    await expect(access(reader.page, 'machine_events')).toHaveCount(0)

    const id = await createEntity(admin.context.request, { note: { type: 'Property', value: 'old' } })
    try {
      // The reader's edit: the UI offers none, and the backend refuses it, naming the write role, while the
      // administrator is signed in in the other browser.
      await reader.page.goto(`/explorer/${encodeURIComponent(id)}?id=${encodeURIComponent(id)}`)
      await expect(attribute(reader.page, id, 'note')).toContainText('old')
      const refused = await reader.context.request.patch(`${entityPath(id)}/attrs`, { headers: HEADER, data: { note: { value: 'by the reader' } } })
      // 403: the session is valid, its role is not; a 401 would send the reader to sign-in.
      expect(refused.status()).toBe(403)
      const body = await refused.json()
      expect(body.error.kind).toBe('unauthorized')
      expect(body.error.message).toContain('Factory-Admin')

      // The administrator's edit in place succeeds, and the reader's attempt changed nothing before it.
      await admin.page.goto(`/explorer/${encodeURIComponent(id)}?id=${encodeURIComponent(id)}`)
      await expect(attribute(admin.page, id, 'note')).toContainText('old')
      await attribute(admin.page, id, 'note').getByRole('button', { name: /old/ }).click()
      await admin.page.getByLabel('New value of note').fill('by the admin')
      await admin.page.getByLabel('New value of note').press('Enter')
      await expect(admin.page.getByLabel('New value of note')).toHaveCount(0)
      await admin.page.reload()
      await expect(attribute(admin.page, id, 'note')).toContainText('by the admin')

      // The reader signs out: the administrator stays signed in and keeps working.
      await signOut(reader.page)
      expect((await reader.context.request.get('/api/agent/runs')).status()).toBe(401)
      await admin.page.reload()
      await expect(attribute(admin.page, id, 'note')).toContainText('by the admin')
      await expect(admin.page.getByRole('button', { name: 'Sign in' })).toHaveCount(0)
      expect((await admin.context.request.get('/api/agent/runs')).status()).toBe(200)
      expect(await (await admin.context.request.get('/api/auth/status')).json()).toMatchObject({ valid: true, user: { username: ADMIN.username } })
    } finally {
      await admin.context.request.delete(entityPath(id), { headers: HEADER })
    }
  } finally {
    await admin.context.close()
    await reader.context.close()
  }
})

test('without a session the API answers 401, and a stream is refused', async ({ playwright, page }, info) => {
  const anonymous = await playwright.request.newContext({ baseURL: info.project.use.baseURL })
  try {
    for (const path of ['/api/agent/runs', '/api/ngsi/types', '/api/diagnostics']) {
      const answer = await anonymous.get(path)
      expect(answer.status(), path).toBe(401)
      expect((await answer.json()).error.kind).toBe('unauthorized')
    }
    // The open routes still answer, and say that no session is valid.
    expect((await (await anonymous.get('/api/auth/config')).json()).enabled).toBe(true)
    expect((await (await anonymous.get('/api/auth/status')).json()).valid).toBe(false)
  } finally {
    await anonymous.dispose()
  }
  await page.goto('/system')
  const stream = await page.evaluate(() => new Promise((resolve) => {
    const socket = new WebSocket(`ws://${location.host}/api/ngsi/ws`)
    let message = null
    socket.onmessage = (event) => { message = event.data }
    socket.onopen = () => setTimeout(() => resolve({ opened: true, message }), 1000)
    socket.onclose = () => resolve({ opened: false, message })
  }))
  expect(stream).toEqual({ opened: false, message: null })
})

test('a form posted from another origin with the cookie but without the header is refused with 403, and nothing changes', async ({ page }) => {
  await signIn(page, ADMIN)
  const runs = async () => (await (await page.context().request.get('/api/agent/runs')).json()).length
  const before = await runs()
  const posted = await page.context().request.post('/api/agent/run', {
    headers: { Origin: 'http://sibling.example.org', 'Content-Type': 'application/x-www-form-urlencoded' },
    form: { machine_id: 'urn:ngsi-ld:Machine:laser-cutter-01', issue: 'Posted by another page' },
  })
  expect(posted.status()).toBe(403)
  expect((await posted.json()).error.kind).toBe('forbidden')
  expect(await runs()).toBe(before)
  await signOut(page)
})

test('a backend restart sends both browsers to sign-in, and each returns to its screen', async ({ browser }, info) => {
  test.skip(!process.env.XANA_E2E_BACKEND_RESTART, 'needs XANA_E2E_BACKEND_RESTART')
  test.setTimeout(240_000)
  const baseURL = info.project.use.baseURL
  const admin = await browserFor(browser, baseURL)
  const reader = await browserFor(browser, baseURL)
  try {
    await signIn(admin.page, ADMIN, '/alerts')
    await signIn(reader.page, READER, '/incidents')
    execSync(process.env.XANA_E2E_BACKEND_RESTART, { stdio: 'inherit', timeout: 180_000 })

    // The next request of each UI is refused: both show the sign-in screen, on the screen they were on.
    for (const { page, path } of [{ page: admin.page, path: '/alerts' }, { page: reader.page, path: '/incidents' }]) {
      await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible({ timeout: 30_000 })
      expect(new URL(page.url()).pathname).toBe(path)
    }
    expect((await admin.context.request.get('/api/agent/runs')).status()).toBe(401)

    // Keycloak's session outlived the backend's: no password asked, straight back to the screen.
    await admin.page.getByRole('button', { name: 'Sign in' }).click()
    await expect(admin.page.getByRole('heading', { name: 'Alerts', level: 1 })).toBeVisible()
    expect(new URL(admin.page.url()).pathname).toBe('/alerts')
    await signOut(admin.page)
  } finally {
    await admin.context.close()
    await reader.context.close()
  }
})

test('live updates arrive with nobody signed in, on the service identity, and reach a reader', async ({ browser, playwright }, info) => {
  const brokerUrl = process.env.XANA_E2E_BROKER_URL
  test.skip(!brokerUrl, 'needs XANA_E2E_BROKER_URL and the live profile')
  test.setTimeout(120_000)
  const baseURL = info.project.use.baseURL
  const broker = await playwright.request.newContext({ baseURL: brokerUrl })
  const id = `urn:ngsi-ld:E2e:nobody-${tag()}`
  const ld = { 'Content-Type': 'application/json', Link: '<https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld>; rel="http://www.w3.org/ns/json-ld#context"; type="application/ld+json"' }
  const setNote = (value) => broker.patch(`/ngsi-ld/v1/entities/${encodeURIComponent(id)}/attrs`, { headers: ld, data: { note: { type: 'Property', value } } })
  const reader = await browserFor(browser, baseURL)
  try {
    // Nobody signed in in any browser here: the change goes to the broker directly.
    expect((await broker.post('/ngsi-ld/v1/entities', { headers: ld, data: { id, type: 'E2e', note: { type: 'Property', value: 'v0' } } })).status()).toBe(201)
    await signIn(reader.page, READER)
    await expect.poll(async () => (await (await reader.context.request.get('/api/ngsi/subscription-health')).json()).state, { timeout: 60_000 }).toBe('active')
    await signOut(reader.page)

    // Signed out again, a change still arrives: the subscription is the service identity's.
    await expect(async () => {
      expect((await setNote(`nobody ${Date.now()}`)).status()).toBe(204)
    }).toPass({ timeout: 10_000 })
    await signIn(reader.page, READER)
    await expect.poll(async () => (await (await reader.context.request.get('/api/ngsi/subscription-health')).json()).delivery, { timeout: 30_000 }).toBe('confirmed')

    // And the reader's explorer receives changes with no reload.
    await reader.page.goto(`/explorer/${encodeURIComponent(id)}?id=${encodeURIComponent(id)}`)
    const note = attribute(reader.page, id, 'note')
    await expect(note).toContainText('nobody')
    await expect(async () => {
      expect((await setNote('seen by the reader')).status()).toBe(204)
      await expect(note).toContainText('seen by the reader', { timeout: 3000 })
    }).toPass({ timeout: 30_000 })
  } finally {
    await broker.delete(`/ngsi-ld/v1/entities/${encodeURIComponent(id)}`)
    await broker.dispose()
    await reader.context.close()
  }
})
