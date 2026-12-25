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

// User management against the real Keycloak of the local environment's `auth` profile, with the user management
// client (backend/README.md): the tenant superuser `tenant-admin` creates a user, who signs in to XANA with the
// temporary password on Keycloak's sign-in page and sets a new one there, at the first sign-in; then the superuser
// changes, disables, enables, resets and deletes that user. Runs only when asked: XANA_E2E_SIGNIN=1, with the backend
// started with KEYCLOAK_USER_ADMIN_CLIENT_ID. XANA_E2E_KEYCLOAK_URL is Keycloak as this machine reaches it (default
// http://localhost:8081), used to read the user's token directly. No password of the test user is written anywhere:
// each one lives in this run only.
import { randomBytes } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { KEYCLOAK, passwordStatus, signIn, signInAtKeycloak } from './keycloak'

test.skip(!process.env.XANA_E2E_SIGNIN, 'Set XANA_E2E_SIGNIN=1 with a backend that has sign-in and user management on')
test.describe.configure({ mode: 'serial' })

const HEADER = { 'X-XANA-Request': '1' }
const SUPERUSER = { username: 'tenant-admin', password: 'tenant-admin' }
const FACTORY_ADMIN = { username: 'operator', password: 'operator' }
const tag = Date.now().toString(36)
const NEW_USER = { username: `e2e-${tag}`, firstName: 'Anna', lastName: 'Berg', email: `e2e-${tag}@example.org` }
// Passwords of this run only, never printed.
const ownPassword = (n) => `Own-${tag}-${n}-${randomBytes(4).toString('hex')}`

async function browserFor(browser, baseURL) {
  const context = await browser.newContext({ baseURL })
  return { context, page: await context.newPage() }
}

/** The claims of a token Keycloak gives the user directly, as the platform's services read them. */
async function claimsOf(playwright, who) {
  const api = await playwright.request.newContext()
  try {
    const answer = await api.post(`${KEYCLOAK}/realms/iff/protocol/openid-connect/token`, {
      form: { grant_type: 'password', client_id: 'scorpio', username: who.username, password: who.password },
    })
    expect(answer.status()).toBe(200)
    const token = (await answer.json()).access_token
    return JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString())
  } finally {
    await api.dispose()
  }
}

/** A first sign-in in a browser of its own: the temporary password, then a new one, on Keycloak's page. */
async function firstSignIn(browser, baseURL, who, newPassword) {
  const fresh = await browserFor(browser, baseURL)
  await fresh.page.goto('/system')
  await signInAtKeycloak(fresh.page, who, { newPassword })
  await expect(fresh.page.getByRole('button', { name: /account and factory details/ })).toBeVisible()
  await expect(fresh.page).toHaveURL(/\/system$/)
  return fresh
}

const usersTable = (page) => page.getByRole('table', { name: 'Users with their state and role sets' })
const row = (page, username) => usersTable(page).getByRole('row', { name: new RegExp(`^${username}\\b`) })

