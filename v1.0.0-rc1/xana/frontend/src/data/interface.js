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
 * UI data interface: the operations screens may use, per area, and the
 * shapes of their results. Every data source implements this interface;
 * screens never depend on a particular source. Full documentation:
 * frontend/docs/data-interface.md.
 *
 * Conventions
 * - Every operation is async and resolves with its result or rejects with a
 *   DataError (see errors.js).
 * - Live data uses subscribe operations: `subscribeX(params, onEvent)`
 *   returns an `unsubscribe()` function. Reconnection and polling are the
 *   source's responsibility and invisible to screens.
 */

/** Interface areas and their operations. */
export const OPERATIONS = {
  session: ['getAuthConfig', 'getSession', 'signIn', 'signOut', 'getFactory'],
  runs: [
    'listActiveRuns', 'startRun', 'getRun', 'subscribeRun', 'clarify', 'confirmResolution',
    'escalationPreflight', 'getRelatedEntities', 'escalate', 'approveDataRequest', 'replyToRecommendation',
    'sendConversationAct', 'askAgent', 'getOutboxStatus', 'refreshConversationStatus',
    'recordMachineBuilderClose', 'reopenRun', 'stopRun', 'archiveRun',
  ],
  incidents: ['listIncidents', 'getIncident', 'reopenIncident'],
  entities: [
    'getStats', 'listTypes', 'listAttributes', 'queryEntities', 'getEntity', 'listReferrers', 'updateAttributes',
    'appendAttributes', 'deleteAttribute', 'deleteEntity', 'importEntities', 'fetchImportDocument',
    'deleteByTypes', 'countByTypes', 'listDeletions', 'getAttributeHistory', 'getAttributeStatus', 'listTypesAt', 'queryEntitiesAt', 'subscribeEntities',
    'getLiveUpdateHealth', 'getValueHints', 'getUnits', 'getPrefixes',
  ],
  alerts: ['listAlerts', 'countAlerts', 'getAlert', 'applyAlertAction', 'listEnvironments', 'listServices', 'getAlertSettings'],
  dataspace: [
    'getConnection', 'getConnectionConfig', 'connect', 'disconnect', 'listPeers', 'getPeerCapabilities', 'getAccessLevels',
    'listCapabilityRequests', 'decideCapabilityRequest', 'setCapabilityPolicy', 'resolveNames', 'resolveBuilders', 'resolveMachines',
  ],
  // The machine manuals of the operator's realm, which the agent searches during a round.
  knowledgeBase: ['listDocuments', 'uploadDocument', 'getIngestJob', 'updateDescription', 'deleteDocument', 'query'],
  system: ['getHealth', 'getServiceSettings', 'saveServiceSettings', 'listAllowedContexts', 'checkContext', 'allowContext', 'removeAllowedContext'],
  // Read-only: the Flink cluster and its jobs, a job's backpressure and exceptions, Kafka consumer lag.
  streaming: ['getFlinkOverview', 'getJobBackpressure', 'getJobExceptions', 'getKafkaLag'],
  // KMS packages: what the validation and the model hold, upload, deploy/undeploy through the platform's deployer,
  // and the history of every deploy, undeploy and import asked for.
  kms: ['getKmsState', 'uploadPackage', 'startAction', 'getAction', 'removePackage', 'listKmsHistory'],
  // The realm's users, for a tenant superuser: list, create, role sets, disable/enable, reset, delete, and the record.
  users: ['listUsers', 'createUser', 'setUserRoles', 'disableUser', 'enableUser', 'resetUserPassword', 'deleteUser', 'listUserActions'],
}

export const AREAS = Object.keys(OPERATIONS)

/** A peer's access here: more than its defaults (`elevated`), some refused (`restricted`), or defaults. */
export const ACCESS_LEVELS = ['standard', 'elevated', 'restricted']

/** Every run state the UI represents. */
export const RUN_STATES = [
  'running', 'awaiting_input', 'awaiting_confirmation', 'awaiting_machine_builder',
  'awaiting_operator_approval', 'awaiting_recommendation_review', 'mb_closed',
  'completed', 'failed', 'stopped',
]

/** Where a run came from: an operator, a machine event from the context broker, or an alert. */
export const RUN_SOURCES = ['operator', 'ngsi', 'alert']

/** Delivery states of messages the operator sent to the machine builder. */
export const DELIVERY_STATES = ['pending', 'delivered', 'failed']

/** Final run states an archived run (incident) can have. */
export const INCIDENT_OUTCOMES = ['completed', 'failed', 'stopped', 'mb_closed']

