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

/** How the Users area names role sets, their roles and the actions on record. */

/** A role as the identity provider holds it: `Factory-Admin on scorpio`, or `realm role kms-admin`. */
export const roleText = ({ role, client, label }) => label ?? (client ? `${role} on ${client}` : `realm role ${role}`)

/** What a role set consists of, e.g. `Factory-Admin on scorpio, Factory-Admin on fuseki`. */
export const setRolesText = (set) => set.roles.map(roleText).join(', ')

/** A role set's name from its identifier; an identifier the list does not know is shown as it is. */
export const setName = (roleSets, id) => roleSets.find((s) => s.id === id || s.name === id)?.name ?? id

/** Role sets by name in the list's order, or `none`. */
export function setsText(roleSets, ids) {
  if (!ids?.length) return 'none'
  const order = (id) => {
    const index = roleSets.findIndex((s) => s.id === id || s.name === id)
    return index < 0 ? roleSets.length : index
  }
  return [...ids].sort((a, b) => order(a) - order(b)).map((id) => setName(roleSets, id)).join(', ')
}

/** The identifiers of the role sets a user holds completely. */
export const heldSets = (user) => user.roleSets.filter((s) => s.status === 'held').map((s) => s.set)

/** The roles of a set the user has only through a group or another role, which XANA can't take away. */
export const inheritedText = ({ inherited }) => `through a group or another role: ${inherited.join(', ')}`

export const ACTION_LABELS = {
  create: 'Created', roles: 'Roles', disable: 'Disabled', enable: 'Enabled', reset_password: 'Password reset', delete: 'Deleted',
}
export const OUTCOME_LABELS = { succeeded: 'Succeeded', failed: 'Failed', refused: 'Refused' }

/** What an entry of the record did: `Roles: Factory-Reader → Factory-Reader, KMS deployer`, `Created with …`. */
export function actionText(roleSets, entry) {
  const label = ACTION_LABELS[entry.action] ?? entry.action
  if (entry.action === 'roles') return `${label}: ${setsText(roleSets, entry.setsBefore)} → ${setsText(roleSets, entry.setsAfter)}`
  if (entry.action === 'create' && entry.setsAfter) return `${label} with ${setsText(roleSets, entry.setsAfter)}`
  return label
}

/** `User management is not configured: <reason>`, whether or not the reason already says the first part. */
export function notConfiguredText(reason) {
  const text = String(reason ?? '').trim()
  if (/^user management is not configured/i.test(text)) return text
  if (!text) return 'User management is not configured.'
  return `User management is not configured: ${text.charAt(0).toLowerCase()}${text.slice(1)}${/[.!]$/.test(text) ? '' : '.'}`
}

export const fullName = (user) => [user.firstName, user.lastName].filter(Boolean).join(' ')

/** Who may manage users, from the session's `manageUsersRole` (`realm role Tenant-Admin`, or just the role's name). */
export function noRightText(role) {
  const name = String(role ?? '').trim() || 'Tenant-Admin'
  return `Only an operator with the ${/^realm role /i.test(name) ? name : `realm role ${name}`} can manage users.`
}
