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

import { useId, useState } from 'react'
import { runs } from '../../data'
import { useData } from '../../data/useData'
import { outcomeDescription } from '../../data/conversationActs'
import { Button, Card, StatusBadge, useToast } from '../../ui/components'
import { ConfidenceMeter, ConfirmDialog, FileAttachments } from '../../ui/structured'
import { percent } from '../../ui/format'
import { paths, useRoute } from '../../app/router'
import EscalationDialog from './EscalationDialog'
import SharedEntities from './SharedEntities'
import { capabilityLabel } from '../dataspace/model'

/** Runs an action with busy and error state; the caller's inputs stay as they are on failure. */
function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  async function run(fn) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run, setError }
}

function ActionError({ error }) {
  if (!error) return null
  return <p className="form-error" role="alert">{error.message}</p>
}

function TextField({ label, value, onChange, invalid, errorText, disabled, required }) {
  const id = useId()
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>{label}</label>
      <textarea
        id={id} value={value} disabled={disabled} required={required}
        aria-invalid={invalid || undefined} aria-describedby={invalid ? `${id}-error` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {invalid && <p id={`${id}-error`} className="field__error">{errorText}</p>}
    </div>
  )
}

/** A panel in the run view's style: icon, title and message on top, then its form. */
function RunPanel({ tone, icon, title, message, testId, children }) {
  const id = useId()
  return (
    <section className={`run-panel run-panel--${tone}`} aria-labelledby={id} data-testid={testId}>
      <div className="run-panel__header">
        <span className="run-panel__icon" aria-hidden="true">{icon}</span>
        <div>
          <h3 id={id} className="run-panel__title">{title}</h3>
          {message && <p className="run-panel__message">{message}</p>}
        </div>
      </div>
      {children}
    </section>
  )
}

/* ── awaiting_input ─────────────────────────────────────────────────────── */

export function ClarificationPanel({ run }) {
  const [text, setText] = useState('')
  const [files, setFiles] = useState([])
  const [missing, setMissing] = useState(false)
  const [escalating, setEscalating] = useState(false)
  const [closing, setClosing] = useState(false)
  const action = useAction()
  const textId = useId()
  const { question, confidence } = run.data

  function submit(e) {
    e.preventDefault()
    if (!text.trim() && files.length === 0) { setMissing(true); return }
    setMissing(false)
    action.run(() => runs.clarify(run.runId, { text, files }))
  }

  return (
    <RunPanel tone="attention" icon="⚠" title={`Insufficient confidence (${percent(confidence ?? 0)})`} message={question} testId="clarification-panel">
      <form className="stack" onSubmit={submit} noValidate>
        <div className="field">
          <label className="field__label" htmlFor={textId}>Additional context</label>
          <textarea
            id={textId} value={text} disabled={action.busy} rows={3}
            placeholder="Describe what you observe: error codes, recent changes, ambient conditions…"
            aria-invalid={missing || undefined} aria-describedby={missing ? `${textId}-error` : undefined}
            onChange={(e) => setText(e.target.value)}
          />
          {missing && <p id={`${textId}-error`} className="field__error">Describe what you observe or attach a file.</p>}
        </div>
        <FileAttachments files={files} onChange={setFiles} disabled={action.busy} />
        <ActionError error={action.error} />
        <div className="row run-panel__actions">
          <Button type="submit" variant="primary" disabled={action.busy}>{action.busy ? 'Submitting…' : 'Provide more info'}</Button>
          <Button variant="special" onClick={() => setEscalating(true)} disabled={action.busy}>Contact machine builder</Button>
          <Button variant="danger" className="run-panel__close" onClick={() => setClosing(true)} disabled={action.busy}>Close</Button>
        </div>
      </form>
      <EscalationDialog open={escalating} runId={run.runId} onClose={() => setEscalating(false)} />
      <ConfirmDialog open={closing} title="Close this incident?" confirmLabel="Close incident" variant="danger" onConfirm={() => runs.stopRun(run.runId)} onClose={() => setClosing(false)}>
        <p>The agent stops working on this incident without a resolution.</p>
      </ConfirmDialog>
    </RunPanel>
  )
}

/* ── awaiting_confirmation ──────────────────────────────────────────────── */

/** What the run says when it proposes a resolution. */
export const confirmationMessage = (confidence) =>
  `I identified a likely root cause (confidence: ${percent(confidence ?? 0)}) and recommended a corrective action. `
  + 'Please carry it out and let me know: did this solve the problem? If not, tell me what you observed and I will run another round of analysis.'

