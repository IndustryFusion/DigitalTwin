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

import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { onDataEvent, session as sessionApi, SESSION_REFUSED } from '../data'
import { ErrorState, LoadingState } from '../ui/components'
import SignInScreen, { sessionEndedNotice, SIGNED_OUT } from './SignInScreen'
import { endSessionState } from './lastPath'
import { currentScreen, forgetSignedOut, forgetSignInError, navigation, noteSignedOut, signedOutBefore, signInError as signInErrorOf } from './navigation'

export const SESSION_CHECK_MS = 60_000
/** How often to look for a backend that could not be reached when the UI loaded. */
export const BACKEND_CHECK_MS = 10_000

export const SessionContext = createContext(null)

/**
 * Shows the sign-in screen when authentication is enabled and there is no
 * valid session; otherwise renders the application. The session is re-checked
 * periodically, and at once when the backend refuses a request for want of a
 * session (after a restart, say). Signing in leaves for the identity provider's
 * page, which returns to the screen the operator was on; signing out leaves for
 * its sign-out page, which returns to XANA's start. A failed sign-in comes back
 * as `?signin_error=<kind>`, read once and removed from the address.
 */
export function SessionGate({ children, checkIntervalMs = SESSION_CHECK_MS }) {
  // `ended`: why the session ended by itself, `{ reason, afterS }`, which the sign-in screen tells.
  const [state, setState] = useState({ phase: 'loading', authConfig: null, session: null, error: null, ended: null })
  const [attempt, setAttempt] = useState(0)
  const [signOutError, setSignOutError] = useState(null)
  // Read when the page loads, then forgotten: why the sign-in at the identity provider failed, and whether the operator
  // signed out.
  const [signInError, setSignInError] = useState(signInErrorOf)
  const [signedOut, setSignedOut] = useState(signedOutBefore)
  useEffect(() => {
    forgetSignInError()
    forgetSignedOut()
  }, [])

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const authConfig = await sessionApi.getAuthConfig()
        const current = await sessionApi.getSession()
        if (cancelled) return
        const signedIn = !authConfig.enabled || current.valid
        setState({ phase: signedIn ? 'ready' : 'signin', authConfig, session: current, error: null, ended: current.ended ?? null })
      } catch (error) {
        if (!cancelled) setState({ phase: 'error', authConfig: null, session: null, error })
      }
    }
    load()
    return () => { cancelled = true }
  }, [attempt])

  // A session that ended (signed out or expired) takes what the areas kept for it along.
  useEffect(() => {
    if (state.phase === 'signin') endSessionState()
  }, [state.phase])

  const authEnabled = state.authConfig?.enabled ?? false
  const backendUnreachable = state.authConfig?.backendUnreachable ?? false

  useEffect(() => {
    if (state.phase !== 'ready' || !backendUnreachable || !checkIntervalMs) return undefined
    const id = setInterval(async () => {
      try {
        const authConfig = await sessionApi.getAuthConfig()
        if (!authConfig.backendUnreachable) setAttempt((a) => a + 1)
      } catch {
        // Still out of reach; check again later.
      }
    }, Math.min(checkIntervalMs, BACKEND_CHECK_MS))
    return () => clearInterval(id)
  }, [state.phase, backendUnreachable, checkIntervalMs])

  useEffect(() => {
    if (state.phase !== 'ready' || !authEnabled || !checkIntervalMs) return undefined
    const id = setInterval(async () => {
      try {
        const current = await sessionApi.getSession()
        setState((s) => ({ ...s, phase: current.valid ? s.phase : 'signin', session: current, ended: current.valid ? null : current.ended ?? null }))
      } catch {
        // A failed check is not proof of expiry; keep working and check again later.
      }
    }, checkIntervalMs)
    return () => clearInterval(id)
  }, [state.phase, authEnabled, checkIntervalMs])

  // A request refused with 401: the session may have ended (a missing role is a 403, shown where it happened). One
  // check at a time decides.
  const checking = useRef(false)
  useEffect(() => {
    if (state.phase !== 'ready' || !authEnabled) return undefined
    let active = true
    const stop = onDataEvent(SESSION_REFUSED, async (details) => {
      if (checking.current) return
      checking.current = true
      try {
        const current = await sessionApi.getSession()
        // The refusal cleared the cookie, so the status may no longer know why the session ended; the refusal did.
        const ended = current.ended ?? (details?.reason ? details : null)
        if (active && !current.valid) setState((s) => ({ ...s, phase: 'signin', session: current, ended }))
      } catch {
        // A failed check is not proof of expiry; the periodic check goes on.
      } finally {
        checking.current = false
      }
    })
    return () => { active = false; stop() }
  }, [state.phase, authEnabled])

  const signIn = useCallback(async () => {
    const result = await sessionApi.signIn({ returnTo: currentScreen() })
    if (result?.redirect) {
      navigation.assign(result.redirect) // the identity provider's page; it returns to this screen
      return
    }
    setSignInError(null)
    setSignedOut(false)
    setState((s) => ({ ...s, phase: 'ready', session: result?.session ?? null, ended: null }))
  }, [])

  const signOut = useCallback(async () => {
    setSignOutError(null)
    let result
    try {
      result = await sessionApi.signOut()
    } catch (error) {
      setSignOutError(error) // the session may still be active, so the sign-in screen would mislead
      return
    }
    if (result?.endSessionUrl) {
      noteSignedOut()
      // The identity provider ends its session too, then returns to XANA. The address holds the ID token: kept
      // nowhere (no state, no storage, no log) and replacing this history entry.
      navigation.replace(result.endSessionUrl)
      return
    }
    setSignInError(null)
    setSignedOut(true)
    setState((s) => ({ ...s, phase: 'signin', session: null, ended: null }))
  }, [])

  if (state.phase === 'loading') {
    return <main className="center-screen"><LoadingState label="Checking session…" /></main>
  }
  if (state.phase === 'error') {
    return (
      <main className="center-screen">
        <ErrorState title="Cannot check your session" error={state.error} onRetry={() => setAttempt((a) => a + 1)} />
      </main>
    )
  }
  if (state.phase === 'signin') {
    const notice = sessionEndedNotice(state.ended) ?? (signedOut ? SIGNED_OUT : null)
    return <SignInScreen provider={state.authConfig?.provider} onSignIn={signIn} notice={notice} error={signInError} />
  }

  return (
    <SessionContext.Provider value={{ session: state.session, authEnabled, backendUnreachable, signOut, signOutError, checkIntervalMs }}>
      {children}
    </SessionContext.Provider>
  )
}