export const CONNECTION_STATES = ['connected', 'expired', 'disconnected', 'not_configured']

/** Alert statuses, and the actions `applyAlertAction` accepts. */
export const ALERT_STATUSES = ['open', 'ack', 'shelved', 'closed', 'expired', 'blackout', 'unknown']
export const ALERT_ACTIONS = ['ack', 'unack', 'shelve', 'unshelve', 'close', 'open']

/** Health of live entity updates (`not_configured`: sign-in is on and no service client is set), and per-entity results of an import. */
export const LIVE_UPDATE_STATES = ['ok', 'unavailable', 'not_configured']
export const IMPORT_RESULTS = ['created', 'updated', 'failed']
// `not_configured`: the installation has no such service set up -- neutral, never part of the overall health.
export const HEALTH_STATES = ['ok', 'degraded', 'error', 'unknown', 'not_configured']
// What the signed-in operator may do, apart from the platform's health: allowed, the role is missing, a role the
// broker refuses (likely a misconfiguration), nobody signed in, or not checked (the broker is down).
export const ACCESS_STATES = ['ok', 'no_role', 'refused', 'not_signed_in', 'unknown']
/** Health of stream processing: Core Services and the SHACL validation running, only Core Services, or not even that. */
export const STREAM_HEALTH = ['healthy', 'degraded', 'unhealthy']
/** Backpressure of a Flink vertex or job; `unknown` while Flink has no sample yet. */
export const BACKPRESSURE_LEVELS = ['ok', 'low', 'high', 'unknown']
/** Who reads a topic: a Kafka consumer group, or a Flink job's Kafka source. */
export const CONSUMER_KINDS = ['group', 'flink']
export const KAFKA_HEALTH = ['healthy', 'degraded']

/** The deployer's targets: the SHACL validation in Flink (deployed, undeployed), and the main model imported into
 * the Data Explorer (NGSI-LD; import only, nothing to undeploy). */
// `package`/`remove`: an uploaded package taken off the list (recorded by XANA itself, no deployer Job).
export const KMS_TARGETS = ['validation', 'model', 'package']
export const KMS_ACTIONS = ['deploy', 'undeploy', 'import', 'remove', 'verify']
// A package's verification against the deployer's SemForge SDK, checked once at upload.
export const KMS_VERIFICATION = ['verifying', 'verified', 'rejected', 'unverified', 'failed']
// A package's build for the deployer's current build key, made by the same Job (prepared at upload).
export const KMS_PREPARATION = ['preparing', 'ready', 'not_prepared', 'failed']
// An action's phase: a deploy is catching_up once the validation runs the new package, until its Job ends.
// What a deploy of a ready package does, known before any Job: from its build's validation fingerprint.
export const KMS_DECISIONS = ['unchanged', 'replace', 'first']
export const KMS_PHASES = ['pending', 'running', 'catching_up', 'finished']
/** pending: the Job's Pod has not started; running; finished: the result is read. */
export const KMS_ACTION_STATES = ['pending', 'running', 'finished']
/** The deployer's outcomes, by its exit code 0–5. */
/** The result of an action in the history: its Job runs, it succeeded, it failed (also: its Job could not start), or it
 * was refused before any Job. */
export const KMS_HISTORY_RESULTS = ['running', 'ok', 'failed', 'refused']
export const KMS_OUTCOMES = ['succeeded', 'failed', 'invalid', 'rejected', 'busy', 'precondition']
export const KMS_STEP_STATES = ['started', 'completed', 'failed']

/** User management: whether a user holds a role set (all its roles, some of them, none), the actions on record
 * and their outcomes. */
export const ROLE_SET_STATES = ['held', 'partial', 'none']
export const USER_ACTIONS = ['create', 'roles', 'disable', 'enable', 'reset_password', 'delete']
export const USER_ACTION_OUTCOMES = ['succeeded', 'failed', 'refused']
/** Users listed per page unless the screen asks otherwise; the backend gives at most 100. */
export const USERS_PAGE_SIZE = 25

/** Dataspace: data-sharing tiers, policy status of a capability, and capability request statuses. */
export const SHARING_TIERS = ['minimal', 'adjacent', 'timeseries']
export const POLICY_STATES = ['granted', 'denied', 'default']
/** A capability's status as the gateway applies it: open by default (`auto`), on request, requested, approved or denied. */
export const GATEWAY_STATES = ['auto', 'on-request', 'pending', 'approved', 'denied']
export const POLICY_ACTIONS = ['grant', 'deny', 'reset']
export const REQUEST_STATES = ['pending', 'approved', 'denied']

