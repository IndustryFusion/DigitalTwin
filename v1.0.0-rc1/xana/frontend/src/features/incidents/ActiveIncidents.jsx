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

import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { runs } from '../../data'
import { useData } from '../../data/useData'
import { EntityRef, entityLabel } from '../../app/EntityRef'
import { Link, paths, useRoute } from '../../app/router'
import { Button, Card, DataView, EmptyState, StatusBadge, useToast } from '../../ui/components'
import { ConfirmDialog } from '../../ui/structured'
import { FINISHED_STATES } from './runModel'
import { useBuilderNames, useMachineNames } from '../../app/machineNames'
import { formatAge, triggeredBy } from '../../ui/format'
import { useRevealOnChange } from '../../app/reveal'
import { toneOf } from '../../ui/status'
import RunView from './RunView'
import './incidents.css'

export const LIST_REFRESH_MS = 5000

const runPath = (runId, machine) => (machine ? `${paths.run(runId)}?machine=${encodeURIComponent(machine)}` : paths.run(runId))

/** The runs a typed filter keeps: the machine ID contains the text, in any letter case. The URL's machine is exact. */
export function filterRuns(list, text, machine) {
  const wanted = text.trim()
  if (!wanted) return list
  if (machine && wanted === machine) return list.filter((r) => r.machineId === machine)
  const lower = wanted.toLowerCase()
  return list.filter((r) => r.machineId.toLowerCase().includes(lower))
}

/** Open runs, newest first, with a machine filter, the builder of escalated runs, and archive for finished ones. */
export function RunList({ selected, machine, refreshKey, onArchived }) {
  const [ownKey, setOwnKey] = useState(0)
  const result = useData('runs', 'listActiveRuns', [], { refreshMs: LIST_REFRESH_MS, refreshKey: `${refreshKey ?? ''}|${ownKey}` })
  const [text, setText] = useState(machine ?? '')
  const [archiving, setArchiving] = useState(null)
  const [problems, setProblems] = useState({})
  const filterId = useId()
  const notify = useToast()
  useEffect(() => { setText(machine ?? '') }, [machine])
  const filter = (list) => filterRuns(list, text, machine)
  const names = useMachineNames(result.data?.map((r) => r.machineId))
  const builders = useBuilderNames(result.data?.map((r) => r.machineId))

  async function archive(run) {
    try {
      await runs.archiveRun(run.runId)
      setProblems(({ [run.runId]: _, ...rest }) => rest)
      notify(run.incidentId != null ? `Run archived as incident #${run.incidentId}; see the incident history.` : 'Run archived; see the incident history.', 'success')
      setOwnKey((k) => k + 1)
      onArchived?.(run.runId)
    } catch (err) {
      setProblems((p) => ({ ...p, [run.runId]: err.message }))
    }
  }

  return (
    <Card title="Open runs" className="run-list">
      <div className="field run-list__filter">
        <label className="field__label" htmlFor={filterId}>Filter by machine</label>
        <input id={filterId} type="search" value={text} placeholder="Part of a machine ID" onChange={(e) => setText(e.target.value)} />
      </div>
      {machine && (
        <p className="filter-note">
          <span>Machine: <EntityRef id={machine} /></span>
          <Link to={paths.incidents()}>Clear filter</Link>
        </p>
      )}
      <DataView
        result={result}
        errorTitle="Could not load open runs"
        isEmpty={(list) => filter(list).length === 0}
        empty={text.trim() && !machine && result.data?.length ? (
          <EmptyState title="No active incidents match the filter.">
            <Button onClick={() => setText('')}>Clear filter</Button>
          </EmptyState>
        ) : (
          <EmptyState title={machine ? 'No open runs for this machine.' : 'No open runs.'}>
            <Link to={paths.newIncident(machine)} className="btn btn--primary btn--md">Start a new analysis</Link>
          </EmptyState>
        )}
      >
        {(list) => (
          <ul className="run-list__items">
            {filter(list).map((r) => (
              <li key={r.runId} className={`run-list__item toned toned--${toneOf('run', r.status)}`} data-status={r.status}>
                <Link to={runPath(r.runId, machine)} className="run-list__link" aria-current={selected === r.runId ? 'true' : undefined}>
                  <span className="run-list__issue" title={r.issue}>{r.issue}</span>
                  <span className="run-list__meta">
                    <span>{names[r.machineId] ? <><span data-testid="machine-name">{names[r.machineId]}</span> · {entityLabel(r.machineId)}</> : entityLabel(r.machineId)}</span>
                    <span>{r.incidentId != null ? `#${r.incidentId}` : 'No incident number yet'}</span>
                    <span>{formatAge(r.startedAt)}</span>
                    {triggeredBy(r.source) && <span data-testid="run-source">{triggeredBy(r.source)}</span>}
                    {(r.machineBuilder || builders[r.machineId]) && (
                      <span data-testid="run-builder">Machine builder: {r.machineBuilder?.name || builders[r.machineId] || r.machineBuilder?.id}</span>
                    )}
                  </span>
                </Link>
                <div className="run-list__side">
                  <StatusBadge kind="run" value={r.status} />
                  {FINISHED_STATES.includes(r.status) && (
                    <Button size="sm" onClick={() => setArchiving(r)} aria-label={`Archive: ${r.issue}`}>Archive…</Button>
                  )}
                </div>
                {problems[r.runId] && <p className="form-error run-list__problem" role="alert">Not archived: {problems[r.runId]}</p>}
              </li>
            ))}
          </ul>
        )}
      </DataView>
      <ConfirmDialog
        open={archiving != null} title="Archive this run?" confirmLabel="Archive"
        onConfirm={() => archive(archiving)} onClose={() => setArchiving(null)}
      >
        <p>The run moves to the incident history{archiving?.issue ? <>: “{archiving.issue}”</> : null}.</p>
      </ConfirmDialog>
    </Card>
  )
}

