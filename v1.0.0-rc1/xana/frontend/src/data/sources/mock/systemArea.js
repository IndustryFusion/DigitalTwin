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

import { DataError } from '../../errors'
import { applyControls, currentControls } from './controls'

/** Mock implementation of the `system` area: dependency health and service settings. */

/** Service settings with their deployment values and the health check that uses each. */
export const SERVICE_SETTINGS = [
  { key: 'contextBroker', label: 'Context broker', value: 'http://context-broker.example.org:9090/ngsi-ld/v1', check: 'context-broker' },
  { key: 'timeseriesStore', label: 'Time-series store', value: 'https://timeseries.example.org:8443', check: 'timeseries' },
  { key: 'messageBroker', label: 'Message broker', value: 'mqtt://message-broker.example.org:1883', check: 'message-broker' },
  { key: 'alertManager', label: 'Alert manager', value: 'http://alert-manager.example.org:8080/api', check: 'alerts' },
]

export const URL_SCHEMES = ['http:', 'https:', 'ws:', 'wss:', 'mqtt:']

/** Why `value` is not an accepted service address, or null. */
export function addressProblem(value) {
  let url
  try {
    url = new URL(String(value ?? '').trim())
  } catch {
    return 'Not a valid URL.'
  }
  if (!URL_SCHEMES.includes(url.protocol)) return `Use one of ${URL_SCHEMES.map((s) => s.slice(0, -1)).join(', ')}.`
  if (!url.hostname) return 'The address has no host.'
  return null
}

/** Hosts under the reserved `.invalid` domain never answer, to demonstrate a failing dependency. */
const unreachable = (address) => {
  try { return new URL(address).hostname.endsWith('.invalid') } catch { return true }
}

const err = (kind, message) => new DataError('system', kind, message)
// As the backend has them built in.
const BUILT_IN_CONTEXTS = {
  'https://industryfusion.github.io/contexts/': 'IndustryFusion',
  'https://uri.etsi.org/ngsi-ld/': 'ETSI NGSI-LD',
  'https://schema.org/': 'schema.org',
  'https://smartdatamodels.org/context.jsonld': 'Smart Data Models',
  'https://raw.githubusercontent.com/smart-data-models/data-models/master/context.jsonld': 'Smart Data Models',
  'https://fiware.github.io/data-models/': 'FIWARE data models',
  'https://www.w3.org/ns/': 'W3C vocabularies',
  'https://www.w3.org/2018/credentials/v1': 'W3C Verifiable Credentials 1.1',
  'https://ref.gs1.org/voc/data/gs1Voc.jsonld': 'GS1 Web Vocabulary',
}
const CORE_CONTEXT = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context*.jsonld'
const CHANGE_ROLE = 'Factory-Admin on client scorpio'

/** As the backend: only a signed-in operator with the admin role may; with sign-in off, nobody. */
function mayChangeContexts(store) {
  const { authEnabled, sessionRevision, contextAdmin } = currentControls()
  const { session } = store.get()
  return authEnabled && session.signedIn && session.revision === sessionRevision && contextAdmin
}

function contextList(store, added) {
  return {
    contexts: [
      { url: CORE_CONTEXT, source: 'core', removable: false, label: 'NGSI-LD core' },
      ...Object.entries(BUILT_IN_CONTEXTS).map(([url, label]) => ({ url, source: 'built_in', removable: false, label })),
      ...added.map((url) => ({ url, source: 'added', removable: true, label: null })),
    ],
    editable: true,
    mayChange: mayChangeContexts(store),
    changeRole: CHANGE_ROLE,
    detail: null,
  }
}

/** As the backend: only an operator with the admin role may check, add or remove a context. */
function onlyAdmins(store) {
  if (!mayChangeContexts(store)) throw err('unauthorized', `Only an operator with ${CHANGE_ROLE} can change the allowed contexts.`)
}