/** Machine manuals: the statuses of documents and ingestion jobs. */
export const INGEST_STATES = ['queued', 'processing', 'done', 'failed']

/**
 * @typedef {Object} AuthConfig
 * @property {boolean} enabled   Whether operators must sign in.
 * @property {string} provider   Human-readable name of the identity provider.
 *
 * @typedef {Object} User
 * @property {string} username
 * @property {string} name
 * @property {string} email
 *
 * @typedef {Object} Session
 * @property {boolean} valid
 * @property {User|null} user
 * @property {string|null} factoryId
 * @property {string|null} companyId
 *
 * @typedef {Object} Factory
 * @property {string} id
 * @property {string} name
 * @property {string|null} owner
 * @property {{city: string, country: string}|null} location
 *
 * @typedef {Object} RunSummary
 * @property {string} runId
 * @property {number|null} incidentId
 * @property {string} machineId    Entity ID of the affected machine.
 * @property {string} issue
 * @property {string} status       One of RUN_STATES.
 * @property {string} startedAt    ISO 8601.
 * @property {string} updatedAt    ISO 8601.
 * @property {string|null} escalationRef  Reference of the escalation to the machine builder.
 *
 * @typedef {Object} RunStep
 * @property {string} node         Step kind (observe, hypothesize, validate, decide, act,
 *                                 retrieval, policy_check, message, …); unknown kinds are valid.
 * @property {Object|null} input   What the step worked on.
 * @property {Object} output       Structured output of the step.
 * @property {string} at           ISO 8601 completion time.
 *
 * @typedef {Object} Run           RunSummary plus:
 * @property {Object} data         State data of the current status (see data-interface.md).
 * @property {RunStep[]} steps     Completed steps in order; conversation messages are `message` steps.
 * @property {Object|null} escalation  `{ ref, recipient: { id, name }, tier, data[], sentAt }` once escalated.
 * @property {{messageId: string, status: string}[]} outbox  Delivery state of operator messages.
 * @property {boolean} reopenable
 *
 * @typedef {Object} IncidentSummary
 * @property {string} id
 * @property {number} number
 * @property {string} machineId
 * @property {string} issue
 * @property {string} outcome      One of INCIDENT_OUTCOMES.
 * @property {string|null} rootCause
 * @property {boolean} escalated
 * @property {string|null} escalationRef
 * @property {string} startedAt
 * @property {string} closedAt
 * @property {string|null} reopenedRunId  Active run the incident was reopened as.
 *
 * @typedef {Object} Incident      IncidentSummary plus decision, resolution, builder,
 *                                 escalation, conversation (messages) and trace (RunStep[]).
 *
 * @typedef {Object} AlertCounts
 * @property {number} total
 * @property {Object<string, number>} bySeverity
 *
 * @typedef {Object} Entity     NGSI-LD entity (compacted terms): `id`, `type` and one
 *                                 member per attribute, e.g. `{ type: 'Property', value,
 *                                 unitCode?, observedAt?, datasetId?, <sub-attributes> }`,
 *                                 `{ type: 'Relationship', object }`, `GeoProperty`,
 *                                 `JsonProperty` (`json`), `LanguageProperty` (`languageMap`),
 *                                 `ListProperty` (`valueList`), `VocabularyProperty` (`vocab`).
 *
 * @typedef {Object} Alert
 * @property {string} id
 * @property {string} resource     Entity ID of the affected machine.
 * @property {string} event
 * @property {string} text
 * @property {string} severity
 * @property {string} status       One of ALERT_STATUSES.
 * @property {string} environment
 * @property {string[]} service
 * @property {string} createTime   ISO 8601.
 * @property {{at: string, type: string, status: string, text: string, user: string|null}[]} history
 *                                 Only in `getAlert` and `applyAlertAction` results.
 *
 * @typedef {Object} EntityStats
 * @property {number} entityCount
 * @property {number} typeCount
 * @property {{type: string, count: number}[]} byType  Sorted by count, descending.
 *
 * @typedef {Object} Connection
 * @property {string} state              One of CONNECTION_STATES.
 * @property {string|null} participantId
 * @property {string|null} expiresAt     ISO 8601.
 * @property {boolean} credentialConfigured  Whether the configuration provides the credential for `connect`.
 * @property {string|null} sharingTier   Configured data-sharing tier, one of SHARING_TIERS.
 *
 * @typedef {Object} Peer
 * @property {string} id
 * @property {string} name
 * @property {string[]} capabilities
 *
 * @typedef {Object} PeerCapabilities
 * @property {string} peerId
 * @property {string} name
 * @property {{capability: string, status: string}[]} atPeer  What this factory may access at the peer.
 * @property {{capability: string, status: string}[]} here    What the peer may access here; status one of POLICY_STATES.
 *
 * @typedef {Object} CapabilityRequest
 * @property {string} id
 * @property {string} requesterId        Registry ID of the requesting participant (see resolveNames).
 * @property {string} capability
 * @property {string|null} purpose
 * @property {string} requestedAt        ISO 8601.
 * @property {string} status             One of REQUEST_STATES.
 * @property {string|null} note
 * @property {string|null} decidedAt     ISO 8601.
 *
 * @typedef {Object} KnowledgeDocument
 * @property {string} name
 * @property {string} status             One of INGEST_STATES.
 * @property {string|null} uploadedAt    ISO 8601.
 * @property {number|null} size          Bytes, where known.
 * @property {number} chunks
 * @property {string} description
 * @property {string|null} error         Why ingestion failed.
 * @property {string|null} jobId         Ingestion job of the document.
 * @property {number|null} progress      0–1 while ingesting.
 *
 * @typedef {Object} IngestJob
 * @property {string} jobId
 * @property {string} name
 * @property {string} status             One of INGEST_STATES.
 * @property {number} progress           0–1.
 * @property {string|null} error
 * @property {number|null} chunks
 *
 * @typedef {Object} Passage
 * @property {string} document
 * @property {string} location           Page or section.
 * @property {string} text
 * @property {number} score              0–1, higher is more relevant.
 *
 * @typedef {Object} ServiceSetting
 * @property {string} key
 * @property {string} label
 * @property {string} value              Address in use.
 * @property {string} deploymentValue    Address the deployment configures.
 * @property {boolean} changed           Whether an operator override is in use.
 *
 * @typedef {Object} HealthCheck
 * @property {string} id
 * @property {string} label
 * @property {string} status          One of HEALTH_STATES.
 * @property {number|null} latencyMs
 * @property {string|null} detail
 *
 * @typedef {Object} Health
 * @property {string} overall         One of HEALTH_STATES.
 * @property {string} checkedAt       ISO 8601.
 * @property {HealthCheck[]} checks
 */