export function ResolutionPanel({ run }) {
  const [mode, setMode] = useState(null)
  const [escalating, setEscalating] = useState(false)
  const [text, setText] = useState('')
  const [files, setFiles] = useState([])
  const [missing, setMissing] = useState(false)
  const action = useAction()
  const textId = useId()
  const { confidence, rejected = [] } = run.data
  const round = rejected.length + 1

  function choose(next) { setMode(next); setText(''); setMissing(false) }
  function submit(e) {
    e.preventDefault()
    if (mode === 'reject' && !text.trim()) { setMissing(true); return }
    action.run(() => runs.confirmResolution(run.runId, mode === 'confirm' ? { confirmed: true, text } : { confirmed: false, text, files }))
  }

  return (
    <RunPanel tone="info" icon="✓" title={`Did this solve the problem? (confidence ${percent(confidence ?? 0)})`} message={confirmationMessage(confidence)} testId="resolution-confirm-panel">
      {round > 1 && (
        <p className="run-panel__round">Analysis round {round} — {rejected.length} earlier {rejected.length === 1 ? 'proposal was' : 'proposals were'} rejected.</p>
      )}
      {rejected.length > 0 && (
        <details className="run-panel__rejected">
          <summary>Previously rejected ({rejected.length})</summary>
          <ol className="plain-list rejected-list" aria-label="Previously rejected resolutions">
            {rejected.map((r, i) => (
              <li key={i}><strong>{r.rootCause}</strong>{r.reason && <em> — “{r.reason}”</em>}</li>
            ))}
          </ol>
        </details>
      )}
      {mode === null && (
        <div className="row run-panel__actions">
          <Button variant="primary" disabled={action.busy} onClick={() => choose('confirm')}>Yes — issue resolved</Button>
          <Button disabled={action.busy} onClick={() => choose('reject')}>No — still not fixed</Button>
        </div>
      )}
      {mode !== null && (
        <form className="stack" onSubmit={submit} noValidate aria-label={mode === 'confirm' ? 'Confirm the resolution' : 'Reject the resolution'}>
          <div className="field">
            <label className="field__label" htmlFor={textId}>{mode === 'confirm' ? 'What did you do? (optional — stored with the incident)' : 'What is still wrong?'}</label>
            <textarea
              id={textId} value={text} disabled={action.busy} rows={mode === 'confirm' ? 2 : 3} autoFocus
              placeholder={mode === 'confirm' ? 'e.g. Replaced the fan assembly; temperature back to normal.' : 'Describe what you tried and what you still observe: error codes, noises, readings…'}
              aria-invalid={missing || undefined} aria-describedby={missing ? `${textId}-error` : undefined}
              onChange={(e) => setText(e.target.value)}
            />
            {missing && <p id={`${textId}-error`} className="field__error">Describe what is still wrong so the agent can analyse again.</p>}
          </div>
          {mode === 'reject' && <FileAttachments files={files} onChange={setFiles} disabled={action.busy} />}
          <div className="row run-panel__actions">
            <Button type="submit" variant="primary" disabled={action.busy}>
              {mode === 'confirm' ? (action.busy ? 'Closing…' : 'Confirm & close incident') : (action.busy ? 'Re-analysing…' : 'Analyse again')}
            </Button>
            {mode === 'reject' && <Button variant="special" disabled={action.busy} onClick={() => setEscalating(true)}>Contact machine builder</Button>}
            <Button disabled={action.busy} onClick={() => choose(null)}>Back</Button>
          </div>
        </form>
      )}
      <ActionError error={action.error} />
      <EscalationDialog open={escalating} runId={run.runId} onClose={() => setEscalating(false)} />
    </RunPanel>
  )
}

/* ── awaiting_recommendation_review ─────────────────────────────────────── */

export function RecommendationPanel({ run }) {
  const [message, setMessage] = useState('')
  const action = useAction()
  const { builder, summary, actions = [] } = run.data
  const reply = (choice) => action.run(() => runs.replyToRecommendation(run.runId, { action: choice, message, recommendationId: run.data.recommendationId }))

  return (
    <Card headingLevel={3} title={`Recommendation from ${builder}`} className="panel panel--success">
      <div className="stack">
        <p>{summary}</p>
        <div>
          <h4 className="panel__subtitle">Action items</h4>
          <ol className="action-items">{actions.map((a) => <li key={a}>{a}</li>)}</ol>
        </div>
        <TextField label="Message to the machine builder (optional)" value={message} onChange={setMessage} disabled={action.busy} />
        <ActionError error={action.error} />
        <div className="row">
          <Button variant="primary" disabled={action.busy} onClick={() => reply('resolved')}>Resolved</Button>
          <Button disabled={action.busy} onClick={() => reply('still_failing')}>Still failing</Button>
          <Button disabled={action.busy} onClick={() => reply('escalate')}>Escalate to direct contact</Button>
        </div>
      </div>
    </Card>
  )
}

