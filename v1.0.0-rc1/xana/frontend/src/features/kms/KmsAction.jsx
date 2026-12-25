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
import { useEffect, useRef, useState } from 'react'
import { kms } from '../../data'
import { Button, Dialog, StatusBadge } from '../../ui/components'
import { formatTime } from '../../ui/format'
import '../flink/flink.css'

/** How often a running action is read again. */
export const ACTION_POLL_MS = import.meta.env.MODE === 'test' ? 20 : 1500

/** How many of the newest log lines a running action shows. */
export const TAIL_LINES = 12

export const VALIDATION = 'Validation (Flink)'
const IMPORT_COUNTS = [['entities', 'Entities'], ['create', 'Create'], ['update', 'Update']]

/** "name version" of a package reference, or a dash. */
export const label = (p) => (p ? [p.name, p.version].filter(Boolean).join(' ') || 'A package' : '—')
export const short = (digest) => (digest ? `${digest.slice(0, 19)}…` : '—')

export function Digest({ digest }) {
  return <span className="mono" title={digest ?? undefined}>{short(digest)}</span>
}

/** What an action of the record did, in words. */
export function describeAction(a) {
  const what = { deploy: `Deploy to ${VALIDATION}`, undeploy: `Undeploy from ${VALIDATION}`, import: 'Import into the Data Explorer', remove: 'Removed from the list', verify: 'Verify' }[a.action] ?? a.action
  return `${a.dryRun ? 'Dry run: ' : ''}${what}`
}

const VERIFICATION_TEXT = {
  verifying: 'Verifying…', verified: 'Verified', rejected: 'Rejected', unverified: 'Not verified yet', failed: 'Verify failed',
}

/** Whether a package may be deployed or imported, and if not, why: a rejected one never, one being checked not yet. */
export function blockedBy(verification) {
  if (verification?.status === 'rejected') return 'The verification rejected this package.'
  if (verification?.status === 'verifying') return 'The package is still being verified.'
  return null
}

const PACKAGE_STATUS = {
  preparing: 'Preparing…', ready: 'Ready to deploy', rejected: 'Rejected', not_prepared: 'Not prepared', failed: 'Prepare failed',
}

/**
 * A package's status in the list: its verification and its build for the deployer's current build key, checked and
 * made once at upload (and again by XANA when the deployer's build changes).
 */
export function packageStatus(p) {
  const v = p.verification?.status
  const prep = p.preparation?.status
  if (v === 'rejected') return { status: 'rejected', message: null }
  if (v === 'verifying' || prep === 'preparing') return { status: 'preparing', message: null }
  if (prep === 'ready') return { status: 'ready', message: null }
  if (prep === 'failed') return { status: 'failed', message: p.preparation.message }
  if (v === 'failed') return { status: 'failed', message: p.verification.message }
  return { status: 'not_prepared', message: null }
}

export function PackageStatus({ pkg }) {
  const { status, message } = packageStatus(pkg)
  return (
    <span data-testid="kms-status" data-status={status}>
      {PACKAGE_STATUS[status]}
      {message && <span className="muted">{`: ${message}`}</span>}
    </span>
  )
}

/** A package's verification against the deployer's SemForge SDK, checked once at upload. */
export function VerificationStatus({ verification }) {
  if (!verification) return null
  const { status, message } = verification
  return (
    <span data-testid="kms-verification" data-status={status}>
      {VERIFICATION_TEXT[status] ?? status}
      {status === 'failed' && message && <span className="muted">{`: ${message}`}</span>}
    </span>
  )
}

/** The problems a rejecting verification found. */
export function Problems({ verification }) {
  const problems = verification?.problems ?? []
  if (verification?.status !== 'rejected' || problems.length === 0) return null
  return (
    <ul className="flink__problems" data-testid="kms-problems">
      {problems.map((p, i) => (
        <li key={i}>{`${p.severity ? `${p.severity}: ` : ''}${p.message}${p.file ? ` (${p.file})` : ''}`}</li>
      ))}
      {verification.truncated && <li className="muted">{'… and more: the verify Job’s log lists them all.'}</li>}
    </ul>
  )
}

/**
 * Starts an action and reads it again until it has finished. Each action is started once per component, even when
 * React runs the effect twice (StrictMode): starting it is a Job in the platform, not a read.
 */
function useAction(body, pollMs) {
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState(null)
  const started = useRef(new Map())
  const key = body ? JSON.stringify(body) : null
  useEffect(() => {
    if (!key) return undefined
    let cancelled = false
    let timer = null
    setAnswer(null)
    setError(null)
    const poll = async (job) => {
      try {
        const next = await kms.getAction(job)
        if (cancelled) return
        setAnswer(next)
        if (next.state !== 'finished') timer = setTimeout(() => poll(job), pollMs)
      } catch (err) {
        if (!cancelled) setError(err)
      }
    }
    if (!started.current.has(key)) started.current.set(key, kms.startAction(JSON.parse(key)))
    started.current.get(key).then((action) => {
      if (cancelled) return
      setAnswer(action)
      timer = setTimeout(() => poll(action.job), pollMs)
    }, (err) => { if (!cancelled) setError(err) })
    return () => { cancelled = true; clearTimeout(timer) }
  }, [key, pollMs])
  return { answer, error }
}