const user = { username: 'string', name: 'string', email: 'string' }
// What the operator may do with the factory's data, and which roles may, and whether they may manage users (the
// realm role `manageUsersRole`, Tenant-Admin); optional for older backends.
const sessionRights = {
  mayReadData: { $optional: '?boolean' }, readRole: { $optional: '?string' }, mayWriteData: { $optional: '?boolean' }, writeRole: { $optional: '?string' },
  mayManageUsers: { $optional: '?boolean' }, manageUsersRole: { $optional: '?string' },
}
const sessionResult = { valid: 'boolean', user: { $optional: user }, factoryId: '?string', companyId: '?string', tokenExpiresInS: '?number', ...sessionRights }

/** A role of a role set: a client role (`client` named) or a realm role (`client` null), and how it reads (`label`). */
const roleRef = { role: 'string', client: '?string', label: 'string' }
const managedUser = {
  id: 'string', username: 'string', firstName: '?string', lastName: '?string', email: '?string',
  enabled: 'boolean', passwordChangePending: 'boolean', tenantAdmin: 'boolean',
  // Not to be changed in XANA: a tenant superuser, a holder of a realm-management role, or the caller.
  readOnly: 'boolean',
  // By the user's own roles, which XANA changes. `missing`: the roles of a partial set the user lacks, as they read
  // (`Factory-Admin on fuseki`); `inherited`: those the user has only through a group or another role.
  roleSets: [{ set: 'string', status: { $enum: ROLE_SET_STATES }, missing: ['string'], inherited: ['string'] }],
}

/**
 * The contexts an imported entity may name: `core`, `built_in`, `deployment` (configuration) or `added` here,
 * and whether the signed-in operator may change them (`mayChange`, with the role that may, `changeRole`).
 */
const allowedContexts = {
  contexts: [{ url: 'string', source: { $enum: ['core', 'built_in', 'deployment', 'added'] }, removable: 'boolean', label: '?string' }],
  editable: 'boolean',
  mayChange: 'boolean',
  changeRole: 'string',
  detail: '?string',
}

