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

import { useEffect, useId, useRef, useState } from 'react'
import { filesHref, runs } from '../../data'
import { useData } from '../../data/useData'
import {
  ACTS, allowedActs, CLOSE_OUTCOMES, closeOutcomes, CONVERSATION_STATUSES, OUTCOME_LABELS, openRequestsOf, RECORDED_OUTCOMES,
  conversationState, MESSAGE_KINDS, pendingRequest,
} from '../../data/conversationActs'
import { Button, EmptyState, StatusBadge } from '../../ui/components'
import { ConfirmDialog, StructuredFields } from '../../ui/structured'
import { formatTime } from '../../ui/format'
import { useCopy } from '../explorer/Iri'
import SharedEntities from './SharedEntities'
import { latestSuggestions } from './runModel'

const OUTBOX_POLL_MS = 1000


/** The conversation in time order: the support request that opened it, then messages and policy checks. */
export function threadEntries(steps = []) {
  const start = steps.findIndex((s) => s.node === 'escalate')
  return steps
    .slice(start < 0 ? steps.length : start)
    .filter((s) => s.node === 'escalate' || s.node === 'message' || s.node === 'policy_check')
}

function senderLabel(sender, builder) {
  if (sender === 'operator') return 'You'
  if (sender === 'agent') return 'Incident agent'
  return builder ?? 'Machine builder'
}

/** Delivery state of the operator's messages: the run's outbox, refreshed while anything is pending. */
export function useOutbox(run) {
  const known = new Map(run.outbox?.map((o) => [o.messageId, o.status]))
  const sent = threadEntries(run.steps).filter((s) => isDataSent(s) ? s.output.messageId : s.node === 'message' && s.output.sender === 'operator' && !s.output.internal)
  const pendingLocally = sent.some((s) => (known.get(s.output.messageId) ?? 'pending') === 'pending')
  const polled = useData('runs', 'getOutboxStatus', [run.runId], {
    enabled: sent.length > 0,
    refreshMs: pendingLocally ? OUTBOX_POLL_MS : 0,
    refreshKey: run.steps.length,
  })
  for (const o of polled.data ?? []) known.set(o.messageId, o.status)
  return (messageId) => known.get(messageId) ?? 'pending'
}

/* ── Thread ─────────────────────────────────────────────────────────────── */

/** An ID of the dataspace, to be compared with the machine builder's side: selectable, and copied with its button. */
export function MessageId({ label, id }) {
  const copy = useCopy()
  if (!id) return null
  return (
    <p className="message__id">
      <span className="muted">{label}</span> <span className="mono">{id}</span>
      <button type="button" className="message__copy" onClick={() => copy(id, `the ${label.toLowerCase().replace(/ id$/, ' ID')}`)}>Copy<span className="visually-hidden"> {label} {id}</span></button>
    </p>
  )
}

function Message({ message, at, builder, delivery, fresh = false, answered = false, showIds = false }) {
  const outgoing = message.sender === 'operator' && !message.internal
  return (
    <li className={`message message--${message.sender}${message.internal ? ' message--internal' : ''}`}>
      <div className="message__head">
        <strong>{senderLabel(message.sender, builder)}</strong>
        <span className="message__act">{MESSAGE_KINDS[message.act] ?? message.act}</span>
        <time className="muted" dateTime={at}>{formatTime(at)}</time>
        {outgoing && delivery && <StatusBadge kind="delivery" value={delivery} />}
        {outgoing && answered && <span className="badge badge--special">Answered</span>}
        {fresh && <span className="badge badge--special">New</span>}
      </div>
      <p className="message__text">{message.text}</p>
      {message.entities?.length > 0 && <p className="message__meta">With the data of {message.entities.length === 1 ? '1 entity' : `${message.entities.length} entities`}, sent just before this message.</p>}
      {message.outcome && <p className="message__meta">Outcome: {OUTCOME_LABELS[message.outcome] ?? message.outcome}</p>}
      {message.recordedByOperator && <p className="message__meta">Recorded by the operator; the machine builder communicated the close outside the application.</p>}
      {message.internal && !message.recordedByOperator && <p className="message__meta">Between you and the incident agent; not sent to the machine builder.</p>}
      {message.dataRequest && (
        <div className="message__meta">
          Requested data:
          <ul className="plain-list">{message.dataRequest.items.map((i) => <li key={i.label}>{i.label}</li>)}</ul>
        </div>
      )}
      {message.filesUrl && <p className="message__meta"><a href={filesHref(message.filesUrl)}>Download the files</a></p>}
      {message.filesUnavailable && <p className="message__meta">The files of this message are no longer available.</p>}
      {message.recommendation && (
        <ol className="action-items">{message.recommendation.actions.map((a) => <li key={a}>{a}</li>)}</ol>
      )}
      {/* a close the operator recorded was no message of the dataspace, so it has no ID there */}
      {showIds && !message.recordedByOperator && <MessageId label="Message ID" id={message.messageId} />}
    </li>
  )
}