/** The dry run of an action and, once it succeeded, a button that starts the action itself. */
export function DryRun({ request, pollMs = ACTION_POLL_MS, confirmLabel, onConfirm, onCancel }) {
  const dry = useAction({ ...request, dryRun: true }, pollMs)
  const done = dry.answer?.state === 'finished'
  return (
    <section aria-label="Dry run" className="stack">
      <h3 className="flink__subheading">Dry run</h3>
      {dry.error && <p className="flink__error" role="alert">{dry.error.message}</p>}
      {!dry.error && !done && <Running answer={dry.answer} />}
      {dry.answer && <Log answer={dry.answer} />}
      {done && <Outcome answer={dry.answer} dryRun />}
      <div className="row">
        {onCancel && <Button variant="ghost" onClick={onCancel}>Cancel</Button>}
        <Button variant="primary" disabled={!(done && dry.answer.outcome === 'succeeded')} onClick={onConfirm}>{confirmLabel}</Button>
      </div>
    </section>
  )
}

/** The action itself: its steps, its outcome once it has ended, and its log on request. */
export function Progress({ request, pollMs = ACTION_POLL_MS, onFinished }) {
  const real = useAction({ ...request, dryRun: false }, pollMs)
  const finished = real.answer?.state === 'finished'
  useEffect(() => { if (finished) onFinished?.(real.answer) }, [finished]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section aria-label="Progress" className="stack">
      <h3 className="flink__subheading">Progress</h3>
      {real.error && <p className="flink__error" role="alert">{real.error.message}</p>}
      {real.answer && <Steps answer={real.answer} />}
      {real.answer && <Log answer={real.answer} />}
      {real.answer?.deployed && !finished && <CatchingUp answer={real.answer} />}
      {finished ? <><CaughtUp answer={real.answer} /><Outcome answer={real.answer} /></> : !real.error && <Running answer={real.answer} />}
    </section>
  )
}

/** A deploy whose validation runs the new package already; its re-snapshot and catch-up go on in the same Job. */
function CatchingUp({ answer }) {
  const step = answer.resync
  return (
    <p className="row" role="status" data-testid="kms-catching-up">
      <strong>Deployed, catching up</strong>
      {step && <span className="muted">{`Step ${step.step} of ${step.steps}: ${step.name}`}</span>}
      <span className="muted">The validation runs the new package; other actions wait until the data has been sent again.</span>
    </p>
  )
}

/** After a deploy that reported itself deployed: whether its catch-up ended well. */
function CaughtUp({ answer }) {
  if (!answer.deployed) return null
  const ok = (answer.outcome ?? answer.result?.outcome) === 'succeeded'
  return <p data-testid="kms-caught-up"><strong>{ok ? 'Deployed and caught up' : 'Deployed, catch-up failed'}</strong></p>
}

/**
 * The deployer's log, above the outcome (its messages say "see the log above"). Closed while
 * all goes well, open by itself once the action has not succeeded: the reason is in it.
 */
function Log({ answer }) {
  if (!answer.log?.length) return null
  const failed = answer.state === 'finished' && (answer.outcome ?? answer.result?.outcome) !== 'succeeded'
  return (
    <details open={failed || undefined} key={failed ? 'failed' : 'running'}>
      <summary>Log</summary>
      <pre className="flink__log" data-testid="kms-log">{answer.log.join('\n')}</pre>
    </details>
  )
}

const DECISION_TEXT = {
  unchanged: 'Unchanged: re-applies the release if the validation runs all its tasks, else replaces it.',
  replace: 'Replaces the running validation: its alerts are raised again.',
  first: 'First deploy: no validation runs yet.',
}

/**
 * Before a deploy: what it does, known at once for a prepared package (its build's fingerprint against the running
 * one); Deploy needs no dry run, which stays an option.
 */
function Instant({ instant, confirmLabel, onConfirm, onDryRun, onCancel }) {
  const text = instant.ready
    ? DECISION_TEXT[instant.decision] ?? 'The deployer decides whether the validation is replaced.'
    : 'Not prepared: the deployer checks and builds the package first, so this deploy takes longer.'
  return (
    <section aria-label="Before deploying" className="stack">
      <p data-testid="kms-instant-decision">{text}</p>
      <div className="row">
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button variant="ghost" onClick={onDryRun}>Dry run</Button>
        <Button variant="primary" onClick={onConfirm}>{confirmLabel}</Button>
      </div>
    </section>
  )
}

