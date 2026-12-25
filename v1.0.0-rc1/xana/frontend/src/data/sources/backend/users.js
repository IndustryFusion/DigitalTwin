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
import { request, seg } from './http'

/**
 * User management through the backend's `/api/users` routes (for a tenant superuser; the backend checks).
 *
 * The backend's field names are read here and nowhere else. These routes answer in camelCase (`firstName`,
 * `roleSets`, `temporaryPassword`) and take their request bodies in camelCase, so their answers are read as they
 * come (`raw`): a role set's identifier is a key of a user's `roleSets` and must stay as it is. The functions below
 * give the interface's shapes (see `SHAPES.users` in interface.js).
 */

const AREA = 'users'
const RAW = { raw: true }
const list = (value) => (Array.isArray(value) ? value : [])

/** A role of a role set: a client role, or a realm role (`client` null), with how it reads. */
const roleRef = ({ client, role, label }) => ({ role, client, label })

/** A user's role sets, which the backend keys by set id, as a list in the backend's order. */
const userSets = (sets) => Object.entries(sets ?? {}).map(([set, { state, missing, inherited }]) => ({ set, status: state, missing: list(missing), inherited: list(inherited) }))

/** A user as the backend answers it: its role sets held, partial (with the labels of the missing roles) or none. */
export function userFromBackend(u) {
  return {
    id: u.id,
    username: u.username,
    firstName: u.firstName ?? null,
    lastName: u.lastName ?? null,
    email: u.email ?? null,
    enabled: u.enabled,
    passwordChangePending: u.passwordChangePending,
    tenantAdmin: u.tenantAdmin,
    // Not to be changed in XANA: a tenant superuser, a realm administrator or the caller. Older answers lack it.
    readOnly: Boolean(u.readOnly ?? u.tenantAdmin),
    roleSets: userSets(u.roleSets),
  }
}

/** The list; off (`configured: false`), the backend still names the role sets and says why in `reason`. */
export function usersFromBackend(answer) {
  return {
    configured: answer.configured,
    reason: answer.reason ?? null,
    roleSets: list(answer.roleSets).map((s) => ({ id: s.id, name: s.name, roles: list(s.roles).map(roleRef) })),
    users: list(answer.users).map(userFromBackend),
    total: answer.total,
    more: answer.more,
    first: answer.first,
    max: answer.max,
  }
}

/** An entry of the record; the backend sends every field, `null` where it has nothing. */
export function actionFromBackend(a) {
  return {
    at: a.at,
    operatorId: a.operatorId,
    operatorUsername: a.operatorUsername,
    targetId: a.targetId,
    targetUsername: a.targetUsername,
    action: a.action,
    setsBefore: a.setsBefore,
    setsAfter: a.setsAfter,
    outcome: a.outcome,
    message: a.message,
  }
}

/** A changed user, and what the superuser must know though the change stands (`notice`, or null). */
const changedFromBackend = (answer) => ({ user: userFromBackend(answer.user), notice: answer.notice ?? null })

const changed = async (path) => changedFromBackend(await request(AREA, 'POST', path, RAW))

export const users = {
  listUsers: async ({ search, first, max } = {}) =>
    usersFromBackend(await request(AREA, 'GET', '/api/users', { params: { search, first, max }, ...RAW })),
  // The temporary password is in this answer only.
  createUser: async ({ username, firstName, lastName, email, roleSets = [] } = {}) => {
    const { user, temporaryPassword } = await request(AREA, 'POST', '/api/users', {
      body: { username, firstName, lastName, email, roleSets }, ...RAW,
    })
    return { user: userFromBackend(user), temporaryPassword }
  },
  setUserRoles: async (id, roleSets = []) =>
    changedFromBackend(await request(AREA, 'PUT', `/api/users/${seg(id)}/roles`, { body: { roleSets }, ...RAW })),
  disableUser: (id) => changed(`/api/users/${seg(id)}/disable`),
  enableUser: (id) => changed(`/api/users/${seg(id)}/enable`),
  resetUserPassword: async (id) => {
    const answer = await request(AREA, 'POST', `/api/users/${seg(id)}/reset-password`, RAW)
    return { ...changedFromBackend(answer), temporaryPassword: answer.temporaryPassword }
  },
  // The username typed by the superuser, which the backend compares with the user's.
  deleteUser: async (id, { confirm } = {}) => {
    await request(AREA, 'DELETE', `/api/users/${seg(id)}`, { body: { confirm } })
  },
  listUserActions: async () => {
    const { actions, detail } = await request(AREA, 'GET', '/api/users/actions', RAW)
    return { actions: list(actions).map(actionFromBackend), detail: detail ?? null }
  },
}
