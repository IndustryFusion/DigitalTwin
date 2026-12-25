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
 * Text labels and colour tones for every status the UI shows.
 * A status is always rendered with its label; the tone only adds colour.
 */

export const RUN_STATUS = {
  running: { label: 'Running', tone: 'progress', pulse: true },
  awaiting_input: { label: 'Needs input', tone: 'attention', pulse: true },
  awaiting_confirmation: { label: 'Confirm resolution', tone: 'info' },
  awaiting_machine_builder: { label: 'Awaiting machine builder', tone: 'special' },
  awaiting_operator_approval: { label: 'Approval required', tone: 'warning', pulse: true },
  awaiting_recommendation_review: { label: 'Review recommendation', tone: 'success' },
  mb_closed: { label: 'Closed by machine builder', tone: 'warning' },
  completed: { label: 'Completed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  stopped: { label: 'Closed', tone: 'neutral' },
  archived: { label: 'Archived', tone: 'neutral' },
}

export const SEVERITY = {
  security: { label: 'Security', tone: 'danger' },
  critical: { label: 'Critical', tone: 'danger' },
  down: { label: 'Down', tone: 'danger' },
  major: { label: 'Major', tone: 'warning' },
  minor: { label: 'Minor', tone: 'attention' },
  warning: { label: 'Warning', tone: 'attention' },
  informational: { label: 'Informational', tone: 'info' },
  debug: { label: 'Debug', tone: 'neutral' },
  trace: { label: 'Trace', tone: 'neutral' },
  indeterminate: { label: 'Indeterminate', tone: 'neutral' },
  normal: { label: 'Normal', tone: 'success' },
  ok: { label: 'OK', tone: 'success' },
  up: { label: 'Up', tone: 'success' },
  cleared: { label: 'Cleared', tone: 'success' },
  unknown: { label: 'Unknown', tone: 'neutral' },
}

/** Severities from most to least severe, for ordered displays. */
export const SEVERITY_ORDER = Object.keys(SEVERITY)

export const HEALTH = {
  ok: { label: 'OK', tone: 'success' },
  degraded: { label: 'Degraded', tone: 'warning' },
  error: { label: 'Error', tone: 'danger' },
  unknown: { label: 'Unknown', tone: 'neutral' },
  not_configured: { label: 'Not configured', tone: 'neutral' },
}

export const ACCESS = {
  ok: { label: 'Allowed', tone: 'success' },
  no_role: { label: 'No access (role missing)', tone: 'neutral' },
  refused: { label: 'Access problem', tone: 'warning' },
  not_signed_in: { label: 'Not signed in', tone: 'neutral' },
  unknown: { label: 'Not checked', tone: 'neutral' },
}

export const CONNECTION = {
  connected: { label: 'Dataspace connected', tone: 'success' },
  expired: { label: 'Dataspace session expired', tone: 'warning' },
  disconnected: { label: 'Dataspace disconnected', tone: 'neutral' },
  not_configured: { label: 'Dataspace not configured', tone: 'neutral' },
}

/** Delivery of operator messages to the machine builder. */
export const DELIVERY = {
  pending: { label: 'Pending', tone: 'attention' },
  delivered: { label: 'Delivered', tone: 'success' },
  failed: { label: 'Delivery failed', tone: 'danger' },
}

/** State of the machine-builder conversation. */
export const CONVERSATION = {
  open: { label: 'Open', tone: 'special' },
  direct_contact_operator: { label: 'Direct contact requested by you', tone: 'attention' },
  direct_contact_machine_builder: { label: 'Direct contact requested by the machine builder', tone: 'attention' },
  closed: { label: 'Closed', tone: 'neutral' },
}

/** Outcome of a past incident (the final state of its run). */
export const INCIDENT_OUTCOME = {
  completed: { label: 'Resolved', tone: 'success' },
  mb_closed: { label: 'Closed by machine builder', tone: 'special' },
  stopped: { label: 'Closed by operator', tone: 'neutral' },
  failed: { label: 'Failed', tone: 'danger' },
}

/** Status of an alert. */
export const ALERT_STATUS = {
  open: { label: 'Open', tone: 'attention' },
  ack: { label: 'Acknowledged', tone: 'info' },
  shelved: { label: 'Shelved', tone: 'neutral' },
  closed: { label: 'Closed', tone: 'success' },
  expired: { label: 'Expired', tone: 'neutral' },
  blackout: { label: 'Blackout', tone: 'neutral' },
  unknown: { label: 'Unknown', tone: 'neutral' },
}

/** Live entity updates in the data explorer. */
export const LIVE_UPDATES = {
  ok: { label: 'Live updates working', tone: 'success' },
  connecting: { label: 'Live updates connecting', tone: 'progress' },
  unavailable: { label: 'Live updates unavailable', tone: 'danger' },
  off: { label: 'Live updates off', tone: 'neutral' },
  paused: { label: 'Live updates paused (historical view)', tone: 'neutral' },
}

/** Per-entity result of an import. */
export const IMPORT_RESULT = {
  created: { label: 'Created', tone: 'success' },
  updated: { label: 'Updated', tone: 'info' },
  failed: { label: 'Failed', tone: 'danger' },
}

/** Policy of a dataspace capability for a peer. */
export const POLICY = {
  granted: { label: 'Granted', tone: 'success' },
  denied: { label: 'Denied', tone: 'danger' },
  default: { label: 'Default', tone: 'neutral' },
  // As the gateway applies them, when it says.
  auto: { label: 'Auto', tone: 'success' },
  approved: { label: 'Approved', tone: 'success' },
  'on-request': { label: 'On request', tone: 'warning' },
  pending: { label: 'Pending', tone: 'warning' },
}

/** Decision on an incoming capability request. */
export const CAPABILITY_REQUEST = {
  pending: { label: 'Pending', tone: 'attention' },
  approved: { label: 'Approved', tone: 'success' },
  denied: { label: 'Denied', tone: 'danger' },
}

/** Ingestion of a knowledge-base document. */
export const INGEST = {
  queued: { label: 'Queued', tone: 'neutral' },
  processing: { label: 'Processing', tone: 'progress' },
  done: { label: 'Done', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
}

/** State of the operator's sign-in session. */
export const SESSION = {
  active: { label: 'Active', tone: 'success' },
  refreshing: { label: 'Refreshing', tone: 'progress' },
  expired: { label: 'Expired', tone: 'warning' },
  not_required: { label: 'Sign-in not required', tone: 'neutral' },
}

/** Origin of a service setting. */
export const SETTING = {
  deployment: { label: 'Deployment value', tone: 'neutral' },
  changed: { label: 'Changed', tone: 'info' },
}

/** Confidence bands of agent output; the level label always accompanies the percentage. */
export const CONFIDENCE = {
  high: { label: 'High', tone: 'success', min: 0.7 },
  medium: { label: 'Medium', tone: 'attention', min: 0.4 },
  low: { label: 'Low', tone: 'danger', min: 0 },
}

/** Band of a confidence between 0 and 1: 'high', 'medium' or 'low'. */
export function confidenceLevel(value) {
  return Object.keys(CONFIDENCE).find((level) => Number(value) >= CONFIDENCE[level].min) ?? 'low'
}

/** Colour tone of a confidence's band ('neutral' when there is none). */
export function confidenceTone(value) {
  return value == null ? 'neutral' : CONFIDENCE[confidenceLevel(value)].tone
}

/** Health of stream processing (the Flink area). */
export const STREAM_HEALTH = {
  healthy: { label: 'Healthy', tone: 'success' },
  degraded: { label: 'Degraded', tone: 'warning' },
  unhealthy: { label: 'Unhealthy', tone: 'danger' },
}

/** Flink's job states, as Flink names them. */
export const JOB_STATE = {
  RUNNING: { label: 'Running', tone: 'success' },
  CREATED: { label: 'Created', tone: 'progress' },
  INITIALIZING: { label: 'Initializing', tone: 'progress' },
  RECONCILING: { label: 'Reconciling', tone: 'progress' },
  RESTARTING: { label: 'Restarting', tone: 'warning' },
  FAILING: { label: 'Failing', tone: 'danger' },
  FAILED: { label: 'Failed', tone: 'danger' },
  CANCELLING: { label: 'Cancelling', tone: 'warning' },
  CANCELED: { label: 'Canceled', tone: 'neutral' },
  FINISHED: { label: 'Finished', tone: 'neutral' },
  SUSPENDED: { label: 'Suspended', tone: 'neutral' },
  DEPLOYING: { label: 'Deploying', tone: 'progress' },
}

export const BACKPRESSURE = {
  ok: { label: 'OK', tone: 'success' },
  low: { label: 'Low', tone: 'attention' },
  high: { label: 'High', tone: 'danger' },
  unknown: { label: 'Unknown', tone: 'neutral' },
}

/** A consumer's lag on a topic. */
export const LAG = {
  current: { label: 'Up to date', tone: 'success' },
  behind: { label: 'Behind', tone: 'warning' },
}

/** The KMS deployer's outcome of an action, and the state of one of its steps. */
export const KMS_OUTCOME = {
  succeeded: { label: 'Succeeded', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  invalid: { label: 'Invalid', tone: 'danger' },
  rejected: { label: 'Rejected', tone: 'danger' },
  busy: { label: 'Busy', tone: 'warning' },
  precondition: { label: 'Precondition not met', tone: 'warning' },
  running: { label: 'Running', tone: 'progress' },
}
export const KMS_STEP = {
  started: { label: 'Started', tone: 'progress' },
  completed: { label: 'Completed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
}

/** An action in the history of KMS actions; a success reads as in the deployer runs (KMS_OUTCOME). */
export const KMS_HISTORY_RESULT = {
  running: { label: 'Running', tone: 'progress' },
  ok: { label: KMS_OUTCOME.succeeded.label, tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  refused: { label: 'Refused', tone: 'warning' },
}

export const STATUS_KINDS = {
  run: RUN_STATUS, severity: SEVERITY, health: HEALTH, access: ACCESS, connection: CONNECTION,
  delivery: DELIVERY, conversation: CONVERSATION, outcome: INCIDENT_OUTCOME,
  alert: ALERT_STATUS, live: LIVE_UPDATES, import: IMPORT_RESULT, confidence: CONFIDENCE,
  policy: POLICY, request: CAPABILITY_REQUEST, ingest: INGEST, session: SESSION, setting: SETTING,
  streamHealth: STREAM_HEALTH, jobState: JOB_STATE, backpressure: BACKPRESSURE, lag: LAG,
  kmsOutcome: KMS_OUTCOME, kmsStep: KMS_STEP, kmsHistory: KMS_HISTORY_RESULT,
}

export function describeStatus(kind, value) {
  const entry = STATUS_KINDS[kind]?.[value]
  if (entry) return entry
  const label = String(value ?? 'unknown').replace(/_/g, ' ')
  return { label: label.charAt(0).toUpperCase() + label.slice(1), tone: 'neutral' }
}

/** Colour tone of a status, e.g. for the stripe of a list entry. */
export function toneOf(kind, value) {
  return describeStatus(kind, value).tone
}
