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

// Signs a script in to XANA the way a browser does, since XANA has no password sign-in of its own: follow XANA's
// redirect to Keycloak's sign-in page, post its form, and hand Keycloak's return to XANA's return address
// (`/api/auth/callback`) at BACKEND, whatever host PUBLIC_URL names. Answers XANA's session cookie (`xana_session=…`),
// which the script sends with each request; it never prints it.

/** The cookies a response sets, as `name=value` by name. */
function cookiesOf(response) {
  const set = response.headers.getSetCookie?.() ?? []
  return Object.fromEntries(set.map((line) => line.split(';')[0]).map((pair) => [pair.split('=')[0], pair]))
}

const header = (jar) => Object.values(jar).join('; ')

function formAction(page, base) {
  const match = /<form[^>]*\baction="([^"]+)"/i.exec(page)
  if (!match) throw new Error("no form on Keycloak's sign-in page")
  return new URL(match[1].replaceAll('&amp;', '&'), base).href
}

/** Signs in as `username` with `password`; answers XANA's session cookie. */
export async function signIn(backend, { username, password }) {
  const start = await fetch(`${backend}/api/auth/login`, { redirect: 'manual' })
  if (start.status !== 302) throw new Error(`sign-in: XANA answered HTTP ${start.status}; is sign-in on?`)
  const xana = cookiesOf(start)

  // Keycloak's sign-in page, with its own cookies.
  const keycloak = {}
  let address = start.headers.get('location')
  let page
  for (let hops = 0; hops < 5; hops++) {
    page = await fetch(address, { redirect: 'manual', headers: { Cookie: header(keycloak) } })
    Object.assign(keycloak, cookiesOf(page))
    if (page.status < 300 || page.status >= 400) break
    address = new URL(page.headers.get('location'), address).href
  }
  const form = await page.text()
  const posted = await fetch(formAction(form, address), {
    method: 'POST',
    redirect: 'manual',
    headers: { Cookie: header(keycloak), 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ username, password }),
  })
  if (posted.status !== 302) throw new Error(`sign-in: Keycloak did not sign ${username} in (HTTP ${posted.status})`)

  // Keycloak's return, to XANA's return address at this backend. A redirect that stays at Keycloak is a required
  // action, such as setting a new password for a temporary one, which this script doesn't do.
  const back = new URL(posted.headers.get('location'), address)
  if (back.host === new URL(address).host) {
    throw new Error(`sign-in: Keycloak asks ${username} for an action first (e.g. a new password); sign in once in a browser`)
  }
  const returned = await fetch(`${backend}/api/auth/callback${back.search}`, { redirect: 'manual', headers: { Cookie: header(xana) } })
  const session = cookiesOf(returned).xana_session
  const where = returned.headers.get('location') ?? ''
  if (!session) throw new Error(`sign-in: XANA did not sign ${username} in (${where.includes('signin_error') ? where : `HTTP ${returned.status}`})`)
  return session
}