/* ── awaiting_operator_approval ─────────────────────────────────────────── */

function ItemList({ items, empty }) {
  if (!items?.length) return <p className="muted">{empty}</p>
  return <ul className="plain-list">{items.map((i) => <li key={i.label}>{i.label}<SharedEntities entities={i.entities} /></li>)}</ul>
}

/** What the machine builder may access at this factory now, read from the gateway when shown and on request. */
function BuilderAccess({ builderId, builder }) {
  const [key, setKey] = useState(0)
  const result = useData('dataspace', 'getPeerCapabilities', [builderId], { enabled: !!builderId, refreshKey: key })
  if (!builderId) return null
  return (
    <section aria-label="The machine builder's current access" className="stack">
      <div className="row">
        <h4 className="panel__subtitle">What {builder || 'the machine builder'} may access here now</h4>
        <Button size="sm" onClick={() => setKey((k) => k + 1)} disabled={result.status === 'loading'}>Refresh</Button>
      </div>
      {result.status === 'error' ? (
        <p className="muted" role="status">The current access could not be read from the gateway ({result.error?.message}). You can still decide.</p>
      ) : result.data ? (
        <ul className="plain-list">
          {result.data.here.map((c) => (
            <li key={c.capability} data-capability={c.capability}>
              {capabilityLabel(c.capability)} <span className="mono muted">{c.capability}</span> <StatusBadge kind="policy" value={c.status} />
            </li>
          ))}
        </ul>
      ) : <p className="muted">Reading the current access…</p>}
    </section>
  )
}

/** The data category that holds other entities than the machine: the gateway's name, and the demo's. */
const isRelated = (item) => ['twin:adjacents', 'adjacent'].includes(item.category)

export function ApprovalPanel({ run }) {
  const [note, setNote] = useState('')
  const action = useAction()
  const { builder, text, tier, requested, withinTier, needsApproval } = run.data
  const asksForRelated = requested?.some(isRelated)
  const related = useData('runs', 'getRelatedEntities', [run.runId], { enabled: !!asksForRelated })
  const named = (items) => items?.map((i) => (isRelated(i) ? { ...i, entities: related.data?.entities } : i))
  const decide = (approved) => action.run(() => runs.approveDataRequest(run.runId, { approved, note, requestId: run.data.requestId }))

  return (
    <Card headingLevel={3} title="Data request needs your approval" className="panel panel--warning">
      <div className="stack">
        <p><strong>{builder}</strong> asks: “{text}”</p>
        <div className="approval-grid">
          <section aria-label="Requested data">
            <h4 className="panel__subtitle">Requested</h4>
            <ItemList items={named(requested)} empty="Nothing." />
            {asksForRelated && (related.status === 'error' || (related.data && !related.data.entities)) && (
              <p className="muted" role="status">The linked entities could not be listed. You can still decide.</p>
            )}
          </section>
          <section aria-label="Within the sharing tier">
            <h4 className="panel__subtitle">Within {tier}, sent automatically</h4>
            <ItemList items={withinTier} empty="Nothing." />
          </section>
          <section aria-label="Needs approval">
            <h4 className="panel__subtitle">Beyond the tier, sent only if you approve</h4>
            <ItemList items={needsApproval} empty="Nothing." />
          </section>
        </div>
        <BuilderAccess builderId={run.escalation?.recipient?.id} builder={builder} />
        <TextField label="Note to the machine builder (optional)" value={note} onChange={setNote} disabled={action.busy} />
        <ActionError error={action.error} />
        <div className="row">
          <Button variant="primary" disabled={action.busy} onClick={() => decide(true)}>Approve and send</Button>
          <Button disabled={action.busy} onClick={() => decide(false)}>Decline</Button>
        </div>
      </div>
    </Card>
  )
}

/* ── awaiting_machine_builder ───────────────────────────────────────────── */

export function WaitingPanel({ run }) {
  return (
    <Card headingLevel={3} title={`Waiting for ${run.data.builder ?? 'the machine builder'}`} className="panel panel--special">
      <p className="muted">
        Support request <span className="mono">{run.escalationRef}</span> sent. Replies, requests and recommendations appear in the conversation.
      </p>
      <EscalationDelivery run={run} />
    </Card>
  )
}

const DELIVERY_POLL_MS = 3000
const SENT_KINDS = { files: 'Machine data', request: 'Incident' }