/**
 * A dialog for one action: the dry run first, then (after confirming) the action itself. With `instant`
 * (`{ ready, decision }`, a deploy) the decision is shown at once and the dry run is an option. `request` is
 * `{ target, action, digest }`; `holds` says what the action changes.
 */
export function ActionDialog({ title, request, holds, confirmLabel, instant, pollMs = ACTION_POLL_MS, onClose }) {
  const [confirmed, setConfirmed] = useState(false)
  const [finished, setFinished] = useState(false)
  const [dryRun, setDryRun] = useState(!instant)
  const footer = confirmed ? <Button onClick={onClose}>{finished ? 'Close' : 'Close (the action goes on)'}</Button> : null
  return (
    <Dialog open title={title} onClose={onClose} footer={footer}>
      <div className="stack" data-testid="kms-dialog">
        {holds && <p data-testid="kms-holds">{holds}</p>}
        {confirmed && <Progress request={request} pollMs={pollMs} onFinished={() => setFinished(true)} />}
        {!confirmed && dryRun && <DryRun request={request} pollMs={pollMs} confirmLabel={confirmLabel} onConfirm={() => setConfirmed(true)} onCancel={onClose} />}
        {!confirmed && !dryRun && (
          <Instant instant={instant} confirmLabel={confirmLabel} onConfirm={() => setConfirmed(true)} onDryRun={() => setDryRun(true)} onCancel={onClose} />
        )}
      </div>
    </Dialog>
  )
}

/** Milliseconds since `since`, counted on every second. */
function useElapsed(since) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const start = since ? Date.parse(since) : NaN
  return Number.isNaN(start) ? 0 : Math.max(0, now - start)
}

function formatElapsed(ms) {
  const s = Math.floor(ms / 1000)
  return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`
}

/**
 * A dry run or action that has not ended: how long it runs, its current step, and the newest lines of the Job's
 * log, read again on every poll. A big package's build runs for minutes in one step; this shows that it moves.
 */
function Running({ answer }) {
  const elapsed = formatElapsed(useElapsed(answer?.requestedAt))
  const steps = answer?.steps ?? []
  const waiting = !answer || answer.state === 'pending' || steps.length === 0
  const current = [...steps].reverse().find((s) => s.status === 'started') ?? steps.at(-1)
  const tail = (answer?.log ?? []).slice(-TAIL_LINES)
  return (
    <div className="stack" data-testid="kms-running">
      <div className="row">
        {/* No live region: the time changes every second; the outcome is announced once it comes. */}
        <div className="state state--loading">
          <span className="spinner" aria-hidden="true" />
          <span>{waiting ? `Waiting for the deployer to start for ${elapsed}` : `Running for ${elapsed}`}</span>
        </div>
        {!waiting && current && <span className="muted">{`Step ${current.step}`}</span>}
      </div>
      {tail.length > 0 && (
        <pre className="flink__log flink__tail" data-testid="kms-tail" aria-label="Newest log lines">{tail.join('\n')}</pre>
      )}
    </div>
  )
}

function Steps({ answer }) {
  if (!answer.steps?.length) return <p className="muted">{answer.state === 'pending' ? 'Waiting for the deployer to start…' : ''}</p>
  return (
    <ol className="flink__steps" data-testid="kms-steps">
      {answer.steps.map((s) => (
        <li key={s.step} className="row">
          <StatusBadge kind="kmsStep" value={s.status} />
          <span>{s.step}</span>
          {s.reason && <span className="muted">{s.reason}</span>}
        </li>
      ))}
    </ol>
  )
}

function Outcome({ answer, dryRun = false }) {
  const r = answer.result ?? {}
  const outcome = answer.outcome ?? r.outcome ?? 'failed'
  return (
    <div className="stack" data-testid={dryRun ? 'kms-dry-run' : 'kms-result'}>
      <div className="row">
        <StatusBadge kind="kmsOutcome" value={outcome} />
        {outcome !== 'succeeded' && r.step && <span>{`in step ${r.step}`}</span>}
        {r.message && <span className="muted">{r.message}</span>}
      </div>
      {outcome === 'busy' && r.lease?.holder && (
        <p>{`Another action holds this target: ${r.lease.holder}${r.lease.since ? ` since ${formatTime(r.lease.since)}` : ''}.`}</p>
      )}
      {r.model && (
        <dl className="flink__facts">
          {IMPORT_COUNTS.map(([key, name]) => <div key={key}><dt>{name}</dt><dd data-testid={`kms-count-${key}`}>{r.model[key] ?? 0}</dd></div>)}
        </dl>
      )}
      {r.validation?.decision && (
        <p data-testid="kms-decision">
          {r.validation.decision === 'unchanged'
            ? 'Unchanged: the running validation already runs this package and keeps running.'
            : dryRun && answer.action === 'deploy' ? 'Replace: the validation job is replaced and the data is sent again.' : 'The validation job was replaced.'}
        </p>
      )}
    </div>
  )
}
