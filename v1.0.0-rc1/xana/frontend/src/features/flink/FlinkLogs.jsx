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
import { useData } from '../../data/useData'
import { Card, DataView, ErrorState, StatusBadge } from '../../ui/components'
import { formatTime } from '../../ui/format'
import { Digest, VALIDATION } from '../kms/KmsAction'

/** How many exceptions of a job and entries of the KMS history the pane shows. */
export const EXCEPTIONS_SHOWN = 10
export const HISTORY_SHOWN = 50

const ACTIONS = { deploy: `Deploy to ${VALIDATION}`, undeploy: `Undeploy from ${VALIDATION}`, import: 'Import into the Data Explorer' }
const describe = (e) => `${e.dryRun ? 'Dry run: ' : ''}${ACTIONS[e.action] ?? e.action}`

/** What a source could not read, said by the backend; nothing when it read everything. */
function Problems({ problems }) {
  if (!problems?.length) return null
  return (
    <ul className="flink__problems" data-testid="problems">
      {problems.map((p) => <li key={p} className="muted">{p}</li>)}
    </ul>
  )
}

/* ── A job's exceptions and restarts ─────────────────────────────────────── */

/** The job the pane shows: the operator's choice while Flink lists it, else the validation, else the first job. */
function useChosenJob(jobs) {
  const [chosen, setChosen] = useState(null)
  const listed = jobs.some((j) => j.id === chosen)
  const fallback = (jobs.find((j) => j.role === 'validation') ?? jobs[0])?.id ?? null
  return [listed ? chosen : fallback, setChosen]
}

function Exceptions({ exceptions }) {
  if (exceptions.length === 0) return <p className="muted" data-testid="no-exceptions">Flink holds no exception of this job.</p>
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="visually-hidden">Exceptions</caption>
        <thead>
          <tr><th scope="col">When</th><th scope="col">Exception</th><th scope="col">Task</th><th scope="col">Where</th></tr>
        </thead>
        <tbody>
          {exceptions.map((e, i) => (
            <tr key={`${e.at}:${i}`} data-testid="job-exception">
              <td>{e.at ? formatTime(e.at) : '—'}</td>
              <td>
                <div className="mono flink__exception">{e.name}</div>
                {e.message && <div>{e.message}</div>}
                {e.concurrent > 0 && <div className="muted">{`and ${e.concurrent} more at the same time`}</div>}
                {e.stacktrace && (
                  <details className="flink__details">
                    <summary>Stack trace</summary>
                    <pre className="flink__log">{e.stacktrace}</pre>
                  </details>
                )}
              </td>
              <td className="flink__vertex">{e.task ?? '—'}</td>
              <td>
                {e.location ?? '—'}
                {e.taskmanager && <div className="muted mono flink__id">{e.taskmanager}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function JobLog({ jobId, round, refreshMs }) {
  const result = useData('streaming', 'getJobExceptions', [jobId, { fresh: round > 0, limit: EXCEPTIONS_SHOWN }], {
    refreshMs, refreshKey: `${jobId}:${round}`,
  })
  return (
    <DataView result={result} loadingLabel="Reading the job's exceptions…" errorTitle="Could not read the job's exceptions">
      {(x) => (
        <div className="stack">
          <dl className="flink__facts">
            <div><dt>State</dt><dd><StatusBadge kind="jobState" value={x.state} /></dd></div>
            <div>
              <dt>Restarts</dt>
              <dd data-testid="job-restarts">{x.restarts == null ? '—' : x.restarts}</dd>
            </div>
          </dl>
          <Exceptions exceptions={x.exceptions} />
          {x.truncated && <p className="muted">{`Only the latest ${x.exceptions.length} are shown; Flink holds more.`}</p>}
          <Problems problems={x.problems} />
        </div>
      )}
    </DataView>
  )
}

function JobExceptions({ overview, round, refreshMs }) {
  const id = useId()
  const jobs = overview.data?.jobs ?? []
  const [jobId, choose] = useChosenJob(jobs)
  return (
    <Card title="Job exceptions and restarts" className="flink__job-log">
      {overview.status === 'error' && !overview.data && <ErrorState title="Could not read Flink" error={overview.error} onRetry={overview.retry} />}
      {overview.status !== 'error' && !overview.data && <p className="muted">Reading the jobs…</p>}
      {overview.data && jobs.length === 0 && <p className="muted">Flink runs no job.</p>}
      {jobId && (
        <div className="stack">
          <div className="field">
            <label className="field__label" htmlFor={id}>Job</label>
            <select id={id} value={jobId} onChange={(e) => choose(e.target.value)}>
              {jobs.map((j) => <option key={j.id} value={j.id}>{`${j.name} (${j.state.toLowerCase()})`}</option>)}
            </select>
          </div>
          <JobLog key={jobId} jobId={jobId} round={round} refreshMs={refreshMs} />
        </div>
      )}
    </Card>
  )
}

/* ── The history of KMS actions ──────────────────────────────────────────── */

function KmsHistory({ round, refreshMs }) {
  const result = useData('kms', 'listKmsHistory', [{ limit: HISTORY_SHOWN }], { refreshMs, refreshKey: round })
  return (
    <Card title="History of KMS actions" className="flink__kms-history">
      <div className="stack">
        <p className="muted" data-testid="kms-history-note">
          Every deploy, undeploy and import an operator asked for, also those refused or whose Job could not start; the latest 50.
        </p>
        <DataView result={result} loadingLabel="Reading the history of KMS actions…" errorTitle="Could not read the history of KMS actions">
          {(h) => {
            if (!h.enabled) return <p className="muted" data-testid="kms-history-off">{h.detail ?? 'KMS deployment is off in this XANA.'}</p>
            if (h.actions.length === 0) return <p className="muted">No package was deployed, undeployed or imported yet.</p>
            return (
              <div className="table-wrap">
                <table className="table">
                  <caption className="visually-hidden">History of KMS actions</caption>
                  <thead>
                    <tr>
                      <th scope="col">When</th><th scope="col">Who</th><th scope="col">Action</th>
                      <th scope="col">Package</th><th scope="col">Version</th><th scope="col">Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {h.actions.map((e) => (
                      <tr key={e.id} data-testid="kms-history-entry">
                        <td><time dateTime={e.at}>{formatTime(e.at)}</time></td>
                        <td>{e.operator}</td>
                        <td>{describe(e)}</td>
                        <td>{e.package?.name ?? (e.package?.digest ? <Digest digest={e.package.digest} /> : '—')}</td>
                        <td>{e.package?.version ?? '—'}</td>
                        <td>
                          <StatusBadge kind="kmsHistory" value={e.result} />
                          {e.reason && <div className="muted">{e.reason}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }}
        </DataView>
      </div>
    </Card>
  )
}

/**
 * The Logs pane of the Flink area: per job its exceptions and restarts from Flink's REST interface, and the history of
 * KMS actions (who deployed, undeployed or imported which package, when, and with what result).
 */
export default function FlinkLogs({ overview, round = 0, refreshMs = 0 }) {
  return (
    <div className="stack flink__sections">
      <JobExceptions overview={overview} round={round} refreshMs={refreshMs} />
      <KmsHistory round={round} refreshMs={refreshMs} />
    </div>
  )
}