test('a new user sets a new password at the first sign-in, and the superuser manages them', async ({ browser, playwright }, info) => {
  test.setTimeout(180_000)
  const baseURL = info.project.use.baseURL
  const admin = await browserFor(browser, baseURL)
  let newcomer = null
  let created = false
  try {
    // The superuser creates a Factory-Reader; the dialog hands over the temporary password.
    await signIn(admin.page, SUPERUSER, '/users')
    await admin.page.getByRole('button', { name: 'New user…' }).click()
    const form = admin.page.getByRole('dialog', { name: 'New user' })
    await form.getByLabel(/^Username/).fill(NEW_USER.username)
    await form.getByLabel(/^First name/).fill(NEW_USER.firstName)
    await form.getByLabel(/^Last name/).fill(NEW_USER.lastName)
    await form.getByLabel(/^E-mail/).fill(NEW_USER.email)
    await form.getByRole('checkbox', { name: /^Factory-Reader/ }).check()
    await form.getByRole('button', { name: 'Create user' }).click()
    const done = admin.page.getByRole('dialog', { name: 'User created' })
    const temporary = (await done.getByTestId('temporary-password').textContent()).trim()
    created = true
    expect(temporary).toMatch(/^[A-Za-z0-9]{20}$/)
    await expect(done.getByText(`${NEW_USER.username} signs in with this temporary password and sets a new password at their first sign-in.`)).toBeVisible()
    await expect(done.getByRole('link')).toHaveCount(0)
    await done.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(row(admin.page, NEW_USER.username)).toContainText('Password change pending')

    // The new user's first sign-in: Keycloak's page takes the temporary password and asks for a new one, then XANA
    // opens on the requested screen.
    const temporaryOne = { username: NEW_USER.username, password: temporary }
    const own = { username: NEW_USER.username, password: ownPassword(1) }
    newcomer = await firstSignIn(browser, baseURL, temporaryOne, own.password)
    expect(await (await newcomer.context.request.get('/api/auth/status')).json()).toMatchObject({
      valid: true, user: { username: NEW_USER.username }, may_read_data: true, may_write_data: false, may_manage_users: false,
    })
    // Its token carries Factory-Reader on the platform's client and on the knowledge base's.
    let claims = await claimsOf(playwright, own)
    expect(claims.resource_access?.scorpio?.roles).toContain('Factory-Reader')
    expect(claims.resource_access?.fuseki?.roles).toContain('Factory-Reader')
    expect(claims.realm_access?.roles ?? []).not.toContain('kms-admin')

    // KMS deployer, too.
    await row(admin.page, NEW_USER.username).getByRole('button', { name: `Roles… (${NEW_USER.username})` }).click()
    const roles = admin.page.getByRole('dialog', { name: `Role sets of ${NEW_USER.username}` })
    await roles.getByRole('checkbox', { name: /^KMS deployer/ }).check()
    await roles.getByRole('button', { name: 'Save role sets' }).click()
    await expect(roles).toHaveCount(0)
    await expect(row(admin.page, NEW_USER.username).getByRole('listitem')).toHaveText(['Factory-Reader', 'KMS deployer'])
    claims = await claimsOf(playwright, own)
    expect(claims.realm_access?.roles).toContain('kms-admin')
    expect(claims.resource_access?.scorpio?.roles).toContain('Factory-Reader')

    // Disabled: Keycloak refuses the password; enabled again: it takes it.
    await row(admin.page, NEW_USER.username).getByRole('button', { name: `Disable (${NEW_USER.username})` }).click()
    await expect(row(admin.page, NEW_USER.username)).toContainText('Disabled')
    // Their open XANA session ended with it, not only at the next token.
    expect((await newcomer.context.request.get('/api/diagnostics')).status()).toBe(401)
    expect((await admin.context.request.get('/api/auth/status')).status()).toBe(200)
    expect(await passwordStatus(playwright, own)).toBe(400)
    await row(admin.page, NEW_USER.username).getByRole('button', { name: `Enable (${NEW_USER.username})` }).click()
    await expect(row(admin.page, NEW_USER.username)).toContainText('Enabled')
    expect(await passwordStatus(playwright, own)).toBe(200)

    // Reset: the old password is refused, and the new temporary one leads to a new password at the next sign-in.
    await row(admin.page, NEW_USER.username).getByRole('button', { name: `Reset password… (${NEW_USER.username})` }).click()
    await admin.page.getByRole('dialog', { name: `Reset the password of ${NEW_USER.username}?` }).getByRole('button', { name: 'Reset password' }).click()
    const reset = admin.page.getByRole('dialog', { name: 'Password reset' })
    const again = (await reset.getByTestId('temporary-password').textContent()).trim()
    await expect(reset.getByText(`${NEW_USER.username} signs in with this temporary password and sets a new password at their next sign-in.`)).toBeVisible()
    await reset.getByRole('button', { name: 'Close', exact: true }).click()
    expect(await passwordStatus(playwright, own)).toBe(401)
    const fresh = await firstSignIn(browser, baseURL, { username: NEW_USER.username, password: again }, ownPassword(2))
    await fresh.context.close()

    // Deleted after typing the username.
    await row(admin.page, NEW_USER.username).getByRole('button', { name: `Delete… (${NEW_USER.username})` }).click()
    const remove = admin.page.getByRole('dialog', { name: `Delete ${NEW_USER.username}?` })
    await remove.getByLabel(`Type the username ${NEW_USER.username} to confirm`).fill(NEW_USER.username)
    await remove.getByRole('button', { name: 'Delete' }).click()
    await expect(row(admin.page, NEW_USER.username)).toHaveCount(0)
    created = false
    expect(await passwordStatus(playwright, own)).toBe(401)
  } finally {
    if (created) {
      // Leave no test user behind: delete it through the API as the superuser.
      const list = await (await admin.context.request.get(`/api/users?search=${NEW_USER.username}`)).json()
      for (const user of list.users ?? []) {
        if (user.username === NEW_USER.username) {
          await admin.context.request.delete(`/api/users/${user.id}`, { headers: HEADER, data: { confirm: user.username } })
        }
      }
    }
    await admin.context.close()
    await newcomer?.context.close()
  }
})

