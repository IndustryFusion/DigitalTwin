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
 * Rules of the machine-builder conversation, defined once and used by both
 * the screens and the data sources, so they cannot disagree about which
 * structured acts are valid in which conversation state.
 *
 * A conversation is a sequence of `message` steps in the run's step list.
 * Each message carries the conversation state after it (`convState`).
 */

/** Structured acts the operator can send, in display order. */
export const ACTS = {
  inform: { label: 'Inform', hint: 'Share information with the machine builder.' },
  request: { label: 'Request', hint: 'Ask the machine builder for something.' },
  grant: { label: 'Grant request', hint: 'Grant the machine builder’s pending request.' },
  deny: { label: 'Deny request', hint: 'Deny the machine builder’s pending request.' },
  escalate: { label: 'Request direct contact', hint: 'Escalate: continue person to person (a call or a meeting). Until you end it, only you can close the conversation.' },
  deescalate: { label: 'End direct contact', hint: 'Return to the normal conversation.' },
  close: { label: 'Close with outcome', hint: 'Close the conversation; the run is stopped.' },
  cancel: { label: 'Withdraw a request', hint: 'Withdraw one of your open requests; the conversation goes on.' },
}

/** Labels of acts that appear in a thread but are not sent by the operator as acts. */
export const MESSAGE_KINDS = {
  ...Object.fromEntries(Object.entries(ACTS).map(([id, a]) => [id, a.label])),
  question: 'Question to the agent',
  answer: 'Agent answer',
  note: 'Note',
}

/** Conversation states (labels are in ui/status.js). */
export const CONVERSATION_STATES = ['open', 'direct_contact_operator', 'direct_contact_machine_builder', 'closed']

/** The dataspace protocol's close outcomes the operator may choose. */
export const CLOSE_OUTCOMES = {
  resolved: 'Resolved: the issue is fixed',
  withdrawn: 'Withdrawn: we give up or no longer need help',
  rejected: 'Rejected: the proposed solution is not accepted',
  failed: 'Failed: the machine builder cannot fix it',
  timed_out: 'Timed out: no answer in time',
  escalated: 'Escalated: continued elsewhere',
}

/** The outcomes a machine builder can close with: the operator's and superseded. */
export const RECORDED_OUTCOMES = { ...CLOSE_OUTCOMES, superseded: 'Superseded: replaced by another case' }

/** Every outcome a conversation can have: the machine builder can also close as superseded. */
export const OUTCOME_LABELS = {
  resolved: 'Resolved',
  withdrawn: 'Withdrawn',
  rejected: 'Rejected',
  failed: 'Failed',
  timed_out: 'Timed out',
  escalated: 'Escalated',
  superseded: 'Superseded',
  not_resolved: 'Failed',  // what earlier versions stored
}

/** An outcome with its explanation, also superseded and what earlier versions stored (not_resolved reads as failed). */
export const outcomeDescription = (outcome) =>
  RECORDED_OUTCOMES[outcome === 'not_resolved' ? 'failed' : outcome] ?? outcome

/** Outcomes after which a closed run cannot be reopened. */
export const FINAL_OUTCOMES = ['escalated', 'superseded']

/** Run states in which the conversation accepts acts. */
export const CONVERSATION_STATUSES = ['awaiting_machine_builder', 'awaiting_operator_approval', 'awaiting_recommendation_review']

/**
 * Acts per conversation state (protocol.md "State rules"): an open conversation is the normal exchange; escalating
 * it (direct contact) is an explicit act, after which only the side that escalated may de-escalate or close.
 */
const BY_STATE = {
  open: ['inform', 'request', 'cancel', 'escalate', 'close'],
  direct_contact_operator: ['inform', 'request', 'cancel', 'deescalate', 'close'],
  direct_contact_machine_builder: ['inform', 'request', 'cancel'],
  closed: [],
}

/** Acts the operator may send in a conversation state; cancel only while a request of the operator is open. */
export function allowedActs(convState, { requestPending = false, openRequests = 0 } = {}) {
  const acts = (BY_STATE[convState] ?? []).filter((a) => a !== 'cancel' || openRequests > 0)
  if (requestPending && acts.length > 0) acts.splice(2, 0, 'grant', 'deny')
  return acts
}

/** The operator's requests without a reply that were not withdrawn: what "Withdraw a request" may withdraw. */
export function openRequestsOf(steps = []) {
  const messages = messagesOf(steps)
  const answered = new Set(messages.map((m) => m.inReplyTo).filter(Boolean))
  return messages.filter((m) => m.sender === 'operator' && m.act === 'request' && !answered.has(m.messageId))
}

/**
 * Close outcomes the operator may choose in a conversation state: every one in an open conversation and in one
 * the operator escalated (closing as escalated from open sends the escalation first). None while the machine
 * builder has escalated, as only it may close then.
 */
export function closeOutcomes(convState) {
  return convState === 'open' || convState === 'direct_contact_operator' ? Object.keys(CLOSE_OUTCOMES) : []
}

/** Message steps of a run, in time order. */
export function messagesOf(steps = []) {
  return steps.filter((s) => s.node === 'message').map((s) => ({ ...s.output, at: s.at }))
}

/** Current conversation state, or null when the run was never escalated. */
export function conversationState(steps = []) {
  let state = null
  for (const s of steps) {
    if (s.node === 'escalate') state = 'open'
    if (s.node === 'message' && s.output?.convState) state = s.output.convState
  }
  return state
}

/** The machine builder's request still waiting for grant or deny, or null. */
export function pendingRequest(steps = []) {
  const messages = messagesOf(steps)
  const answered = new Set(messages.filter((m) => m.act === 'grant' || m.act === 'deny').map((m) => m.inReplyTo))
  // A request in free text names no capability, so the protocol has no grant or deny for it.
  const open = messages.filter((m) => m.sender === 'machine_builder' && m.act === 'request' && !m.dataRequest && !m.freeText && !answered.has(m.messageId))
  return open[open.length - 1] ?? null
}
