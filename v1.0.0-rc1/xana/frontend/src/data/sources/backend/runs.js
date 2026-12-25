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

/** Run operations served by the backend (`/api/agent/…`), and the live run stream. */
import { DataError } from '../../errors'
import { basePath, NO_SESSION_CLOSE, request, seg, sessionRefused } from './http'
import { fromBackend, outboundFiles, toBackend } from './map'

const AREA = 'runs'
const path = (op, runId) => `/api/agent/${op}/${seg(runId)}`

/** A send through the dataspace may take the gateway's two minutes, and two sends follow one another. */
export const SEND_TIMEOUT_MS = 300_000

/** Delays before reconnecting a lost stream: 0.5 s, 1 s, 2 s, 4 s, then every 8 s. */
export const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000]
/** Close code the backend uses for an unknown or archived run. */
export const UNKNOWN_RUN = 4404

/** WebSocket URL for a backend path, on the page's host unless VITE_BACKEND_BASE names another origin. */
export function socketUrl(wsPath) {
  const base = basePath()
  if (/^https?:\/\//.test(base)) return `${base.replace(/^http/, 'ws')}${wsPath}`
  return `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${base}${wsPath}`
}

/**
 * Streams one run: `snapshot` first, then `step` and `status` events.
 * A lost connection is reported as `{ type: 'connection', state: 'reconnecting' }`
 * and reopened with increasing delays; the next snapshot replaces the screen's state.
 * An unknown or archived run, or a stream that never opened, ends with an `error` event.
 */
export function subscribeRun(runId, onEvent) {
  let socket = null
  let timer = null
  let ended = false
  let attempt = 0
  let live = false

  const end = (kind, message) => {
    if (ended) return
    ended = true
    clearTimeout(timer)
    socket?.close()
    onEvent({ type: 'error', error: new DataError(AREA, kind, message) })
  }

  const connect = () => {
    socket = new WebSocket(socketUrl(`/ws/run/${seg(runId)}`))
    socket.onmessage = (message) => {
      if (ended) return
      let event
      try {
        event = fromBackend(JSON.parse(message.data))
      } catch {
        return
      }
      if (event.type === 'snapshot') {
        live = true
        attempt = 0
        onEvent(event)
      } else if (event.type === 'step' || event.type === 'status') {
        onEvent(event)
      } else if (event.type === 'error') {
        end(event.error?.kind ?? 'unavailable', event.error?.message ?? 'The run stream failed.')
      }
      // Other types (keep-alive) only show that the connection is alive.
    }
    socket.onclose = (closeEvent) => {
      if (ended) return
      if (closeEvent.code === UNKNOWN_RUN) {
        end('not_found', `Run ${runId} is no longer active.`)
      } else if (closeEvent.code === NO_SESSION_CLOSE) {
        end('unauthorized', 'Sign in first: the run stream needs a valid session.')
        sessionRefused()
      } else if (!live) {
        end('unavailable', 'The live connection to the backend could not be opened.')
      } else {
        onEvent({ type: 'connection', state: 'reconnecting' })
        timer = setTimeout(connect, RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)])
        attempt += 1
      }
    }
  }

  connect()
  return () => {
    ended = true
    clearTimeout(timer)
    socket?.close()
  }
}

export const runs = {
  listActiveRuns: () => request(AREA, 'GET', '/api/agent/runs'),
  startRun: ({ machineId, issue } = {}) => request(AREA, 'POST', '/api/agent/run', { body: toBackend({ machineId, issue }) }),
  getRun: (runId) => request(AREA, 'GET', path('status', runId)),
  subscribeRun,
  clarify: (runId, { text = '', files = [] } = {}) =>
    request(AREA, 'POST', path('clarify', runId), { body: { text, files: outboundFiles(files) } }),
  confirmResolution: (runId, { confirmed, text = '', files = [] } = {}) =>
    request(AREA, 'POST', path('confirm-resolution', runId), { body: { confirmed: !!confirmed, text, files: outboundFiles(files) } }),
  getRelatedEntities: (runId) => request(AREA, 'GET', path('related-entities', runId), { timeoutMs: 60_000 }),
  escalationPreflight: (runId) => request(AREA, 'GET', path('escalate-preflight', runId), { timeoutMs: 60_000 }),
  escalate: (runId) => request(AREA, 'POST', path('escalate', runId), { timeoutMs: SEND_TIMEOUT_MS }),
  getOutboxStatus: (runId) => request(AREA, 'GET', path('outbox-status', runId)),
  sendConversationAct: async (runId, { act, outcome, text = '', inReplyTo, entities = [], confirmation } = {}) => {
    const body = { act, text, outcome: outcome ?? null, in_reply_to: inReplyTo ?? null, entities }
    if (confirmation) body.confirmation = { digest: confirmation.digest, carry_over: !!confirmation.carryOver }
    try {
      return await request(AREA, 'POST', path('conversation-act', runId), { timeoutMs: SEND_TIMEOUT_MS, body })
    } catch (err) {
      // A refusal of entity data carries what would go, or why it may not: in interface terms.
      if (err instanceof DataError && err.details) throw new DataError(AREA, err.kind, err.message, fromBackend(err.details))
      throw err
    }
  },
  askAgent: (runId, message) => request(AREA, 'POST', path('ask', runId), { timeoutMs: SEND_TIMEOUT_MS, body: { message } }),
  approveDataRequest: (runId, { approved, note = '', requestId } = {}) =>
    request(AREA, 'POST', path('approve-data-request', runId), { timeoutMs: SEND_TIMEOUT_MS, body: { approved: !!approved, note, request_id: requestId ?? null } }),
  replyToRecommendation: (runId, { action, message = '', recommendationId } = {}) =>
    request(AREA, 'POST', path('recommendation-reply', runId), { timeoutMs: SEND_TIMEOUT_MS, body: { action, message, recommendation_id: recommendationId ?? null } }),
  refreshConversationStatus: (runId) => request(AREA, 'POST', path('refresh-conversation', runId), { timeoutMs: 60_000 }),
  recordMachineBuilderClose: (runId, { outcome, reason = '' } = {}) =>
    request(AREA, 'POST', path('record-close', runId), { body: { outcome, reason } }),
  reopenRun: (runId) => request(AREA, 'POST', path('reopen', runId), { timeoutMs: SEND_TIMEOUT_MS }),
  stopRun: (runId, { reason } = {}) =>
    request(AREA, 'POST', path('stop', runId), { timeoutMs: SEND_TIMEOUT_MS, body: { reason: reason ?? null } }),
  archiveRun: async (runId) => {
    await request(AREA, 'POST', path('archive', runId))
  },
}
