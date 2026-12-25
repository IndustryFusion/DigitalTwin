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

import { useState } from 'react'
import { sourceInfo } from '../data'
import { Button } from '../ui/components'
import { ProductMark, Wordmark } from './Brand'

/** Why a sign-in at the identity provider failed, by the kind the backend's return names (`?signin_error=`). */
export const SIGN_IN_ERRORS = {
  denied: 'The identity provider did not sign you in. Sign in again, or ask your administrator for access.',
  state: 'The sign-in took too long or was started in another window. Sign in again.',
  unavailable: 'The identity provider could not be reached. Try again in a moment.',
  busy: 'XANA is at its limit of signed-in sessions. Try again later, or ask your administrator.',
  failed: 'The sign-in could not be completed. Sign in again; if it keeps failing, ask your administrator.',
}
export const SIGNED_OUT = 'You signed out.'

/** The message for a failed sign-in: by its kind, and an unknown kind as a failed sign-in. */
export function signInErrorMessage(kind) {
  return Object.hasOwn(SIGN_IN_ERRORS, kind) ? SIGN_IN_ERRORS[kind] : SIGN_IN_ERRORS.failed
}

/** "8 hours", "1 hour", "30 minutes", "45 seconds": a session limit as operators read it. */
function duration(seconds) {
  for (const [unit, size] of [['hour', 3600], ['minute', 60], ['second', 1]]) {
    if (seconds % size === 0) {
      const count = seconds / size
      return `${count} ${unit}${count === 1 ? '' : 's'}`
    }
  }
  return `${seconds} seconds`
}

/**
 * Why the operator has to sign in again, when the backend ended their session by one of its limits
 * (`{ reason: 'session_idle' | 'session_expired', afterS }`); null otherwise.
 */
export function sessionEndedNotice(ended) {
  const afterS = Number(ended?.afterS)
  if (!Number.isInteger(afterS) || afterS <= 0) return null
  if (ended.reason === 'session_idle') return `Your session ended after ${duration(afterS)} without activity. Sign in again.`
  if (ended.reason === 'session_expired') return `Your session ended ${duration(afterS)} after you signed in. Sign in again.`
  return null
}

/**
 * The sign-in screen: one button that takes the operator to the identity provider's page, which asks for the
 * password (and a new one at the first sign-in) and returns to XANA. `error`: why the last sign-in failed (a kind of
 * SIGN_IN_ERRORS); `notice`: why the operator is here (the session ended, or they signed out).
 */
export default function SignInScreen({ provider, onSignIn, notice = null, error = null }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(null)
  const message = failed ?? (error ? signInErrorMessage(error) : null)

  async function start() {
    setBusy(true)
    setFailed(null)
    try {
      await onSignIn()
    } catch {
      setFailed(SIGN_IN_ERRORS.unavailable)
      setBusy(false)
    }
  }

  return (
    <main className="center-screen">
      <section className="signin card" aria-labelledby="signin-title">
        <div className="signin__brand">
          <ProductMark size={48} />
          <div>
            <h1 id="signin-title" className="signin__title"><Wordmark height={22} /></h1>
            <p className="muted">Process Digital Twin</p>
          </div>
        </div>
        {provider && <p className="muted">Sign in with {provider}</p>}
        {notice && !message && <p className="signin__notice" role="status">{notice}</p>}
        {message && <p className="signin__error" role="alert">{message}</p>}
        <Button type="button" variant="primary" onClick={start} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
        {sourceInfo?.signInHint && <p className="muted signin__hint">{sourceInfo.signInHint}</p>}
      </section>
    </main>
  )
}
