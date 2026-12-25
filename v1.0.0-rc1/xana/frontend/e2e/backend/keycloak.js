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

// Sign-in and sign-out on the real Keycloak's own pages, as an operator does: XANA's sign-in button leads to Keycloak's
// sign-in page (the authorization code flow with PKCE), which returns to the screen the operator was on.
import { expect } from '@playwright/test'

/** Keycloak as this machine reaches it (the `auth` profile's port by default). */
export const KEYCLOAK = (process.env.XANA_E2E_KEYCLOAK_URL || 'http://localhost:8081').replace(/\/$/, '')

/** On XANA's sign-in screen: Sign in, then Keycloak's page with `who`'s password; `newPassword` for a first sign-in. */
export async function signInAtKeycloak(page, who, { newPassword } = {}) {
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('#username').fill(who.username)
  await page.locator('#password').fill(who.password)
  await page.locator('#kc-login').click()
  if (newPassword) {
    // Keycloak runs the required action: a new password, twice.
    await page.locator('#password-new').fill(newPassword)
    await page.locator('#password-confirm').fill(newPassword)
    await page.locator('input[type="submit"], button[type="submit"]').first().click()
  }
}

/** Opens `path`, signs in at Keycloak and waits for XANA's header. */
export async function signIn(page, who, path = '/system') {
  await page.goto(path)
  await signInAtKeycloak(page, who)
  await expect(page.getByRole('button', { name: /account and factory details/ })).toBeVisible()
}

/** Signs out: Keycloak's session ends too, and XANA's sign-in screen says so. */
export async function signOut(page) {
  await page.getByRole('button', { name: /account and factory details/ }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await expect(page.getByText('You signed out.')).toBeVisible()
}

/** Keycloak's answer to `who`'s password, asked directly (the development realm's scorpio client): the status. */
export async function passwordStatus(playwright, who) {
  const api = await playwright.request.newContext()
  try {
    const answer = await api.post(`${KEYCLOAK}/realms/iff/protocol/openid-connect/token`, {
      form: { grant_type: 'password', client_id: 'scorpio', username: who.username, password: who.password },
    })
    return answer.status()
  } finally {
    await api.dispose()
  }
}
