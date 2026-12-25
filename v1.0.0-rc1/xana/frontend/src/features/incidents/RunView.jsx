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

import { useMachineNames } from '../../app/machineNames'
import { useEffect, useRef, useState } from 'react'
import { runs } from '../../data'
import { useRun } from '../../data/useRun'
import { EntityRef } from '../../app/EntityRef'
import { Link, paths } from '../../app/router'
import { Button, ErrorState, LoadingState, StatusBadge, Tabs } from '../../ui/components'
import { ConfirmDialog } from '../../ui/structured'
import { formatTime, runSourceLabel } from '../../ui/format'
import { DecisionCard, HypothesisList } from './Analysis'
import Conversation, { useOutbox } from './Conversation'
import { MailboxBar, useUnseen } from './Mailbox'
import { StatePanel } from './panels'
import { isOpen } from './runModel'
import StepFeed from './StepFeed'

/** Run states in which the operator has to answer the panel at the end of the run view. */
export const NEEDS_INPUT = new Set(['awaiting_input', 'awaiting_confirmation', 'awaiting_operator_approval', 'awaiting_recommendation_review'])

export function RunHeader({ run, onShowInput }) {
  const [stopping, setStopping] = useState(false)
  const machineName = useMachineNames([run.machineId])[run.machineId]
  return (
    <header className="run-header" data-status={run.status}>
      <div className="run-header__title">
        <h2 id="run-title" className="run-header__id" aria-label={run.incidentId != null ? `Incident #${run.incidentId}` : 'New analysis'}>
          {run.incidentId != null ? `#${run.incidentId}` : 'New analysis'}
        </h2>
        {run.escalationRef && <span className="run-header__ref">{run.escalationRef}</span>}
        <span className="run-header__machine" title={run.machineId}>{run.machineId}</span>
        <span className="run-header__issue" title={run.issue}>{run.issue}</span>
        <StatusBadge kind="run" value={run.status} className="run-header__status" />
        {onShowInput && NEEDS_INPUT.has(run.status) && (
          <Button size="sm" variant="primary" className="run-header__input" onClick={onShowInput}>Your input is needed ↓</Button>
        )}
        {isOpen(run.status) && <Button size="sm" variant="danger" className="run-header__stop" onClick={() => setStopping(true)}>Stop run…</Button>}
      </div>
      <p className="run-header__meta">
        {machineName && <span data-testid="machine-name">{machineName} </span>}<EntityRef id={run.machineId} />
        <span aria-hidden="true"> · </span>Started by <span data-testid="run-source">{runSourceLabel(run.source)}</span>
        <span aria-hidden="true"> · </span><time dateTime={run.startedAt}>{formatTime(run.startedAt)}</time>
        <span aria-hidden="true"> · </span><span className="mono">{run.runId}</span>
      </p>
      <ConfirmDialog open={stopping} title="Stop this run?" confirmLabel="Stop run" variant="danger" onConfirm={() => runs.stopRun(run.runId)} onClose={() => setStopping(false)}>
        <p>The agent stops working on this run.{run.escalation && ' The conversation with the machine builder can be continued by reopening the run.'}</p>
      </ConfirmDialog>
    </header>
  )
}

function Diagnostics({ run }) {
  return (
    <div className="stack">
      <StepFeed steps={run.steps} running={run.status === 'running'} />
      <HypothesisList steps={run.steps} />
      <DecisionCard steps={run.steps} status={run.status} />
    </div>
  )
}

const NO_STEPS = []

/** The run's messages: the bar that opens them from every tab and in every state of the run. */
function RunMessages({ run, unseen, markSeen, open, onOpen }) {
  const deliveryOf = useOutbox(run)
  return (
    <MailboxBar steps={run.steps} builder={run.escalation.recipient?.name} issue={run.issue} escalation={run.escalation}
      unseen={unseen} markSeen={markSeen} open={open} onOpen={onOpen} deliveryOf={deliveryOf}
      requestId={run.outbox?.find((o) => o.kind === 'request')?.messageId} />
  )
}

/**
 * One run: header, its diagnostics (once escalated, diagnostics and the machine-builder conversation as tabs),
 * and at the end the panel for its current state, which the header's button jumps to when input is needed.
 */
export default function RunView({ runId, onStatusChange, onArchived }) {
  const { phase, run, connection, error, retry } = useRun(runId)
  const [tab, setTab] = useState('diagnostics')
  const escalatedBefore = useRef(null)
  const escalated = !!run?.escalation
  const { unseen, markSeen } = useUnseen(run?.escalation?.ref, run?.steps ?? NO_STEPS, escalated && tab === 'conversation')
  const unread = unseen.length
  const [messages, setMessages] = useState(null)
  const inputRef = useRef(null)
  const showInput = () => {
    const panel = inputRef.current
    if (!panel) return
    panel.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
    panel.focus({ preventScroll: true })
  }

  useEffect(() => {
    if (!run) return
    if (escalatedBefore.current === null) setTab(escalated ? 'conversation' : 'diagnostics')
    else if (escalated && !escalatedBefore.current) setTab('conversation')
    escalatedBefore.current = escalated
  }, [run, escalated])

  const status = run?.status
  useEffect(() => { if (status) onStatusChange?.(status) }, [status, onStatusChange])

  if (phase === 'error' && error?.kind === 'not_found') {
    return (
      <section className="card run-missing" aria-labelledby="run-title">
        <div className="card__body stack">
          <h2 id="run-title">This run is not active</h2>
          <p className="muted">Run <span className="mono">{runId}</span> does not exist or was archived.</p>
          <p><Link to={paths.history()}>Look for it in the incident history</Link></p>
        </div>
      </section>
    )
  }
  if (phase === 'error') return <ErrorState title="Could not load the run" error={error} onRetry={retry} />
  if (!run) {
    return connection === 'reconnecting'
      ? <p className="run-view__reconnecting" role="status">Connection lost. Reconnecting…</p>
      : <LoadingState label="Loading run…" />
  }

  return (
    <article className="run-view stack" aria-labelledby="run-title">
      <RunHeader run={run} onShowInput={showInput} />
      {connection === 'reconnecting' && <p className="run-view__reconnecting" role="status">Connection lost. Reconnecting…</p>}
      {escalated && <RunMessages run={run} unseen={unseen} markSeen={markSeen} open={messages} onOpen={setMessages} />}
      {escalated ? (
        <Tabs
          label="Run views"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: 'diagnostics', label: 'AI Diagnostics', content: <Diagnostics run={run} /> },
            {
              id: 'conversation',
              label: <>Incident Agent{unread > 0 && <span className="badge badge--special tab-badge">{unread} unread</span>}</>,
              content: <Conversation run={run} onOpenMessages={setMessages} />,
            },
          ]}
        />
      ) : <Diagnostics run={run} />}
      {/* As in the diagnostic flow itself: steps, hypotheses and decision first, then what the operator answers. */}
      <div ref={inputRef} id="run-input" className="run-view__input" tabIndex={-1}>
        <StatePanel run={run} onArchived={onArchived} />
      </div>
    </article>
  )
}
