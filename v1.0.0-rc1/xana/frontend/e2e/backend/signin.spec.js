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

// Sign-in against a real identity provider, on its own page. Needs a backend with sign-in on, so it runs only when
// asked: XANA_E2E_SIGNIN=1, with the local environment started with the `auth` profile and the backend's PUBLIC_URL
// the address of this UI (backend/README.md).
import { expect, test } from '@playwright/test'
import { KEYCLOAK, signInAtKeycloak, signOut } from './keycloak'

test.skip(!process.env.XANA_E2E_SIGNIN, 'Set XANA_E2E_SIGNIN=1 with a backend that has sign-in on')

test.describe.configure({ mode: 'serial' })

test('a wrong password stays on Keycloak\'s page with its message; XANA never sees the password', async ({ page }) => {
  await page.goto('/system')
  await expect(page.getByLabel('Password')).toHaveCount(0)
  await signInAtKeycloak(page, { username: 'operator', password: 'wrong' })
  expect(page.url().startsWith(KEYCLOAK)).toBe(true)
  await expect(page.getByText('Invalid username or password.')).toBeVisible()
})

test('sign in opens the requested screen with the user, token time and factory; sign out ends both sessions', async ({ page }) => {
  await page.goto('/system#access')
  await expect(page.getByText('Sign in with Keycloak')).toBeVisible()
  await expect(page.getByText(/Mock data:/)).toHaveCount(0)
  await signInAtKeycloak(page, { username: 'operator', password: 'operator' })
  await expect(page).toHaveURL(/\/system#access$/)
  const session = page.getByRole('region', { name: 'Session' })
  await expect(session.getByText('Sample Operator')).toBeVisible()
  await expect(session.getByText('Active')).toBeVisible()
  await expect(session.getByTestId('token-countdown')).toHaveText(/[0-5]:\d\d left/)
  await page.reload()
  await expect(session.getByText('Active')).toBeVisible()
  await signOut(page)
  // Keycloak's session ended too: signing in again asks for the password.
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.locator('#password')).toBeVisible()
})

test('a sign-in refused at Keycloak, or started in another window, comes back with its message', async ({ page }) => {
  await page.goto('/api/auth/callback?state=forged&code=forged')
  await expect(page.getByRole('alert')).toHaveText('The sign-in took too long or was started in another window. Sign in again.')
  await expect(page).toHaveURL(/\/$/)
})
