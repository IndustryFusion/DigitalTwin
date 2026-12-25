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
// Screenshots of the login theme xana (Keycloak/themes/theme/xana) against a
// running Keycloak, for a review of its look; not part of any build or test.
// The theme's pages are FreeMarker templates, so they render only in Keycloak.
//
// Needs Playwright with Chromium (`npm i -D playwright && npx playwright install
// chromium`, or any checkout that has it, via NODE_PATH). Each page is taken in
// the dark and the light colour scheme:
//
//   login            the sign-in form of an authorization request through the client
//   login-error      the same after a failed sign-in (of a user that does not exist)
//   update-password  the new-password page of a user with a temporary password
//                    (only with TEMP_USER and TEMP_PASSWORD; the password is not
//                    changed, the page is only shown)
//   error            the error page of an unconfigured redirect URI
//   logout-confirm   the sign-out confirmation
//
// Environment (defaults for the local platform):
//   KEYCLOAK_URL   http://keycloak.local/auth
//   REALM          iff
//   CLIENT_ID      xana-operator
//   REDIRECT_URI   http://xana.local/api/auth/callback (must be one of the client's)
//   TEMP_USER, TEMP_PASSWORD  a user with the required action UPDATE_PASSWORD
//   OUT            ./xana-theme-shots
//
// Example on k3d, with a throwaway user that has a temporary password:
//   NODE_PATH=<a node_modules with playwright> TEMP_USER=theme-shot TEMP_PASSWORD=... \
//     node Keycloak/xana-theme-screenshots.mjs

import { createHash, randomBytes } from 'node:crypto'
import { mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'

// resolved through NODE_PATH too, unlike a bare ESM import
const { chromium } = createRequire(join(process.cwd(), 'noop.js'))('playwright')

const env = (name, fallback) => process.env[name] || fallback
const KEYCLOAK_URL = env('KEYCLOAK_URL', 'http://keycloak.local/auth')
const REALM = env('REALM', 'iff')
const CLIENT_ID = env('CLIENT_ID', 'xana-operator')
const REDIRECT_URI = env('REDIRECT_URI', 'http://xana.local/api/auth/callback')
const OUT = env('OUT', 'xana-theme-shots')

const base64url = (buffer) => buffer.toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

function authUrl(redirectUri = REDIRECT_URI) {
  const verifier = base64url(randomBytes(32))
  const challenge = base64url(createHash('sha256').update(verifier).digest())
  const params = new URLSearchParams({
    client_id: CLIENT_ID, response_type: 'code', scope: 'openid', state: 'theme-shots',
    redirect_uri: redirectUri, code_challenge: challenge, code_challenge_method: 'S256',
  })
  return `${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?${params}`
}

async function shoot(page, name, scheme) {
  const file = join(OUT, `${name}-${scheme}.png`)
  await page.screenshot({ path: file, fullPage: true })
  const theme = await page.getAttribute('body', 'data-login-theme').catch(() => null)
  console.log(`${file}${theme === 'xana' ? '' : `  (not the theme xana: ${theme})`}`)
}

async function signIn(page, username, password) {
  await page.goto(authUrl())
  await page.fill('#username', username)
  await page.fill('#password', password)
  await page.click('#kc-login')
  await page.waitForLoadState()
}

mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch()
try {
  for (const scheme of ['dark', 'light']) {
    const context = () => browser.newContext({ colorScheme: scheme, viewport: { width: 1024, height: 720 } })

    let ctx = await context()
    let page = await ctx.newPage()
    await page.goto(authUrl())
    await shoot(page, 'login', scheme)
    // a user that does not exist, so that no real user collects failed sign-ins
    await signIn(page, 'theme-shots-no-such-user', 'a-wrong-password')
    await shoot(page, 'login-error', scheme)
    await ctx.close()

    if (process.env.TEMP_USER && process.env.TEMP_PASSWORD) {
      ctx = await context()
      page = await ctx.newPage()
      await signIn(page, process.env.TEMP_USER, process.env.TEMP_PASSWORD)
      await shoot(page, 'update-password', scheme)
      await ctx.close()
    }

    ctx = await context()
    page = await ctx.newPage()
    await page.goto(authUrl('http://unconfigured.invalid/callback'))
    await shoot(page, 'error', scheme)
    await page.goto(`${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/logout?client_id=${encodeURIComponent(CLIENT_ID)}`)
    await shoot(page, 'logout-confirm', scheme)
    await ctx.close()
  }
} finally {
  await browser.close()
}