const runSummary = {
  runId: 'string', incidentId: '?number', machineId: 'string', issue: 'string',
  status: { $enum: RUN_STATES }, startedAt: 'date', updatedAt: 'date', escalationRef: '?string', source: { $enum: RUN_SOURCES },
  machineBuilder: { $optional: { id: 'string', name: '?string' } },
}
const step = { node: 'string', input: { $optional: {} }, output: {}, at: 'date' }
const outbox = [{ messageId: 'string', status: { $enum: DELIVERY_STATES }, kind: { $optional: 'string' } }]
const run = {
  ...runSummary,
  data: {},
  steps: [step],
  escalation: { $optional: { ref: 'string', recipient: { id: 'string', name: 'string' }, tier: 'string', data: [{ label: 'string', category: 'string', entities: { $optional: ['string'] } }], sentAt: 'date' } },
  outbox,
  reopenable: 'boolean',
}
const status = { status: { $enum: RUN_STATES } }
const incidentSummary = {
  id: 'string', number: 'number', machineId: 'string', issue: 'string', outcome: { $enum: INCIDENT_OUTCOMES },
  rootCause: '?string', escalated: 'boolean', escalationRef: '?string', startedAt: 'date', closedAt: 'date', reopenedRunId: '?string', source: { $enum: RUN_SOURCES },
}
const entity = { id: 'string', type: 'string' }
const alertSummary = {
  id: 'string', resource: 'string', event: 'string', text: 'string', severity: 'string',
  status: { $enum: ALERT_STATUSES }, environment: 'string', service: ['string'], group: '?string',
  value: '?string', origin: '?string', createTime: 'date', lastReceiveTime: 'date', duplicateCount: 'number',
}
const alertDetail = {
  ...alertSummary,
  attributes: { $optional: {} },
  history: [{ at: 'date', type: 'string', status: { $enum: ALERT_STATUSES }, text: 'string', user: '?string' }],
}
const nothing = { $optional: {} }
const message = { messageId: 'string', sender: { $enum: ['agent', 'operator', 'machine_builder'] }, act: 'string', text: 'string', convState: 'string', at: 'date' }
const connection = {
  state: { $enum: CONNECTION_STATES }, participantId: '?string', expiresAt: '?date',
  credentialConfigured: 'boolean', sharingTier: { $optional: { $enum: SHARING_TIERS } },
  needsSignIn: { $optional: 'boolean' }, expiresInS: '?number',
}
const policy = {
  capability: 'string', status: { $enum: POLICY_STATES },
  gatewayStatus: { $optional: { $enum: GATEWAY_STATES } }, label: '?string', description: '?string',
}
const capabilityRequest = {
  id: 'string', requesterId: 'string', capability: 'string', purpose: '?string', requestedAt: 'date',
  status: { $enum: REQUEST_STATES }, note: '?string', decidedAt: '?date',
}
const ingestJob = {
  jobId: 'string', name: 'string', status: { $enum: INGEST_STATES }, progress: 'number', error: '?string', chunks: '?number',
  // While running: the step (queued, downloading_models, parsing, chunking, embedding, describing), since when, and
  // while embedding how many of how many records.
  stage: { $optional: '?string' }, stageSince: { $optional: '?date' }, processed: { $optional: '?number' }, total: { $optional: '?number' },
}
const serviceSetting = { key: 'string', label: 'string', value: 'string', deploymentValue: 'string', changed: 'boolean', editable: { $optional: 'boolean' } }

/** Result shapes of implemented operations, checked by the data-interface tests. */
const kmsPackageRef = { name: '?string', version: '?string', digest: '?string' }
const kmsBusy = { holder: 'string', since: '?string' }
const kmsVerification = {
  status: { $enum: KMS_VERIFICATION }, sdk: '?string', truncated: 'boolean', message: '?string',
  problems: [{ severity: '?string', message: 'string', file: '?string', focus: '?string' }],
}
const kmsPackage = {
  name: 'string', version: 'string', format: 'number', digest: 'string', size: 'number', uploadedBy: '?string', uploadedAt: 'date',
  verification: { $optional: kmsVerification },
  preparation: { $optional: { status: { $enum: KMS_PREPARATION }, build: '?string', message: '?string' } },
  decision: { $optional: { $enum: KMS_DECISIONS } },
}
const kmsProgress = { phase: 'string', validation: '?string', job: '?string', step: '?number', steps: '?number' }
const kmsAction = {
  job: 'string', target: { $enum: KMS_TARGETS }, action: { $enum: KMS_ACTIONS }, dryRun: 'boolean',
  package: { $optional: kmsPackageRef }, requestedBy: '?string', requestedAt: 'date',
  outcome: { $optional: { $enum: KMS_OUTCOMES } }, exitCode: '?number', finishedAt: '?date',
  // The deployer's result (its contract 1), as it wrote it.
  result: { $optional: { outcome: '?string' } },
  state: { $optional: { $enum: KMS_ACTION_STATES } },
  steps: { $optional: [{ step: 'string', status: { $enum: KMS_STEP_STATES }, at: '?string', reason: '?string' }] },
  log: { $optional: ['string'] },
  phase: { $optional: { $enum: KMS_PHASES } },
  deployed: { $optional: kmsProgress },
  progress: { $optional: kmsProgress },
  resync: { $optional: { step: 'number', steps: 'number', name: 'string', status: 'string' } },
}

