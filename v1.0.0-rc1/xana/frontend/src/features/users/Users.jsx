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
import { useEffect, useId, useRef, useState } from 'react'
import { useSession } from '../../app/session'
import { users as usersApi, USERS_PAGE_SIZE } from '../../data'
import { useData } from '../../data/useData'
import { Button, Card, DataView, StatusBadge } from '../../ui/components'
import { formatTime } from '../../ui/format'
import { actionText, fullName, inheritedText, noRightText, notConfiguredText, OUTCOME_LABELS, setName, setRolesText } from './roleSets'
import { DeleteUserDialog, NewUserDialog, ResetPasswordDialog, RolesDialog } from './UserDialogs'
import './users.css'

export const SEARCH_DELAY_MS = 300

/**
 * Users area: a tenant superuser lists and searches the realm's users, creates them and hands over their first
 * password, chooses their role sets, disables, enables, resets and deletes them, and reads the record. Others see
 * which role may; the backend decides either way.
 */
export default function Users() {
  const context = useSession()
  const session = context?.authEnabled && context.session?.valid ? context.session : null
  const may = Boolean(session?.mayManageUsers)
  return (
    <section className="page users" aria-labelledby="page-title">
      <div className="page__header">
        <h1 id="page-title">Users</h1>
      </div>
      {may ? <UserManagement /> : (
        <Card>
          <p role="status">{noRightText(context?.session?.manageUsersRole)}</p>
        </Card>
      )}
    </section>
  )
}

function UserManagement() {
  const [typed, setTyped] = useState('')
  const [search, setSearch] = useState('')
  const [first, setFirst] = useState(0)
  const [round, setRound] = useState(0)
  const [dialog, setDialog] = useState(null)
  const searchId = useId()

  // A changed search applies once typing pauses, from the first page. The pause also ran out
  // when the area opened, and then took a page chosen meanwhile back to the first (#213).
  const applied = useRef('')
  // `force`: Enter applies the search also when it is unchanged, and goes back to the first page.
  const applySearch = (text, { force = false } = {}) => {
    if (text === applied.current && !force) return
    applied.current = text
    setSearch(text)
    setFirst(0)
  }
  useEffect(() => {
    const id = setTimeout(() => applySearch(typed.trim()), SEARCH_DELAY_MS)
    return () => clearTimeout(id)
  }, [typed])

  const result = useData('users', 'listUsers', [{ search, first, max: USERS_PAGE_SIZE }], { refreshKey: round })
  // After a change, the list and the record are read again; after a failure, the list stays as the backend gave it.
  const changed = () => setRound((r) => r + 1)
  const close = () => setDialog(null)
  const configured = result.data?.configured
  const roleSets = result.data?.roleSets ?? []

  return (
    <>
      <Card
        title="Users of this factory"
        className="users__list"
        actions={configured && <Button variant="primary" onClick={() => setDialog({ kind: 'new' })}>New user…</Button>}
      >
        <DataView result={result} errorTitle="Could not load the users" loadingLabel="Loading users…">
          {(answer) => (answer.configured ? (
            <div className="stack">
              <form className="form-row" role="search" aria-label="Users" onSubmit={(e) => { e.preventDefault(); applySearch(typed.trim(), { force: true }) }}>
                <div className="field">
                  <label className="field__label" htmlFor={searchId}>Search users</label>
                  <input id={searchId} type="search" value={typed} autoComplete="off" placeholder="Username, name or e-mail" onChange={(e) => setTyped(e.target.value)} />
                </div>
              </form>
              <UserTable answer={answer} onDialog={setDialog} onChanged={changed} />
              <Paging answer={answer} onPage={setFirst} />
              <RoleSetLegend roleSets={answer.roleSets} />
            </div>
          ) : (
            <p role="status">{notConfiguredText(answer.reason)}</p>
          ))}
        </DataView>
      </Card>
      {configured && <UserActions roleSets={roleSets} round={round} />}
      {dialog?.kind === 'new' && <NewUserDialog roleSets={roleSets} onClose={close} onCreated={changed} />}
      {dialog?.kind === 'roles' && <RolesDialog user={dialog.user} roleSets={roleSets} onClose={close} onChanged={changed} />}
      {dialog?.kind === 'reset' && <ResetPasswordDialog user={dialog.user} onClose={close} onChanged={changed} />}
      {dialog?.kind === 'delete' && <DeleteUserDialog user={dialog.user} onClose={close} onChanged={changed} />}
    </>
  )
}