test('a Factory-Admin without Tenant-Admin sees no Users entry and is refused by /api/users', async ({ page }) => {
  await signIn(page, FACTORY_ADMIN)
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Users' })).toHaveCount(0)
  for (const [method, path] of [['GET', '/api/users'], ['GET', '/api/users/actions'], ['POST', '/api/users']]) {
    const answer = await page.context().request.fetch(path, { method, headers: HEADER, data: method === 'POST' ? { ...NEW_USER, roleSets: [] } : undefined })
    // Signed in, but without the role: 403; 401 means no session.
    expect(answer.status(), `${method} ${path}`).toBe(403)
    expect((await answer.json()).error).toMatchObject({ kind: 'unauthorized', message: 'Only an operator with the realm role Tenant-Admin can do this.' })
  }
  // The refusal doesn't end the session.
  expect((await page.context().request.get('/api/auth/status')).status()).toBe(200)
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
})

test('the installer\'s users have no controls and refuse every change, also an administrator through a group', async ({ browser }, info) => {
  const { context, page } = await browserFor(browser, info.project.use.baseURL)
  try {
    await signIn(page, SUPERUSER, '/users')
    // `deputy` holds nothing directly: their group's parent group administers the realm.
    for (const username of ['deputy', SUPERUSER.username]) {
      await page.getByRole('searchbox').fill(username)
      await expect(row(page, username)).toBeVisible()
      await expect(row(page, username).getByRole('button')).toHaveCount(0)
      const { users } = await (await page.request.get(`/api/users?search=${username}`)).json()
      const user = users.find((u) => u.username === username)
      expect(user.readOnly).toBe(true)
      for (const [method, path, data] of [
        ['PUT', '/roles', { roleSets: ['factory-admin'] }],
        ['POST', '/disable'],
        ['POST', '/reset-password'],
        ['DELETE', '', { confirm: username }],
      ]) {
        const answer = await page.request.fetch(`/api/users/${user.id}${path}`, { method, headers: HEADER, data })
        expect(answer.status(), `${username}: ${method} ${path}`).toBe(409)
      }
    }
  } finally {
    await context.close()
  }
})

test('a role from a group is shown as such, and taking the role sets away says that the group still gives it', async ({ browser }, info) => {
  const { context, page } = await browserFor(browser, info.project.use.baseURL)
  try {
    await signIn(page, SUPERUSER, '/users')
    await page.getByRole('searchbox').fill('teammate')
    const through = 'through a group or another role: Factory-Reader on scorpio'
    await expect(row(page, 'teammate').getByRole('listitem')).toHaveText([`Factory-Reader ${through}`])
    await row(page, 'teammate').getByRole('button', { name: 'Roles… (teammate)' }).click()
    const dialog = page.getByRole('dialog', { name: 'Role sets of teammate' })
    await expect(dialog.getByRole('checkbox', { name: /^Factory-Reader/ })).not.toBeChecked()
    await dialog.getByRole('button', { name: 'Save role sets' }).click()
    const saved = page.getByRole('dialog', { name: 'Role sets of teammate saved' })
    await expect(saved.getByRole('status')).toHaveText('A group or another role still gives this user Factory-Reader on scorpio: that is changed in Keycloak.')
  } finally {
    await context.close()
  }
})
