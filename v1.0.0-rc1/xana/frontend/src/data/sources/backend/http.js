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
 * HTTP access to the backend: base path, JSON, key mapping and error mapping.
 * Every failure becomes a DataError of the calling area.
 */
import { DataError } from '../../errors'
import { fromBackend } from './map'

export const TIMEOUT_MS = 15_000

/** Path prefix of the backend (`VITE_BACKEND_BASE`); empty for the same origin, e.g. through the dev proxy. */
export const basePath = () => (import.meta.env.VITE_BACKEND_BASE ?? '').replace(/\/$/, '')

const KIND_BY_STATUS = { 401: 'unauthorized', 403: 'unauthorized', 404: 'not_found', 409: 'conflict', 422: 'invalid' }
/** The backend's kinds that the interface knows by another name: a change without the request header is a refusal. */
const KIND_BY_BACKEND_KIND = { forbidden: 'unauthorized' }

/** The header every change carries: a page of another origin cannot send it without a CORS preflight. */
export const REQUEST_HEADER = 'X-XANA-Request'
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])
/** Routes that answer 401 for a reason other than a missing session, such as wrong credentials at sign-in. */
const SESSION_ROUTES = '/api/auth/'

const sessionRefusedListeners = new Set()

/**
 * Calls `listener` whenever the backend refuses a request or a stream because it needs a session, i.e. a 401 from a
 * route other than sign-in and its status, or a stream closed with `NO_SESSION_CLOSE`. A missing role is a 403, which
 * the request's own caller shows where it was made; a 401 from a service behind the backend may still arrive, so a
 * listener checks the session before it acts. A 401 for a session that a limit ended passes the backend's
 * details, `{ reason: 'session_idle' | 'session_expired', afterS }`, to the listener. Returns the function that stops
 * listening.
 */
export function onSessionRefused(listener) {
  sessionRefusedListeners.add(listener)
  return () => sessionRefusedListeners.delete(listener)
}

/** Tells whoever listens that a request or a stream was refused for want of a session, and why, if the backend said. */
export function sessionRefused(details) {
  sessionRefusedListeners.forEach((listener) => listener(details))
}

/** Close code of a stream whose session is missing or ended. */
export const NO_SESSION_CLOSE = 4401

/** The error kind and message of a refused request: the backend's own, or one derived from the status. */
async function refusal(area, response) {
  let body = null
  try {
    body = await response.json()
  } catch {
    // Not JSON: fall back to the status.
  }
  const error = body?.error
  if (error?.kind && error?.message) return new DataError(area, KIND_BY_BACKEND_KIND[error.kind] ?? error.kind, error.message, error.details)
  const kind = KIND_BY_STATUS[response.status] ?? 'unavailable'
  return new DataError(area, kind, `The backend answered HTTP ${response.status}.`)
}

/** `scanned=5000, total=5300` from the header of a list that stopped early, as numbers. */
function limitOf(header) {
  if (!header) return null
  return Object.fromEntries(header.split(',').map((part) => part.trim().split('=')).map(([k, v]) => [k, Number(v)]))
}

/** The query string; an array value is repeated, one parameter per element. */
function query(params = {}) {
  const entries = Object.entries(params)
    .flatMap(([k, v]) => (Array.isArray(v) ? v.map((x) => [k, x]) : [[k, v]]))
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
  return entries.length ? `?${new URLSearchParams(entries).toString()}` : ''
}

/**
 * Calls the backend and resolves with the mapped JSON result (undefined for an empty answer).
 *   request('runs', 'POST', '/api/agent/run', { body: { machine_id, issue } })
 * With `raw`, keys stay as they are: attribute names are data, and `max_temp` must stay `max_temp`.
 * `timeoutMs` is for what is slower than other requests by nature, such as sending through the dataspace.
 */
export async function request(area, method, path, { params, body, raw = false, timeoutMs = TIMEOUT_MS } = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  let response
  try {
    response = await fetch(`${basePath()}${path}${query(params)}`, {
      method,
      headers: {
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(SAFE_METHODS.has(method) ? {} : { [REQUEST_HEADER]: '1' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      // The session cookie: the UI and the backend share the origin, through the UI's proxy or the dev server's.
      credentials: 'same-origin',
      signal: controller.signal,
    })
  } catch (err) {
    const message = err?.name === 'AbortError'
      ? `The backend did not answer within ${timeoutMs / 1000} s.`
      : 'The backend cannot be reached.'
    // No answer at all, as opposed to an answer that is a failure: callers may tell the two apart.
    throw new DataError(area, 'unavailable', message, { noAnswer: true })
  } finally {
    clearTimeout(timer)
  }
  if (!response.ok) {
    const error = await refusal(area, response)
    if (response.status === 401 && !path.startsWith(SESSION_ROUTES)) sessionRefused(error.details ? fromBackend(error.details) : undefined)
    throw error
  }
  if (response.status === 204) return undefined
  const text = await response.text()
  if (!text) return undefined
  const result = raw ? JSON.parse(text) : fromBackend(JSON.parse(text))
  const limited = limitOf(response.headers?.get('X-Results-Limited'))
  if (limited && Array.isArray(result)) result.limited = limited
  const total = response.headers?.get('X-Total-Count')
  if (total != null && total !== '' && Array.isArray(result) && Number.isInteger(Number(total))) {
    // Not enumerable, so that the list still compares as the entities it holds.
    Object.defineProperty(result, 'total', { value: Number(total), enumerable: false })
  }
  return result
}

/** A path segment from an identifier. */
export const seg = (id) => encodeURIComponent(String(id))