/** The support request that opened the conversation: the issue, and the data that went with it. */
function SupportRequest({ entry, issue, escalation, showIds, requestId }) {
  const data = escalation?.data?.map((d) => d.label) ?? entry.output.sent ?? []
  return (
    <li className="message message--operator">
      <div className="message__head">
        <strong>You</strong>
        <span className="message__act">Support request</span>
        <time className="muted" dateTime={entry.at}>{formatTime(entry.at)}</time>
      </div>
      {issue && <p className="message__text">{issue}</p>}
      <div className="message__meta">
        Sent as <span className="mono">{entry.output.escalationRef}</span> to {entry.output.recipient} under {entry.output.tier}
        {data.length > 0 && <>, with:<ul className="plain-list">{data.map((label) => <li key={label}>{label}</li>)}</ul></>}
      </div>
      {showIds && <MessageId label="Message ID" id={entry.output.messageId ?? requestId} />}
      {showIds && <MessageId label="Data message ID" id={entry.output.filesMessageId} />}
    </li>
  )
}

export function MessageThread({ entries, escalation, builder, issue, label = 'Message thread', deliveryOf = () => null, fresh = [], answered = new Set(), showIds = false, requestId }) {
  return (
    <section className="thread" aria-label={label}>
      {entries.length === 0 && <EmptyState title="No messages exchanged yet." />}
      <ol className="thread__list">
        {entries.map((e, i) => (e.node === 'escalate'
          ? <SupportRequest key={`request-${i}`} entry={e} issue={issue} escalation={escalation} showIds={showIds} requestId={requestId} />
          : e.node === 'message'
          ? <Message key={e.output.messageId ?? i} message={e.output} at={e.at} builder={builder} delivery={deliveryOf(e.output.messageId)}
              fresh={fresh.includes(e.output.messageId)} answered={answered.has(e.output.messageId)} showIds={showIds} />
          : isDataSent(e)
          ? <DataSent key={`data-${i}`} entry={e} delivery={e.output.messageId && deliveryOf(e.output.messageId)} showIds={showIds} />
          : (
            <li key={`policy-${i}`} className="message message--policy">
              <div className="message__head">
                <strong>Policy check</strong>
                <span className="message__act">{e.output.tier}</span>
                <time className="muted" dateTime={e.at}>{formatTime(e.at)}</time>
              </div>
              <p className="message__text">{e.output.decision}</p>
              <StructuredFields value={{ sent: e.output.sent, ...(e.output.entities?.length && { entities: e.output.entities }), withheld: e.output.withheld }} />
            </li>
          )))}
      </ol>
    </section>
  )
}