export function useSession() {
  return useContext(SessionContext)
}

/**
 * Whether the signed-in operator may read the factory's data (Factory-Admin or Factory-Reader on the platform's
 * client) and change it (Factory-Admin), and, where not, why. Everyone may with sign-in off, or when the backend
 * does not tell.
 */
export function useDataAccess() {
  const context = useContext(SessionContext)
  const session = context?.authEnabled && context.session?.valid ? context.session : null
  const may = session?.mayReadData !== false
  const mayWrite = may && session?.mayWriteData !== false
  return {
    may,
    reason: may ? null : `You may not read the factory's data: that needs ${session.readRole ?? 'Factory-Admin or Factory-Reader'}.`,
    mayWrite,
    writeReason: mayWrite ? null : `You may not change the factory's data: that needs ${session.writeRole ?? 'Factory-Admin'}.`,
  }
}

/**
 * Whether the signed-in operator may read the machine manuals (Factory-Admin or Factory-Reader, or a tenant
 * superuser) and change them (Factory-Admin, or a tenant superuser), and, where not, why. Everyone may with sign-in
 * off, or when the backend does not tell. The backend checks it again on every request.
 */
export function useManualsAccess() {
  const context = useContext(SessionContext)
  const session = context?.authEnabled && context.session?.valid ? context.session : null
  const tenant = session?.mayManageUsers === true
  const may = tenant || session?.mayReadData !== false
  const mayChange = tenant || (may && session?.mayWriteData !== false)
  return {
    may,
    mayChange,
    reason: may ? null : 'You may not see the documents (RAG): that needs Factory-Admin or Factory-Reader, or the tenant superuser role.',
  }
}

/**
 * The props of a control that changes the factory's data: as given, or, for an operator who may not change it,
 * greyed out (aria-disabled, so its tooltip still shows) with the reason, doing nothing.
 */
export function changeProps(access, onClick) {
  if (access.mayWrite) return { onClick }
  return { onClick: undefined, 'aria-disabled': 'true', title: access.writeReason }
}
