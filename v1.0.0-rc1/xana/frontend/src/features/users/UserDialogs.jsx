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
import { useId, useRef, useState } from 'react'
import { users } from '../../data'
import { Button, Dialog } from '../../ui/components'
import { copyText } from '../../ui/clipboard'
import { heldSets, inheritedText, setName, setRolesText } from './roleSets'

/**
 * The dialogs of the Users area. Each is mounted only while open, so what it held, a temporary password above all,
 * is gone once it closes.
 */

/**
 * A temporary password, shown once, with Copy and the note that the user sets a new password at their first (after a
 * reset: next) sign-in, which the identity provider's sign-in page asks for.
 */
export function PasswordHandover({ username, password, when = 'first' }) {
  const [copied, setCopied] = useState(null)
  const id = useId()
  return (
    <div className="stack users__password">
      <p id={id}>Temporary password for <strong>{username}</strong>:</p>
      <div className="row">
        <code className="mono users__password-value" aria-labelledby={id} data-testid="temporary-password">{password}</code>
        <Button size="sm" onClick={async () => setCopied(await copyText(password))}>Copy</Button>
      </div>
      {copied === true && <p role="status" className="muted">Copied to the clipboard.</p>}
      {copied === false && <p role="alert" className="form-error">Could not copy: select the password and copy it by hand.</p>}
      <p>{username} signs in with this temporary password and sets a new password at their {when} sign-in.</p>
      <p>It is shown only now: once this dialog is closed, nobody can read it again.</p>
    </div>
  )
}

/** The role sets to choose from, each with the roles it consists of. */
function RoleSetChoice({ roleSets, chosen, onChange, partial = [], disabled }) {
  const legendId = useId()
  const toggle = (id) => onChange(chosen.includes(id) ? chosen.filter((s) => s !== id) : [...chosen, id])
  return (
    <fieldset className="plain-fieldset stack" aria-labelledby={legendId}>
      <legend id={legendId} className="field__label">Role sets</legend>
      {roleSets.map((set) => {
        const missing = partial.find((p) => p.set === set.id)?.missing
        return (
          <label key={set.id} className="row users__set-choice">
            <input type="checkbox" checked={chosen.includes(set.id)} onChange={() => toggle(set.id)} disabled={disabled} />
            <span>
              <strong>{set.name}</strong> <span className="muted">({setRolesText(set)})</span>
              {missing && <span className="muted"> — held partially, missing: {missing.join(', ')}</span>}
            </span>
          </label>
        )
      })}
    </fieldset>
  )
}

const FIELDS = [
  ['username', 'Username', 'username', 'text'],
  ['firstName', 'First name', 'first name', 'text'],
  ['lastName', 'Last name', 'last name', 'text'],
  ['email', 'E-mail', 'e-mail', 'email'],
]
const EMPTY = { username: '', firstName: '', lastName: '', email: '' }

/** *New user…*: username, names and e-mail (all required) and the role sets; then the temporary password, once. */
export function NewUserDialog({ roleSets, onClose, onCreated }) {
  const [values, setValues] = useState(EMPTY)
  const [chosen, setChosen] = useState([])
  const [problems, setProblems] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [created, setCreated] = useState(null)
  const formId = useId()
  const refs = useRef({})

  async function submit(e) {
    e.preventDefault()
    const missing = Object.fromEntries(FIELDS.filter(([key]) => !values[key].trim()).map(([key, , name]) => [key, `The ${name} is required.`]))
    setProblems(missing)
    setError(null)
    const first = FIELDS.find(([key]) => missing[key])
    if (first) {
      refs.current[first[0]]?.focus()
      return
    }
    setBusy(true)
    try {
      const answer = await users.createUser({
        username: values.username.trim(), firstName: values.firstName.trim(), lastName: values.lastName.trim(), email: values.email.trim(), roleSets: chosen,
      })
      setCreated({ username: answer.user?.username ?? values.username.trim(), password: answer.temporaryPassword })
      onCreated()
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }

  if (created) {
    return (
      <Dialog open title="User created" onClose={onClose} footer={<Button variant="primary" onClick={onClose}>Close</Button>}>
        <PasswordHandover username={created.username} password={created.password} />
      </Dialog>
    )
  }

  return (
    <Dialog
      open
      title="New user"
      busy={busy}
      onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" type="submit" form={formId} disabled={busy}>{busy ? 'Creating…' : 'Create user'}</Button>
        </>
      )}
    >
      <form id={formId} className="stack" onSubmit={submit} noValidate aria-label="New user">
        {FIELDS.map(([key, label, , type]) => {
          const inputId = `${formId}-${key}`
          return (
            <div className="field" key={key}>
              <label className="field__label" htmlFor={inputId}>{label} <span className="muted">(required)</span></label>
              <input
                id={inputId} ref={(el) => { refs.current[key] = el }} type={type} value={values[key]} autoComplete="off" required disabled={busy}
                aria-invalid={problems[key] ? 'true' : undefined} aria-describedby={problems[key] ? `${inputId}-problem` : undefined}
                onChange={(e) => {
                  setValues((v) => ({ ...v, [key]: e.target.value }))
                  setProblems((p) => ({ ...p, [key]: undefined }))
                }}
              />
              {problems[key] && <p id={`${inputId}-problem`} className="field__error">{problems[key]}</p>}
            </div>
          )
        })}
        <RoleSetChoice roleSets={roleSets} chosen={chosen} onChange={setChosen} disabled={busy} />
        <p className="muted">XANA creates a temporary password and shows it once; the user sets a new password at their first sign-in.</p>
        {error && <p className="form-error" role="alert">Not created: {error.message}</p>}
      </form>
    </Dialog>
  )
}