/** Data that went out as a file message: whose it was, its delivery and ID, and a copy of exactly what was sent. */
function DataSent({ entry, delivery, showIds }) {
  const { entities, sent = [], files = [], messageId, filesUrl, copyNotKept } = entry.output
  return (
    <li className="message message--operator">
      <div className="message__head">
        <strong>You</strong>
        <span className="message__act">Data sent</span>
        <time className="muted" dateTime={entry.at}>{formatTime(entry.at)}</time>
        {delivery && messageId && <StatusBadge kind="delivery" value={delivery} />}
      </div>
      <p className="message__text">{entry.output.decision}</p>
      <div className="message__meta">
        {sent.join(', ')}{files.length > 0 && <> (<span className="mono">{files.join(', ')}</span>)</>}
        <SharedEntities entities={entities} />
      </div>
      {filesUrl && <p className="message__meta"><a href={filesHref(filesUrl)}>Download what was sent</a></p>}
      {copyNotKept && <p className="message__meta muted">{copyNotKept}</p>}
      {showIds && <MessageId label="Message ID" id={messageId} />}
    </li>
  )
}

/** Whether a policy check is data that went out during the conversation, and not the one of the support request. */
export const isDataSent = (step) => step.node === 'policy_check' && step.output.files?.length > 0 && !!(step.output.requestId || step.output.messageId)

/* ── Composer, suggestions, agent questions ─────────────────────────────── */