/** What allowing a context risks, as the backend says: plain http, or an address inside the network. */
function contextRisks(url) {
  const risks = []
  if (/^http:\/\//i.test(url)) risks.push('It is plain http: anyone on the way can change what the broker gets.')
  if (/^https?:\/\/(localhost|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[^/.:]+(:|\/|$)|[^/]*\.(local|internal|svc)(:|\/|$))/i.test(url)) {
    risks.push('It is, or resolves to, an address inside the network: the broker would fetch from a service of the platform or the network around it.')
  }
  return risks
}

export function createSystemArea(store, { connectionState }) {
  // One added before, as on a platform where an operator allowed the factory's own contexts.
  const added = ['https://contexts.example.org/factory/']
  const withControls = (fn) => async (...args) => {
    await applyControls('system')
    return fn(...args)
  }

  function settings() {
    const overrides = store.get().settings
    return SERVICE_SETTINGS.map(({ key, label, value }) => ({
      key,
      label,
      value: overrides[key] ?? value,
      deploymentValue: value,
      changed: overrides[key] != null && overrides[key] !== value,
    }))
  }

  function check({ id, label, latencyMs }) {
    const { failure, gatewayReachable } = currentControls()
    const failed = (area) => (failure[area] ?? 'none') !== 'none'
    const setting = SERVICE_SETTINGS.find((s) => s.check === id)
    const address = setting ? settings().find((s) => s.key === setting.key).value : null
    const down = (detail) => ({ id, label, status: 'error', latencyMs: null, detail })
    if (address && unreachable(address)) return down(`No response from ${address}.`)
    if (id === 'context-broker' && failed('entities')) return down('Not reachable (simulated failure).')
    if (id === 'alerts' && failed('alerts')) return down('Not reachable (simulated failure).')
    if (id === 'manuals' && failed('knowledgeBase')) return down('Not reachable (simulated failure).')
    if (id === 'gateway') {
      if (failed('dataspace') || !gatewayReachable) return down('Not reachable (simulated failure).')
      if (connectionState() === 'not_configured') return { id, label, status: 'not_configured', latencyMs: null, detail: 'No dataspace is configured.' }
    }
    if (id === 'machine_events') return { id, label, status: 'ok', latencyMs, detail: 'Subscribed with the service identity (state active).' }
    return { id, label, status: 'ok', latencyMs, detail: address ? `Reached at ${address}` : null }
  }

  /** What the signed-in operator may do, as the backend reports it apart from the health. */
  function access(checks) {
    const { authEnabled, noReadRole, noWriteRole, accessRefused } = currentControls()
    const readRole = 'Factory-Admin or Factory-Reader on client scorpio'
    const writeRole = 'Factory-Admin on client scorpio'
    const entry = (id, label, status, detail) => ({ id, label, status, detail })
    const brokerDown = checks.find((c) => c.id === 'context-broker')?.status === 'error'
    const read = () => {
      if (authEnabled && noReadRole) return ['no_role', `No read access: that needs ${readRole}. The broker was not asked.`]
      if (brokerDown) return ['unknown', 'Not checked: the context broker is not available.']
      if (accessRefused) return ['refused', 'The broker refused the operator\'s token (HTTP 403) although the role allows reading: likely a misconfiguration.']
      return ['ok', 'The broker answers the operator\'s requests.']
    }
    const write = authEnabled && (noReadRole || noWriteRole)
      ? ['no_role', `No write access: that needs ${writeRole}.`]
      : ['ok', authEnabled ? `The operator has ${writeRole}.` : 'Sign-in is off: the broker decides.']
    const [readStatus, readDetail] = read()
    return [
      entry('broker_read', "Read the factory's data (context broker)", readStatus, readDetail),
      entry('broker_write', "Change the factory's data (context broker)", ...write),
      entry('mqtt_read', 'Live updates (MQTT broker)', readStatus, readStatus === 'ok' ? 'The MQTT broker accepts the operator for live updates.' : readDetail),
      // Machine events run on the service identity, never the operator's: they are in the health checks only.
    ]
  }

  return {
    getHealth: withControls(() => {
      const checks = store.get().health.map(check)
      const errors = checks.filter((c) => c.status === 'error').length
      return {
        // Only availability counts: the operator's access never makes the platform degraded.
        overall: errors === 0 ? 'ok' : errors === checks.length ? 'error' : 'degraded',
        checkedAt: new Date().toISOString(),
        checks,
        access: access(checks),
        models: [{
          name: 'llama3.1',
          role: 'agent',
          provider: 'Ollama',
          available: checks.find((c) => c.id === 'llm')?.status === 'ok',
        },
        // The RAG tool's models, configured apart from the agent's.
        ...[['bge-m3', 'rag_embedding'], ['gemma4', 'rag_vlm']].map(([name, role]) => ({
          name, role, provider: 'Ollama', available: checks.find((c) => c.id === 'manuals')?.status === 'ok',
        }))],
      }
    }),

    getServiceSettings: withControls(settings),

    // Allowed contexts, as the backend keeps them: core, built-in, deployment and those added here.
    listAllowedContexts: withControls(() => contextList(store, added)),
    checkContext: withControls((url = '') => {
      onlyAdmins(store)
      return { risks: contextRisks(url) }
    }),
    allowContext: withControls((url = '') => {
      onlyAdmins(store)
      const clean = String(url).trim()
      if (!/^https?:\/\/[^\s/@]+(\/\S*)?$/.test(clean)) throw err('invalid', 'Enter a complete http or https URL, for example https://…')
      if (contextList(store, added).contexts.some((c) => c.url === clean || (c.url.endsWith('/') && clean.startsWith(c.url)))) throw err('invalid', 'That context is allowed already.')
      added.push(clean)
      return contextList(store, added)
    }),
    removeAllowedContext: withControls((url = '') => {
      onlyAdmins(store)
      const at = added.indexOf(url)
      if (at < 0) throw err('not_found', 'That context isn\'t among the ones added here.')
      added.splice(at, 1)
      return contextList(store, added)
    }),

    saveServiceSettings: withControls((changes = {}) => {
      const problems = []
      for (const [key, value] of Object.entries(changes)) {
        const setting = SERVICE_SETTINGS.find((s) => s.key === key)
        if (!setting) problems.push(`${key} is not a service setting.`)
        else if (value != null && addressProblem(value)) problems.push(`${setting.label}: ${addressProblem(value)}`)
      }
      if (problems.length) throw new DataError('system', 'invalid', problems.join(' '))
      store.update((s) => {
        for (const [key, value] of Object.entries(changes)) {
          const deployment = SERVICE_SETTINGS.find((x) => x.key === key).value
          if (value == null || String(value).trim() === deployment) delete s.settings[key]
          else s.settings[key] = String(value).trim()
        }
        return s
      })
      return settings()
    }),
  }
}