/** *Roles…*: the user's role sets, chosen and saved; roles outside the sets stay as they are. */
export function RolesDialog({ user, roleSets, onClose, onChanged }) {
  const [chosen, setChosen] = useState(() => heldSets(user))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const partial = user.roleSets.filter((s) => s.status === 'partial')
  const inherited = user.roleSets.filter((s) => s.inherited.length > 0)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      const answer = await users.setUserRoles(user.id, chosen)
      setBusy(false)
      onChanged()
      if (answer.notice) setNotice(answer.notice)
      else onClose()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (notice) {
    return (
      <Dialog open title={`Role sets of ${user.username} saved`} onClose={onClose} footer={<Button variant="primary" onClick={onClose}>Close</Button>}>
        <p role="status">{notice}</p>
      </Dialog>
    )
  }

  return (
    <Dialog
      open
      title={`Role sets of ${user.username}`}
      busy={busy}
      onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save role sets'}</Button>
        </>
      )}
    >
      <div className="stack">
        <RoleSetChoice roleSets={roleSets} chosen={chosen} onChange={setChosen} partial={partial} disabled={busy} />
        {partial.length > 0 && <p className="muted">A chosen set that is held partially gets its missing roles; one not chosen loses its roles.</p>}
        {inherited.map((s) => <p key={s.set}>{setName(roleSets, s.set)} {inheritedText(s)}. XANA can’t take this away: it is changed in Keycloak.</p>)}
        <p className="muted">Other roles the user holds are not changed. A role taken away stops working within minutes, when the user’s session gets its next token.</p>
        {error && <p className="form-error" role="alert">Not saved: {error.message}</p>}
      </div>
    </Dialog>
  )
}

/** *Reset password…*: asks, then shows the new temporary password once. */
export function ResetPasswordDialog({ user, onClose, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [handover, setHandover] = useState(null)

  async function reset() {
    setBusy(true)
    setError(null)
    try {
      const answer = await users.resetUserPassword(user.id)
      setHandover({ password: answer.temporaryPassword, notice: answer.notice })
      onChanged()
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }

  if (handover) {
    return (
      <Dialog open title="Password reset" onClose={onClose} footer={<Button variant="primary" onClick={onClose}>Close</Button>}>
        {handover.notice && <p role="status">{handover.notice}</p>}
        <PasswordHandover username={user.username} password={handover.password} when="next" />
      </Dialog>
    )
  }

  return (
    <Dialog
      open
      title={`Reset the password of ${user.username}?`}
      busy={busy}
      onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={reset} disabled={busy}>{busy ? 'Resetting…' : 'Reset password'}</Button>
        </>
      )}
    >
      <div className="stack">
        <p>{user.username} gets a new temporary password, the old one stops working, and their sessions end. They set a new password at their next sign-in.</p>
        {error && <p className="form-error" role="alert">Not reset: {error.message}</p>}
      </div>
    </Dialog>
  )
}

/** *Delete…*: deletes only once the username is typed. */
export function DeleteUserDialog({ user, onClose, onChanged }) {
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const inputId = useId()
  const confirmed = typed === user.username

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await users.deleteUser(user.id, { confirm: typed })
      setBusy(false)
      onChanged()
      onClose()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      title={`Delete ${user.username}?`}
      busy={busy}
      onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={remove} disabled={busy || !confirmed}>{busy ? 'Deleting…' : 'Delete'}</Button>
        </>
      )}
    >
      <div className="stack">
        <p>The user and their roles are deleted from the identity provider. This cannot be undone.</p>
        <div className="field">
          <label className="field__label" htmlFor={inputId}>Type the username <strong>{user.username}</strong> to confirm</label>
          <input id={inputId} value={typed} autoComplete="off" disabled={busy} onChange={(e) => setTyped(e.target.value)} />
        </div>
        {error && <p className="form-error" role="alert">Not deleted: {error.message}</p>}
      </div>
    </Dialog>
  )
}
