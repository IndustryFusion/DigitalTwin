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

// Records user management's answers (/api/users) and the live updates' health for the shape tests of the backend
// source (tests/data/backend-fixtures/), signed in as the local realm's tenant superuser. Run it against the local
// environment with sign-in and user management (backend/README.md):
//
//   KEYCLOAK_URL=http://keycloak:8080 KEYCLOAK_SERVICE_CLIENT_ID=xana-events \
//   KEYCLOAK_SERVICE_CLIENT_SECRET=local-development-only-secret KEYCLOAK_USER_ADMIN_CLIENT_ID=xana-user-admin \
//   KEYCLOAK_USER_ADMIN_CLIENT_SECRET=local-development-only-user-admin-secret LLM_PROVIDER=scripted \
//   docker compose -f backend/compose.yaml --profile auth --profile live up --build
//   node scripts/record-users-fixtures.mjs                 # BACKEND_URL, default http://localhost:8000
//
// Then once more against the same backend without KEYCLOAK_USER_ADMIN_CLIENT_*, for the answer of user management
// off: `RECORD_USERS_OFF=1 node scripts/record-users-fixtures.mjs`.
//
// It creates the user `recorded-<time>` and deletes it again. A temporary password is never written: the fixtures
// hold a placeholder instead, and so does no fixture hold the session cookie.
import { writeFileSync } from 'node:fs'
import { signIn } from './sign-in.mjs'

const BACKEND = (process.env.BACKEND_URL || 'http://localhost:8000').replace(/\/$/, '')
const OUT = new URL('../tests/data/backend-fixtures/', import.meta.url).pathname
const USER = { username: process.env.RECORD_USERNAME || 'tenant-admin', password: process.env.RECORD_PASSWORD || 'tenant-admin' }
const PLACEHOLDER = 'TEMPORARY-PASSWORD-PLACEHOLDER'
const NOTE = `Recorded with scripts/record-users-fixtures.mjs; the temporary password is replaced by ${PLACEHOLDER}.`
let cookie = ''

async function call(method, path, body) {
  const response = await fetch(`${BACKEND}${path}`, {
    method,
    headers: {
      ...(cookie ? { Cookie: cookie } : {}),
      ...(method === 'GET' ? {} : { 'X-XANA-Request': '1' }),
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const set = response.headers.get('set-cookie')
  if (set) cookie = set.split(';')[0]
  const text = await response.text()
  return { method, path, status: response.status, body: text ? JSON.parse(text) : null }
}

/** The answer without the temporary password, which is in the answer only. */
function withoutPassword(answer) {
  if (typeof answer.body?.temporaryPassword !== 'string') return answer
  return { note: NOTE, ...answer, body: { ...answer.body, temporaryPassword: PLACEHOLDER } }
}

function record(op, answer) {
  if (answer.status >= 400) throw new Error(`${op}: HTTP ${answer.status} ${JSON.stringify(answer.body)}`)
  const kept = withoutPassword(answer)
  writeFileSync(`${OUT}${op}.json`, `${JSON.stringify(kept, null, 2)}\n`)
  console.log(`${op}: HTTP ${answer.status}`)
  return answer.body
}

cookie = await signIn(BACKEND, USER)
try {
  if (process.env.RECORD_USERS_OFF) {
    record('users.listUsers.notConfigured', await call('GET', '/api/users'))
  } else {
    // Live updates run with the backend's own service account; wait until they have settled.
    let health
    for (let i = 0; i < 60; i++) {
      health = await call('GET', '/api/ngsi/subscription-health')
      if (!['connecting', 'waiting_for_identity'].includes(health.body?.state)) break
      await new Promise((resolve) => setTimeout(resolve, 1000))
    }
    record('entities.getLiveUpdateHealth', health)

    const username = `recorded-${Date.now().toString(36)}`
    const created = record('users.createUser', await call('POST', '/api/users', {
      username, firstName: 'Anna', lastName: 'Berg', email: `${username}@example.org`, roleSets: ['factory-reader'],
    }))
    const id = encodeURIComponent(created.user.id)
    record('users.listUsers', await call('GET', '/api/users?first=0&max=25'))
    record('users.setUserRoles', await call('PUT', `/api/users/${id}/roles`, { roleSets: ['factory-admin', 'kms-deployer'] }))
    record('users.disableUser', await call('POST', `/api/users/${id}/disable`))
    record('users.enableUser', await call('POST', `/api/users/${id}/enable`))
    record('users.resetUserPassword', await call('POST', `/api/users/${id}/reset-password`))
    record('users.deleteUser', await call('DELETE', `/api/users/${id}`, { confirm: username }))
    // The record is written after each answer: give the last row a moment.
    await new Promise((resolve) => setTimeout(resolve, 500))
    record('users.listUserActions', await call('GET', '/api/users/actions'))
  }
} finally {
  await call('POST', '/api/auth/logout')
}
console.log(`Fixtures written to ${OUT}`)