function ActComposer({ run, convState, pending, draft, onSent }) {
  const openRequests = openRequestsOf(run.steps)
  const acts = allowedActs(convState, { requestPending: !!pending, openRequests: openRequests.length })
  const [act, setAct] = useState(acts[0])
  const [text, setText] = useState('')
  const [outcome, setOutcome] = useState('')
  const [withdrawn, setWithdrawn] = useState('')
  const [entities, setEntities] = useState([])
  const [attaching, setAttaching] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  // What entity data would go, as the source answered it: the dialog confirming it is open while set.
  const [preview, setPreview] = useState(null)
  const textRef = useRef(null)
  const formRef = useRef(null)
  const ids = { act: useId(), text: useId(), outcome: useId(), withdrawn: useId() }

  useEffect(() => {
    if (!draft) return
    setAct(draft.act)
    setText(draft.text)
    setEntities(draft.entities ?? [])
    setAttaching((draft.entities ?? []).length > 0)
    textRef.current?.focus()
  }, [draft])

  const current = acts.includes(act) ? act : acts[0]
  const needsText = current === 'inform' || current === 'request'

  const withData = needsText && entities.length > 0

  function sendAct(confirmation) {
    const inReplyTo = current === 'cancel' ? (withdrawn || openRequests.at(-1)?.messageId) : pending?.messageId
    return runs.sendConversationAct(run.runId, { act: current, text, outcome: current === 'close' ? outcome : undefined, inReplyTo, entities: needsText ? entities : [], confirmation })
  }

  function sent() {
    setText('')
    setEntities([])
    setAttaching(false)
    setOutcome('')
    onSent?.()
  }

  async function send(e) {
    e.preventDefault()
    if (needsText && !text.trim()) { setError({ message: 'Enter a message.' }); return }
    if (current === 'close' && !outcome) { setError({ message: 'Choose an outcome for closing the conversation.' }); return }
    setBusy(true)
    setError(null)
    try {
      // Entity data goes only as the operator confirms it: without a confirmation the source answers what would go.
      await sendAct()
      sent()
    } catch (err) {
      if (withData && err?.details?.confirmationNeeded && err.details.preview) setPreview(err.details.preview)
      else setError(err)
    } finally {
      setBusy(false)
    }
  }

  function closeConfirmation() {
    setPreview(null)
    // Back to the send button: it was disabled while the source answered, so the dialog has no opener to return to.
    setTimeout(() => formRef.current?.querySelector('button[type="submit"]')?.focus(), 0)
  }

  async function sendConfirmed(carryOver) {
    try {
      await sendAct({ digest: preview.digest, carryOver })
    } catch (err) {
      if (err?.details?.confirmationNeeded && err.details.preview) {
        setPreview(err.details.preview)
        throw err
      }
      setPreview(null)
      setError(err)
      return
    }
    sent()
  }

  return (
    <>
      <form ref={formRef} className="composer stack" onSubmit={send} noValidate aria-label="Send to the machine builder">
        <h3 className="panel__subtitle">Send to the machine builder</h3>
        <div className="composer__row">
          <div className="field">
            <label className="field__label" htmlFor={ids.act}>Act</label>
            <select id={ids.act} value={current} disabled={busy} onChange={(e) => setAct(e.target.value)}>
              {acts.map((a) => <option key={a} value={a}>{ACTS[a].label}</option>)}
            </select>
          </div>
          {current === 'cancel' && (
            <div className="field">
              <label className="field__label" htmlFor={ids.withdrawn}>Request to withdraw</label>
              <select id={ids.withdrawn} value={withdrawn || openRequests.at(-1)?.messageId} disabled={busy} onChange={(e) => setWithdrawn(e.target.value)}>
                {openRequests.map((m) => <option key={m.messageId} value={m.messageId}>{m.text.length > 60 ? `${m.text.slice(0, 57)}…` : m.text}</option>)}
              </select>
            </div>
          )}
          {current === 'close' && (
            <div className="field">
              <label className="field__label" htmlFor={ids.outcome}>Outcome</label>
              <select id={ids.outcome} value={outcome} disabled={busy} onChange={(e) => setOutcome(e.target.value)}>
                <option value="">Choose…</option>
                {closeOutcomes(convState).map((o) => <option key={o} value={o}>{CLOSE_OUTCOMES[o]}</option>)}
              </select>
            </div>
          )}
        </div>
        <p className="muted">{ACTS[current]?.hint}</p>
        {(current === 'grant' || current === 'deny') && pending && <p className="muted">In reply to: “{pending.text}”</p>}
        <div className="field">
          <label className="field__label" htmlFor={ids.text}>{needsText ? 'Message' : 'Message (optional)'}</label>
          <textarea id={ids.text} ref={textRef} value={text} disabled={busy} onChange={(e) => setText(e.target.value)} />
        </div>
        {needsText && (attaching
          ? <AttachEntities run={run} chosen={entities} onChange={setEntities} disabled={busy} />
          : (
            <div className="row">
              <span className="muted">Sends this text only.</span>
              <Button size="sm" disabled={busy} onClick={() => setAttaching(true)}>Attach entity data…</Button>
            </div>
          ))}
        {error && <p className="form-error" role="alert">{error.message}</p>}
        <div className="row"><Button type="submit" variant="primary" disabled={busy}>{busy ? 'Sending…' : withData ? 'Send with the data' : 'Send'}</Button></div>
      </form>
      <ConfirmData preview={preview} onSend={sendConfirmed} onClose={closeConfirmation} />
    </>
  )
}

/**
 * The operator's confirmation of entity data: which data, as which files, goes to which machine builder, under which
 * tier, and whether the machine builder keeps an approval this send needs for later support requests (off at first).
 */
