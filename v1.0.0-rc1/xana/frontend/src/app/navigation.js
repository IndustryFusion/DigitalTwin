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

/**
 * Leaving the page for the identity provider's (sign-in and sign-out), and what the page keeps across that trip.
 * One object, so that tests can watch the navigation that a test browser cannot make.
 */
export const navigation = {
  /** Loads another page in this tab, as a link would. */
  assign: (url) => window.location.assign(url),
  /**
   * Loads another page in place of this one, without a history entry: for the identity provider's end-session
   * address, which holds the ID token, so that going back doesn't open it again.
   */
  replace: (url) => window.location.replace(url),
}

/** The query parameter by which the backend tells why a sign-in at the identity provider failed. */
export const SIGN_IN_ERROR_PARAM = 'signin_error'
const SIGNED_OUT_KEY = 'xana.signedOut'

/** The screen the operator is on: path, query and fragment, where the sign-in returns to. */
export function currentScreen() {
  const { pathname, search, hash } = window.location
  return `${pathname}${search}${hash}`
}

/** Why the sign-in at the identity provider failed, as the backend's return put it in the address; null if not. */
export function signInError() {
  return new URL(window.location.href).searchParams.get(SIGN_IN_ERROR_PARAM)
}

/**
 * Removes the reason of a failed sign-in from the address, without a reload or a new history entry, so that a reload
 * shows no message. Reading and removing are apart, as React may build a component twice (Strict Mode).
 */
export function forgetSignInError() {
  const url = new URL(window.location.href)
  if (!url.searchParams.has(SIGN_IN_ERROR_PARAM)) return
  url.searchParams.delete(SIGN_IN_ERROR_PARAM)
  window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
}

/** Notes that the operator signed out, for the screen after the identity provider's sign-out page. */
export function noteSignedOut() {
  try { window.sessionStorage.setItem(SIGNED_OUT_KEY, '1') } catch { /* storage off: no message then */ }
}

/** Whether the operator just signed out. */
export function signedOutBefore() {
  try { return window.sessionStorage.getItem(SIGNED_OUT_KEY) === '1' } catch { return false }
}

/** Forgets that the operator signed out, so that a reload shows no message. */
export function forgetSignedOut() {
  try { window.sessionStorage.removeItem(SIGNED_OUT_KEY) } catch { /* storage off: nothing noted */ }
}