/** Delivery of what the escalation sent. Read here, as the run's stream doesn't carry it. */
function EscalationDelivery({ run }) {
  const polled = useData('runs', 'getOutboxStatus', [run.runId], { refreshMs: DELIVERY_POLL_MS })
  const current = (polled.data ?? run.outbox ?? []).filter((o) => SENT_KINDS[o.kind])
  if (current.length === 0) return null
  return (
    <ul className="plain-list stack" aria-label="Delivery of the escalation">
      {current.map((o) => (
        <li key={o.messageId} className="row">
          <span>{SENT_KINDS[o.kind]}</span>
          <StatusBadge kind="delivery" value={o.status} />
          {o.error && <span className="muted">{o.error}</span>}
        </li>
      ))}
    </ul>
  )
}

/* ── Final states ───────────────────────────────────────────────────────── */

const OUTCOME_TITLES = {
  completed: 'Completed',
  failed: 'The run failed',
  stopped: 'Stopped',
  mb_closed: 'Closed by the machine builder',
}

export function OutcomePanel({ run, onArchived }) {
  const [dialog, setDialog] = useState(null)
  const { navigate } = useRoute()
  const notify = useToast()
  const { data, status } = run
  const title = status === 'mb_closed' && data.recordedBy === 'operator' ? 'Closed by the machine builder (recorded by you)' : OUTCOME_TITLES[status]

  async function archive() {
    await runs.archiveRun(run.runId)
    notify(run.incidentId != null ? `Run archived as incident #${run.incidentId}; see the incident history.` : 'Run archived; see the incident history.', 'success')
    onArchived?.()
    navigate(paths.incidents())
  }

  return (
    <Card headingLevel={3} title={title} className={`panel panel--${status === 'failed' ? 'danger' : status === 'completed' ? 'success' : 'neutral'}`}>
      <div className="stack">
        {status === 'completed' && (
          <>
            <dl className="details">
              <dt>Root cause</dt><dd>{data.rootCause}</dd>
              <dt>Resolution</dt><dd>{data.recommendedAction}</dd>
              {data.resolvedBy && <><dt>Recommended by</dt><dd>{data.resolvedBy}</dd></>}
              {data.confidence != null && <><dt>Confidence</dt><dd><ConfidenceMeter value={data.confidence} label="" /></dd></>}
            </dl>
            <p>The incident was logged{run.incidentId != null && <> as incident #{run.incidentId}</>}.</p>
          </>
        )}
        {status === 'failed' && <p className="form-error">{data.error}</p>}
        {status === 'stopped' && (
          <dl className="details">
            <dt>Reason</dt><dd>{data.reason}</dd>
            {data.outcome && <><dt>Outcome</dt><dd>{outcomeDescription(data.outcome)}</dd></>}
            {data.closePending && (
              <>
                <dt>Machine builder</dt>
                <dd role="status">Not told yet that this is closed: {data.closeProblem}. It is tried again, and the run can be archived once it has gone out.</dd>
              </>
            )}
          </dl>
        )}
        {status === 'mb_closed' && (
          <dl className="details">
            <dt>Outcome</dt><dd>{outcomeDescription(data.outcome)}</dd>
            <dt>Reason</dt><dd>{data.reason}</dd>
          </dl>
        )}
        {run.escalation && !run.reopenable && <p className="muted">This run cannot be reopened.</p>}
        <div className="row">
          {run.reopenable && <Button variant="primary" onClick={() => setDialog('reopen')}>Reopen…</Button>}
          <Button onClick={() => setDialog('archive')}>Archive…</Button>
        </div>
      </div>
      <ConfirmDialog
        open={dialog === 'reopen'} title="Reopen this run?" confirmLabel="Reopen"
        onConfirm={() => runs.reopenRun(run.runId)} onClose={() => setDialog(null)}
      >
        <p>The run returns to waiting for the machine builder and the conversation continues.</p>
      </ConfirmDialog>
      <ConfirmDialog
        open={dialog === 'archive'} title="Archive this run?" confirmLabel="Archive"
        onConfirm={archive} onClose={() => setDialog(null)}
      >
        <p>The run leaves the active list and becomes an incident in the incident history.</p>
      </ConfirmDialog>
    </Card>
  )
}

/** The panel for the run's current state, or nothing while it runs. */
export function StatePanel({ run, onArchived }) {
  switch (run.status) {
    case 'awaiting_input': return <ClarificationPanel run={run} />
    case 'awaiting_confirmation': return <ResolutionPanel run={run} />
    case 'awaiting_recommendation_review': return <RecommendationPanel run={run} />
    case 'awaiting_operator_approval': return <ApprovalPanel run={run} />
    case 'awaiting_machine_builder': return <WaitingPanel run={run} />
    case 'completed':
    case 'failed':
    case 'stopped':
    case 'mb_closed':
      return <OutcomePanel run={run} onArchived={onArchived} />
    default: return null
  }
}