function UserTable({ answer, onDialog, onChanged }) {
  const [rowState, setRowState] = useState({})
  if (answer.users.length === 0) return <p className="muted">No user matches.</p>

  async function toggle(user) {
    setRowState((s) => ({ ...s, [user.id]: { busy: true } }))
    try {
      const { notice } = await (user.enabled ? usersApi.disableUser(user.id) : usersApi.enableUser(user.id))
      setRowState((s) => ({ ...s, [user.id]: { notice } }))
      onChanged()
    } catch (error) {
      setRowState((s) => ({ ...s, [user.id]: { error } }))
    }
  }

  return (
    <div className="table-wrap">
      <table className="table users__table">
        <caption className="visually-hidden">Users with their state and role sets</caption>
        <thead>
          <tr>
            <th scope="col">Username</th>
            <th scope="col">Name</th>
            <th scope="col">E-mail</th>
            <th scope="col">State</th>
            <th scope="col">Role sets</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {answer.users.map((user) => (
            <tr key={user.id} data-user={user.username}>
              <th scope="row">
                <span className="users__username">{user.username}</span>
                {user.tenantAdmin && <> <StatusBadge value="tenant_admin" label="Tenant superuser" tone="special" /></>}
              </th>
              <td>{fullName(user) || <span className="muted">—</span>}</td>
              <td>{user.email ?? <span className="muted">—</span>}</td>
              <td><UserState user={user} /></td>
              <td><UserSets user={user} roleSets={answer.roleSets} /></td>
              <td>
                {user.tenantAdmin
                  ? <span className="muted">Tenant superusers are managed by the installer.</span>
                  : user.readOnly
                    ? <span className="muted">Managed by the installer.</span>
                    : <UserControls user={user} state={rowState[user.id]} onDialog={onDialog} onToggle={() => toggle(user)} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function UserState({ user }) {
  return (
    <span className="users__state">
      {user.enabled
        ? <StatusBadge value="enabled" label="Enabled" tone="success" />
        : <StatusBadge value="disabled" label="Disabled" tone="warning" />}
      {user.passwordChangePending && <StatusBadge value="password_change_pending" label="Password change pending" tone="info" />}
    </span>
  )
}

/** The role sets a user holds, whole or partially (naming what is missing); described with their roles. */
function UserSets({ user, roleSets }) {
  const shown = user.roleSets.filter((s) => s.status !== 'none' || s.inherited.length > 0)
  if (shown.length === 0) return <span className="muted">No role sets</span>
  return (
    <ul className="plain-list users__sets">
      {shown.map((s) => {
        const set = roleSets.find((r) => r.id === s.set)
        const name = setName(roleSets, s.set)
        return (
          <li key={s.set} title={set ? setRolesText(set) : undefined}>
            {name}
            {s.status === 'partial' && (
              <>
                {' '}<span className="users__partial">(partial)</span>
                <span className="muted users__missing"> missing: {s.missing.join(', ')}</span>
              </>
            )}
            {s.inherited.length > 0 && <span className="muted users__missing"> {inheritedText(s)}</span>}
          </li>
        )
      })}
    </ul>
  )
}

function UserControls({ user, state, onDialog, onToggle }) {
  const who = <span className="visually-hidden"> ({user.username})</span>
  const busy = Boolean(state?.busy)
  return (
    <div className="stack users__controls">
      <div className="row users__buttons">
        <Button size="sm" onClick={() => onDialog({ kind: 'roles', user })} disabled={busy}>Roles…{who}</Button>
        <Button size="sm" onClick={onToggle} disabled={busy}>{user.enabled ? 'Disable' : 'Enable'}{who}</Button>
        <Button size="sm" onClick={() => onDialog({ kind: 'reset', user })} disabled={busy}>Reset password…{who}</Button>
        <Button size="sm" variant="danger" onClick={() => onDialog({ kind: 'delete', user })} disabled={busy}>Delete…{who}</Button>
      </div>
      {state?.notice && <p role="status">{state.notice}</p>}
      {state?.error && <p className="form-error" role="alert">Not {user.enabled ? 'disabled' : 'enabled'}: {state.error.message}</p>}
    </div>
  )
}

function Paging({ answer, onPage }) {
  const { first, max, total, more, users } = answer
  if (first === 0 && !more) return <p className="muted">{total} {total === 1 ? 'user' : 'users'}</p>
  return (
    <nav className="row users__paging" aria-label="Pages of users">
      <span className="muted">Users {first + 1}–{first + users.length} of {total}</span>
      <Button size="sm" disabled={first === 0} onClick={() => onPage(Math.max(0, first - max))}>Previous page</Button>
      <Button size="sm" disabled={!more} onClick={() => onPage(first + max)}>Next page</Button>
    </nav>
  )
}

function RoleSetLegend({ roleSets }) {
  return (
    <section aria-label="Role sets" className="users__legend">
      <h3 className="details__title">Role sets</h3>
      <dl className="details">
        {roleSets.map((set) => <div key={set.id} className="users__legend-entry"><dt>{set.name}</dt><dd>{setRolesText(set)}</dd></div>)}
      </dl>
    </section>
  )
}

/** The record: the latest user management actions, newest first. */
function UserActions({ roleSets, round }) {
  const result = useData('users', 'listUserActions', [], { refreshKey: round })
  return (
    <Card title="Record of user management" className="users__record" actions={<Button onClick={result.refresh}>Refresh</Button>}>
      <DataView result={result} errorTitle="Could not load the record">
        {({ actions, detail }) => (
          <div className="stack">
            {detail && <p className="muted" role="status">{detail}</p>}
            {actions.length === 0 && !detail && <p className="muted">No users were managed in XANA yet.</p>}
            {actions.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <caption className="visually-hidden">User management, newest first</caption>
                  <thead>
                    <tr>
                      <th scope="col">When</th>
                      <th scope="col">Who</th>
                      <th scope="col">User</th>
                      <th scope="col">Action</th>
                      <th scope="col">Outcome</th>
                    </tr>
                  </thead>
                  <tbody>
                    {actions.map((a, i) => (
                      <tr key={`${a.at}-${i}`} data-action={a.action}>
                        <td><time dateTime={a.at}>{formatTime(a.at)}</time></td>
                        <td>{a.operatorUsername ?? <span className="muted">not signed in</span>}</td>
                        <td>{a.targetUsername ?? <span className="muted">—</span>}</td>
                        <td>{actionText(roleSets, a)}</td>
                        <td>
                          {OUTCOME_LABELS[a.outcome] ?? a.outcome}
                          {a.message && <div className="muted">{a.message}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </DataView>
    </Card>
  )
}