export function ConfirmData({ preview, onSend, onClose }) {
  const [carryOver, setCarryOver] = useState(false)
  const id = useId()
  useEffect(() => { setCarryOver(false) }, [preview?.digest])
  const name = preview?.receiver?.name
  return (
    <ConfirmDialog open={!!preview} title={`Send this data to ${name ?? 'the machine builder'}?`} confirmLabel="Send" onConfirm={() => onSend(carryOver)} onClose={onClose}>
      {preview && (
        <>
          <dl className="details">
            <dt>Machine builder</dt><dd>{name}</dd>
            <dt>Data</dt><dd>{preview.label} <span className="mono">({preview.capability})</span></dd>
            <dt>Data-sharing tier</dt><dd>{preview.tier}</dd>
            <dt>Entities</dt>
            <dd><ul className="plain-list">{preview.entities.map((e) => <li key={e} className="mono">{e}</li>)}</ul></dd>
            <dt>Files</dt>
            <dd><ul className="plain-list">{preview.files.map((f) => <li key={f} className="mono">{f}</li>)}</ul></dd>
          </dl>
          {preview.approvalNeeded
            ? (
              <>
                <p className="muted">{name} may not have this kind of data yet (access: {preview.access ?? 'not known'}). Sending approves it for this send only and takes the approval back right after it.</p>
                <div className="field">
                  <label className="attach__item" htmlFor={id}>
                    <input id={id} type="checkbox" checked={carryOver} onChange={(e) => setCarryOver(e.target.checked)} /> Also allow {name} this data for later requests
                  </label>
                  <p className="muted">Checked, the approval stays: later support requests to {name} include this kind of data where the tier has it, until it is reset on the Dataspace page.</p>
                </div>
              </>
            )
            : <p className="muted">{name} has access to this kind of data already (access: {preview.access}); sending changes nothing in its access.</p>}
        </>
      )}
    </ConfirmDialog>
  )
}

/** Whose data goes out with the message: the machine's and that of the entities linked to it, each to be chosen. */
function AttachEntities({ run, chosen, onChange, disabled }) {
  const related = useData('runs', 'getRelatedEntities', [run.runId])
  const offered = [...new Set([run.machineId, ...(related.data?.entities ?? []), ...chosen])]
  const toggle = (id) => onChange(chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id])
  return (
    <fieldset className="attach" disabled={disabled}>
      <legend className="field__label">Entity data sent with it</legend>
      <p className="muted">All values and active alerts of what is chosen, as a file. Before anything goes, you confirm which data goes to the machine builder; an approval it needs holds for this send only unless you keep it.</p>
      {related.status === 'loading' && <p className="muted">Reading the linked entities…</p>}
      {(related.status === 'error' || (related.data && !related.data.entities)) && <p className="muted" role="status">The linked entities could not be listed.</p>}
      <ul className="plain-list">
        {offered.map((id) => (
          <li key={id}>
            <label className="attach__item"><input type="checkbox" checked={chosen.includes(id)} onChange={() => toggle(id)} /> <span className="mono">{id}</span>{id === run.machineId && <span className="muted"> (this machine)</span>}</label>
          </li>
        ))}
      </ul>
    </fieldset>
  )
}