const kmsHistoryEntry = {
  id: 'number', at: 'date', operator: 'string', action: { $enum: ['deploy', 'undeploy', 'import'] }, target: { $enum: KMS_TARGETS },
  dryRun: 'boolean', package: { $optional: kmsPackageRef }, job: '?string', result: { $enum: KMS_HISTORY_RESULTS }, reason: '?string', finishedAt: '?date',
}
const jobException = {
  at: '?date', name: 'string', message: '?string', stacktrace: '?string', task: '?string', location: '?string', taskmanager: '?string', concurrent: 'number',
}

export const SHAPES = {
  session: {
    getAuthConfig: { enabled: 'boolean', provider: 'string' },
    getSession: sessionResult,
    // `redirect`: where the browser goes to sign in (the backend's, then the identity provider's page); `session`: the
    // session, where the source signed in at once (the mock).
    signIn: { redirect: '?string', session: { $optional: sessionResult } },
    // `endSessionUrl`: the identity provider's end-session page, where the browser goes next; null with none.
    signOut: { endSessionUrl: '?string' },
    getFactory: { id: 'string', name: 'string', owner: '?string', location: { $optional: { city: 'string', country: 'string' } } },
  },
  runs: {
    listActiveRuns: [runSummary],
    startRun: { runId: 'string' },
    getRun: run,
    clarify: status,
    confirmResolution: status,
    getRelatedEntities: { entities: { $optional: ['string'] } },
    escalationPreflight: {
      possible: 'boolean', reason: '?string', recipient: { $optional: { id: 'string', name: 'string' } },
      data: [{ label: 'string', category: 'string', entities: { $optional: ['string'] } }], sharingTier: 'string',
    },
    escalate: { ...status, escalationRef: 'string' },
    approveDataRequest: status,
    replyToRecommendation: status,
    sendConversationAct: { ...status, convState: 'string' },
    askAgent: { reply: 'string', showMessages: '?string' },
    getOutboxStatus: outbox,
    refreshConversationStatus: status,
    recordMachineBuilderClose: status,
    reopenRun: status,
    stopRun: status,
    archiveRun: { $optional: {} },
  },
  incidents: {
    listIncidents: [incidentSummary],
    getIncident: {
      ...incidentSummary,
      decision: { $optional: { rootCause: 'string', recommendedAction: 'string', confidence: 'number' } },
      resolution: '?string',
      builder: '?string',
      conversation: [message],
      trace: [step],
    },
    reopenIncident: { runId: 'string' },
  },
  alerts: {
    listAlerts: { alerts: [alertSummary], total: 'number', bySeverity: { $record: 'number' }, page: 'number', pageSize: 'number' },
    countAlerts: { total: 'number', bySeverity: { $record: 'number' } },
    getAlert: alertDetail,
    applyAlertAction: alertDetail,
    listEnvironments: ['string'],
    listServices: ['string'],
    getAlertSettings: { refreshIntervalS: 'number' },
  },
  entities: {
    getStats: { entityCount: 'number', typeCount: 'number', byType: [{ type: 'string', count: 'number' }] },
    listTypes: ['string'],
    listAttributes: ['string'],
    queryEntities: [entity],
    getEntity: entity,
    listReferrers: [{ id: 'string', references: [{ path: ['string'], datasetId: '?string' }] }],
    updateAttributes: nothing,
    appendAttributes: nothing,
    deleteAttribute: nothing,
    deleteEntity: nothing,
    importEntities: [{ id: '?string', result: { $enum: IMPORT_RESULTS }, reason: '?string' }],
    fetchImportDocument: { url: 'string' },
    // `expected`: the count the operator confirmed, when one was sent with the delete.
    deleteByTypes: [{ type: 'string', count: 'number', expected: '?number' }],
    countByTypes: { types: [{ type: 'string', count: 'number' }], total: 'number' },
    // The record of bulk deletions, newest first. A type's `count` is null when a failure came first.
    listDeletions: {
      deletions: [{
        at: 'date', requestedBy: '?string', types: [{ type: 'string', expected: '?number', count: '?number' }],
        total: 'number', outcome: { $enum: ['succeeded', 'failed'] }, message: '?string',
      }],
      detail: '?string',
    },
    getAttributeHistory: [{ at: 'date' }],
    getAttributeStatus: { $record: { deleted: 'boolean', observedAt: '?date', datasets: { $optional: { $record: { deleted: 'boolean', observedAt: '?date' } } } } },
    listTypesAt: ['string'],
    queryEntitiesAt: [entity],
    getLiveUpdateHealth: { status: { $enum: LIVE_UPDATE_STATES }, state: '?string', detail: '?string' },
    getPrefixes: { prefixes: [{ prefix: 'string', namespace: 'string' }], detail: '?string' },
    getValueHints: {
      hintType: { $enum: ['enum', 'range', 'datatype', 'none'] }, values: ['string'], minimum: '?number', maximum: '?number',
      minimumExclusive: 'boolean', maximumExclusive: 'boolean', datatype: '?string', units: ['string'], detail: '?string',
    },
    // The units to offer for `unitCode`: the knowledge's, else common UN/CEFACT codes.
    getUnits: { source: { $enum: ['knowledge', 'built_in'] }, units: [{ code: 'string', symbol: 'string', name: 'string' }], detail: '?string' },
  },
  dataspace: {
    getConnection: connection,
    connect: connection,
    disconnect: nothing,
    getConnectionConfig: {
      configured: 'boolean', gatewayUrl: '?string', keycloakUrl: '?string', registryUrl: '?string', realm: 'string', clientId: '?string',
    },
    listPeers: [{
      id: 'string', name: 'string', capabilities: ['string'], accessLevel: { $optional: { $enum: ACCESS_LEVELS } },
      approved: { $optional: ['string'] }, participantType: '?string',
    }],
    getAccessLevels: {
      peers: [{ peerId: 'string', name: 'string', accessLevel: { $optional: { $enum: ACCESS_LEVELS } }, approved: ['string'], error: '?string' }],
      counts: { standard: 'number', elevated: 'number', restricted: 'number', unknown: 'number' },
    },
    getPeerCapabilities: { peerId: 'string', name: 'string', atPeer: [policy], here: [policy] },
    listCapabilityRequests: [capabilityRequest],
    decideCapabilityRequest: capabilityRequest,
    setCapabilityPolicy: nothing,
    resolveNames: { $record: 'string' },
    resolveBuilders: { $record: 'string' },
    resolveMachines: { $record: 'string' },
  },
  knowledgeBase: {
    listDocuments: [{
      name: 'string', status: { $enum: INGEST_STATES }, uploadedAt: '?date', size: { $optional: '?number' },
      chunks: 'number', description: 'string', error: '?string', jobId: '?string', progress: '?number',
      stage: { $optional: '?string' }, stageSince: { $optional: '?date' }, processed: { $optional: '?number' }, total: { $optional: '?number' },
    }],
    uploadDocument: { jobId: 'string' },
    getIngestJob: ingestJob,
    updateDescription: nothing,
    deleteDocument: nothing,
    query: [{ document: 'string', location: 'string', text: 'string', score: 'number' }],
  },
  system: {
    getHealth: {
      overall: { $enum: HEALTH_STATES },
      checkedAt: 'date',
      checks: [{ id: 'string', label: 'string', status: { $enum: HEALTH_STATES }, latencyMs: '?number', detail: '?string', probe: { $optional: '?string' }, hint: { $optional: '?string' } }],
      access: { $optional: [{ id: 'string', label: 'string', status: { $enum: ACCESS_STATES }, detail: '?string' }] },
      // role: agent, or rag_embedding, rag_vlm, rag_reranker (the RAG tool's, configured apart); available null:
      // the model's endpoint offers no model list to check.
      models: [{ name: 'string', role: 'string', provider: 'string', available: '?boolean' }],
    },
    getServiceSettings: [serviceSetting],
    saveServiceSettings: [serviceSetting],
    // The JSON-LD contexts an imported entity may name, by where they come from.
    listAllowedContexts: allowedContexts,
    checkContext: { risks: ['string'] },
    allowContext: allowedContexts,
    removeAllowedContext: allowedContexts,
  },
  streaming: {
    getFlinkOverview: {
      checkedAt: 'date',
      flinkUrl: '?string',
      version: '?string',
      cluster: {
        taskmanagers: 'number',
        slotsTotal: 'number',
        slotsFree: 'number',
        taskmanagerList: [{
          id: 'string', slots: '?number', freeSlots: '?number', cpuCores: '?number',
          memory: { processBytes: '?number', flinkBytes: '?number', taskHeapBytes: '?number', managedBytes: '?number', networkBytes: '?number' },
        }],
        // null: the Kubernetes API could not be read (see problems).
        deployments: { $optional: [{ name: 'string', lifecycle: '?string', jobManager: '?string' }] },
        pods: { $optional: [{ name: 'string', component: '?string', phase: '?string', ready: 'boolean', restarts: 'number' }] },
      },
      health: { status: { $enum: STREAM_HEALTH }, reason: '?string', core: '?string', validation: '?string' },
      jobs: [{
        id: 'string', name: 'string', state: 'string', startTime: '?date', durationMs: '?number',
        tasksTotal: '?number', tasksRunning: '?number', role: { $optional: { $enum: ['core', 'validation'] } },
      }],
      finishedJobs: 'number',
      problems: ['string'],
    },
    getJobBackpressure: {
      jobId: 'string',
      level: { $enum: BACKPRESSURE_LEVELS },
      checkedAt: 'date',
      vertices: [{
        id: 'string', name: 'string', parallelism: '?number', level: { $enum: BACKPRESSURE_LEVELS }, ratio: '?number', busyRatio: '?number',
      }],
    },
    getJobExceptions: {
      jobId: 'string', name: '?string', state: '?string',
      // null: Flink gave no restart count (see problems).
      restarts: '?number',
      exceptions: [jobException],
      truncated: 'boolean',
      checkedAt: 'date',
      problems: ['string'],
    },
    getKafkaLag: {
      checkedAt: 'date',
      bootstrap: 'string',
      // degraded while a consumer is behind: its lag has lasted (see grace).
      health: { status: { $enum: KAFKA_HEALTH }, behind: [{ topic: 'string', kind: { $enum: CONSUMER_KINDS }, name: 'string', lag: 'number' }] },
      grace: { minRecords: 'number', samples: 'number', stalenessS: 'number' },
      topics: [{
        topic: 'string', partitions: 'number', endOffset: 'number',
        consumers: [{ kind: { $enum: CONSUMER_KINDS }, name: 'string', lag: 'number', behind: 'boolean', ambiguous: { $optional: 'boolean' } }],
      }],
      problems: ['string'],
    },
  },
  kms: {
    // Without KMS deployment, only `enabled: false`.
    getKmsState: {
      enabled: 'boolean',
      role: { $optional: 'string' },
      mayDeploy: { $optional: 'boolean' },
      // Importing a package's main model into the Data Explorer: the roles that may, and whether the operator may.
      mayImport: { $optional: 'boolean' },
      importRoles: { $optional: ['string'] },
      targets: { $optional: [{ target: { $enum: KMS_TARGETS }, deployed: { $optional: kmsPackageRef }, busy: { $optional: kmsBusy } }] },
      packages: { $optional: [kmsPackage] },
      actions: { $optional: [kmsAction] },
      problems: { $optional: ['string'] },
    },
    uploadPackage: { ...kmsPackage, file: '?string' },
    removePackage: { removed: kmsPackageRef },
    startAction: kmsAction,
    getAction: kmsAction,
    listKmsHistory: { enabled: 'boolean', actions: [kmsHistoryEntry], detail: '?string' },
  },
  users: {
    // Off (`configured: false`, with the reason): the role sets, but no users.
    listUsers: {
      configured: 'boolean', reason: '?string',
      roleSets: [{ id: 'string', name: 'string', roles: [roleRef] }],
      users: [managedUser], total: 'number', more: 'boolean', first: 'number', max: 'number',
    },
    // The temporary password is in this answer only; the user sets a new one at their first sign-in.
    createUser: { user: managedUser, temporaryPassword: 'string' },
    // `notice`: what the superuser must know though the change stands, e.g. that a group still gives a role.
    setUserRoles: { user: managedUser, notice: '?string' },
    disableUser: { user: managedUser, notice: '?string' },
    enableUser: { user: managedUser, notice: '?string' },
    // A new temporary password, in this answer only; the user then has a password change pending.
    resetUserPassword: { user: managedUser, temporaryPassword: 'string', notice: '?string' },
    deleteUser: nothing,
    // The latest 50, newest first; `detail` says why there are none, such as no memory database.
    listUserActions: {
      actions: [{
        at: 'date', operatorId: '?string', operatorUsername: '?string', targetId: '?string', targetUsername: '?string',
        action: { $enum: USER_ACTIONS }, setsBefore: { $optional: ['string'] }, setsAfter: { $optional: ['string'] },
        // The roles mapped and unmapped, as they read (`Factory-Admin on scorpio`); older records lack them.
        rolesGranted: { $optional: ['string'] }, rolesRemoved: { $optional: ['string'] },
        outcome: { $enum: USER_ACTION_OUTCOMES }, message: '?string',
      }],
      detail: '?string',
    },
  },
}