/** Machine ID and issue (both may be proposed); starts a run and opens its run view. */
export function NewIncidentForm({ machineId = '', issue: proposedIssue = '', onStarted }) {
  const [machine, setMachine] = useState(machineId)
  const [issue, setIssue] = useState(proposedIssue)
  const [missing, setMissing] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const machineRef = useRef(null)
  const issueRef = useRef(null)
  const ids = { machine: useId(), issue: useId() }

  useEffect(() => { (machineId ? issueRef : machineRef).current?.focus() }, [machineId])

  async function submit(e) {
    e.preventDefault()
    const next = { machine: !machine.trim(), issue: !issue.trim() }
    setMissing(next)
    if (next.machine) { machineRef.current?.focus(); return }
    if (next.issue) { issueRef.current?.focus(); return }
    setBusy(true)
    setError(null)
    try {
      const { runId } = await runs.startRun({ machineId: machine.trim(), issue: issue.trim() })
      onStarted(runId)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Card title="New incident" className="new-incident">
      <form onSubmit={submit} noValidate aria-busy={busy}>
        <fieldset className="plain-fieldset stack" disabled={busy}>
          <div className="field">
            <label className="field__label" htmlFor={ids.machine}>Machine ID</label>
            <input
              id={ids.machine} ref={machineRef} value={machine} onChange={(e) => setMachine(e.target.value)}
              aria-invalid={missing.machine || undefined} aria-describedby={`${ids.machine}-hint${missing.machine ? ` ${ids.machine}-error` : ''}`}
            />
            <p id={`${ids.machine}-hint`} className="muted field__hint">Entity ID, for example urn:ngsi-ld:Machine:press-brake-01, or the short name press-brake-01.</p>
            {missing.machine && <p id={`${ids.machine}-error`} className="field__error">Enter the machine ID.</p>}
          </div>
          <div className="field">
            <label className="field__label" htmlFor={ids.issue}>Issue</label>
            <textarea
              id={ids.issue} ref={issueRef} value={issue} onChange={(e) => setIssue(e.target.value)}
              aria-invalid={missing.issue || undefined} aria-describedby={missing.issue ? `${ids.issue}-error` : undefined}
            />
            {missing.issue && <p id={`${ids.issue}-error`} className="field__error">Describe the issue.</p>}
          </div>
          {error && <p className="form-error" role="alert">Could not start the analysis: {error.message}</p>}
          <div className="row">
            <Button type="submit" variant="primary">{busy ? 'Starting…' : 'Start analysis'}</Button>
            <Link to={paths.incidents()} className="btn btn--secondary btn--md">Cancel</Link>
          </div>
        </fieldset>
      </form>
    </Card>
  )
}

/** Active incidents area: open runs next to the selected run or the new-incident form. */
export default function ActiveIncidents() {
  const { params, query, navigate } = useRoute()
  const [refreshKey, setRefreshKey] = useState(0)
  const refreshList = useCallback(() => setRefreshKey((k) => k + 1), [])
  const creating = query.new === '1'
  const machine = !creating && query.machine ? query.machine : null
  const mainRef = useRef(null)
  useRevealOnChange(mainRef, creating ? 'new' : params.runId ?? '')

  function started(runId) {
    refreshList()
    navigate(paths.run(runId))
  }

  let main
  if (creating) main = <NewIncidentForm key={`${query.machine ?? ''}|${query.issue ?? ''}`} machineId={query.machine ?? ''} issue={query.issue ?? ''} onStarted={started} />
  else if (params.runId) main = <RunView key={params.runId} runId={params.runId} onStatusChange={refreshList} onArchived={refreshList} />
  else {
    main = (
      <div className="card"><div className="card__body">
        <EmptyState title="No run selected.">
          <p>Select a run in the list, or start a new analysis.</p>
        </EmptyState>
      </div></div>
    )
  }

  return (
    <section className="page" aria-labelledby="page-title">
      <div className="page__header">
        <h1 id="page-title">Active incidents</h1>
        {!creating && <Link to={paths.newIncident(machine)} className="btn btn--primary btn--md">New incident</Link>}
      </div>
      <div className="split">
        <div className="split__side"><RunList selected={params.runId} machine={machine} refreshKey={refreshKey} onArchived={refreshList} /></div>
        <div className="split__main" ref={mainRef}>{main}</div>
      </div>
    </section>
  )
}