function SuggestedActions({ suggestions, acts, onUse }) {
  const usable = suggestions.filter((s) => acts.includes(s.act))
  if (usable.length === 0) return null
  return (
    <section className="suggestions" aria-labelledby="suggestions-title">
      <h3 id="suggestions-title" className="panel__subtitle">Suggested by the incident agent</h3>
      <ul className="plain-list stack">
        {usable.map((s, i) => (
          <li key={i} className="suggestion">
            <span className="message__act">{ACTS[s.act].label}</span>
            <span>{s.text}</span>
            <span className="muted suggestion__data">{s.entities?.length > 0 ? `With the data of ${s.entities.join(', ')}` : s.act === 'inform' || s.act === 'request' ? 'Text only, no entity data' : null}</span>
            <Button size="sm" onClick={() => onUse({ ...s, key: Date.now() })}>Use suggestion<span className="visually-hidden">: {ACTS[s.act].label}</span></Button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function AgentQuestion({ run, onOpenMessages }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const id = useId()

  async function ask(e) {
    e.preventDefault()
    if (!text.trim()) { setError({ message: 'Enter a question.' }); return }
    setBusy(true)
    setError(null)
    try {
      const { showMessages } = await runs.askAgent(run.runId, text) ?? {}
      setText('')
      if (showMessages) onOpenMessages?.(showMessages)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="composer stack" onSubmit={ask} noValidate aria-label="Ask the incident agent">
      <div className="field">
        <label className="field__label" htmlFor={id}>Ask the incident agent</label>
        <textarea id={id} value={text} disabled={busy} onChange={(e) => setText(e.target.value)} />
      </div>
      <p className="muted">Questions go to the incident agent only; nothing is sent to the machine builder.</p>
      {error && <p className="form-error" role="alert">{error.message}</p>}
      <div className="row"><Button type="submit" disabled={busy}>{busy ? 'Asking…' : 'Ask'}</Button></div>
    </form>
  )
}

/* ── Status check and manual close ──────────────────────────────────────── */

function StatusTools({ run }) {
  const [result, setResult] = useState(null)
  const [checking, setChecking] = useState(false)
  const [recording, setRecording] = useState(false)
  const [outcome, setOutcome] = useState('resolved')
  const [reason, setReason] = useState('')
  const ids = { outcome: useId(), reason: useId() }

  async function check() {
    setChecking(true)
    setResult(null)
    try {
      const { status } = await runs.refreshConversationStatus(run.runId)
      setResult(status === 'mb_closed' ? 'The machine builder has closed the conversation.' : 'The machine builder has not closed the conversation.')
    } catch (err) {
      setResult(`Could not check the status: ${err.message}`)
    } finally {
      setChecking(false)
    }
  }

  function record() {
    if (!reason.trim()) return Promise.reject(new Error('Enter the reason the machine builder gave.'))
    return runs.recordMachineBuilderClose(run.runId, { outcome, reason })
  }

  return (
    <div className="status-tools">
      <div className="row">
        <Button size="sm" onClick={check} disabled={checking}>{checking ? 'Checking…' : 'Check status'}</Button>
        <Button size="sm" onClick={() => setRecording(true)}>Record close…</Button>
      </div>
      <p className="muted" role="status">{result}</p>
      <ConfirmDialog open={recording} title="Record a close by the machine builder" confirmLabel="Record close" onConfirm={record} onClose={() => setRecording(false)}>
        <p className="muted">Use this when the machine builder closed the conversation outside the application.</p>
        <div className="field">
          <label className="field__label" htmlFor={ids.outcome}>Outcome</label>
          <select id={ids.outcome} value={outcome} onChange={(e) => setOutcome(e.target.value)}>
            {Object.entries(RECORDED_OUTCOMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <div className="field">
          <label className="field__label" htmlFor={ids.reason}>Reason given by the machine builder</label>
          <textarea id={ids.reason} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
      </ConfirmDialog>
    </div>
  )
}

/* ── Conversation view ──────────────────────────────────────────────────── */

export default function Conversation({ run, onOpenMessages }) {
  const [draft, setDraft] = useState(null)
  const convState = conversationState(run.steps) ?? 'open'
  const pending = pendingRequest(run.steps)
  const active = CONVERSATION_STATUSES.includes(run.status) && convState !== 'closed'
  const acts = active ? allowedActs(convState, { requestPending: !!pending, openRequests: openRequestsOf(run.steps).length }) : []
  const deliveryOf = useOutbox(run)
  const builder = run.escalation?.recipient?.name

  return (
    <div className="conversation stack">
      <div className="conversation__bar">
        <span className="row">
          <span className="muted">Conversation with {builder ?? 'the machine builder'}</span>
          <StatusBadge kind="conversation" value={convState} />
        </span>
        {CONVERSATION_STATUSES.includes(run.status) && <StatusTools run={run} />}
      </div>
      <MessageThread entries={threadEntries(run.steps)} escalation={run.escalation} builder={builder} issue={run.issue} deliveryOf={deliveryOf} />
      {active && <SuggestedActions suggestions={latestSuggestions(run.steps)} acts={acts} onUse={setDraft} />}
      {active && acts.length > 0 && <ActComposer key={convState} run={run} convState={convState} pending={pending} draft={draft} onSent={() => setDraft(null)} />}
      {!active && <p className="muted">The conversation does not accept messages in the run’s current state.</p>}
      {run.escalation && <AgentQuestion run={run} onOpenMessages={onOpenMessages} />}
    </div>
  )
}
