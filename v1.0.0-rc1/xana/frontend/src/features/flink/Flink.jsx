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
import { Fragment, useState } from 'react'
import { useData } from '../../data/useData'
import { Button, Card, DataView, ErrorState, LoadingState, StatusBadge, Tabs } from '../../ui/components'
import { formatClock, formatTime, percent } from '../../ui/format'
import { paneReader, usePane } from '../../ui/panes'
import { ActionDialog, VALIDATION, label, short } from '../kms/KmsAction'
import FlinkLogs from './FlinkLogs'
import KmsPackages from './KmsPackages'
import { streamVerdict } from './verdict'
import './flink.css'

/** How often the area reads again while it is open. */
export const REFRESH_MS = 15_000

/** The panes of the Flink area, each with its own address: /flink#<id>. The first is the default. */
export const FLINK_PANES = [
  { id: 'health', label: 'Health' },
  { id: 'deployment', label: 'Deployment' },
  { id: 'logs', label: 'Logs' },
]

/** The pane the address names, or Health. */
export const paneOf = paneReader(FLINK_PANES.map((p) => p.id))

const number = (value) => (value == null ? '—' : Number(value).toLocaleString())
const gigabytes = (bytes) => (bytes == null ? '—' : `${(bytes / 1024 ** 3).toFixed(1)} GB`)

function duration(ms) {
  if (ms == null) return '—'
  const minutes = Math.floor(ms / 60_000)
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ${minutes % 60} min`
  return `${Math.floor(hours / 24)} d ${hours % 24} h`
}

function ReadAt({ at }) {
  if (!at) return null
  return <span className="muted">Read at <time dateTime={at}>{formatClock(at)}</time></span>
}

/** What a source could not read, said by the backend; nothing when it read everything. */
function Problems({ problems }) {
  if (!problems?.length) return null
  return (
    <ul className="flink__problems" data-testid="problems">
      {problems.map((p) => <li key={p} className="muted">{p}</li>)}
    </ul>
  )
}

/** A source that could not be read: its message, where it looked and what to check. */
function SourceError({ title, error, onRetry }) {
  return (
    <div className="stack">
      <ErrorState title={title} error={error} onRetry={onRetry} />
      {error?.details?.probe && <div className="muted mono" data-testid="probe">{error.details.probe}</div>}
      {error?.details?.hint && <div className="muted">{error.details.hint}</div>}
    </div>
  )
}

/* ── Cluster ────────────────────────────────────────────────────────────── */

/**
 * The Flink cluster, headed by the one verdict on stream processing (see streamVerdict): the overview's health, or
 * unhealthy with the error and the address tried while Flink can't be read.
 */
function Cluster({ result }) {
  const verdict = streamVerdict(result)
  const failed = result.status === 'error'
  return (
    <Card title="Cluster" className="flink__cluster">
      <div className="stack">
        {verdict && (
          <div className="row flink__summary">
            <Health health={verdict} />
            {!failed && <ReadAt at={result.data?.checkedAt} />}
          </div>
        )}
        {failed ? <Unread error={result.error} onRetry={result.retry} /> : <ClusterFacts result={result} />}
      </div>
    </Card>
  )
}

/** Flink could not be read: where it was looked for and what to check; the verdict above says why. */
function Unread({ error, onRetry }) {
  return (
    <div className="state state--error" role="alert">
      <p className="state__title">Could not read Flink</p>
      {error?.details?.probe && <div className="muted mono" data-testid="probe">{error.details.probe}</div>}
      {error?.details?.hint && <div className="muted">{error.details.hint}</div>}
      {onRetry && <Button onClick={onRetry}>Retry</Button>}
    </div>
  )
}

function ClusterFacts({ result }) {
  return (
    <DataView result={result} loadingLabel="Reading Flink…" errorTitle="Could not read Flink">
      {(o) => {
        const c = o.cluster
        return (
          <div className="stack">
            <dl className="flink__facts">
              <div><dt>Flink version</dt><dd>{o.version ?? '—'}</dd></div>
              <div>
                <dt>TaskManagers</dt>
                <dd data-testid="taskmanager-count">
                  {c.taskmanagers === 0 ? <StatusBadge kind="streamHealth" value="unhealthy" label="0" /> : c.taskmanagers}
                </dd>
              </div>
              <div><dt>Slots</dt><dd data-testid="slots">{`${c.slotsTotal} slots, ${c.slotsFree} free`}</dd></div>
              {c.deployments?.map((d) => (
                <div key={d.name}><dt>{d.name}</dt><dd>{[d.lifecycle, d.jobManager && `JobManager ${d.jobManager}`].filter(Boolean).join(', ') || '—'}</dd></div>
              ))}
            </dl>
            {c.taskmanagerList.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <caption className="visually-hidden">TaskManagers</caption>
                  <thead>
                    <tr><th scope="col">TaskManager</th><th scope="col">Slots</th><th scope="col">CPU</th><th scope="col">Memory</th></tr>
                  </thead>
                  <tbody>
                    {c.taskmanagerList.map((t) => (
                      <tr key={t.id} data-testid="taskmanager">
                        <th scope="row" className="mono">{t.id}</th>
                        <td>{`${t.slots ?? '—'} slots, ${t.freeSlots ?? '—'} free`}</td>
                        <td>{t.cpuCores ?? '—'}</td>
                        <td>
                          {gigabytes(t.memory.processBytes)}
                          <span className="muted"> · heap {gigabytes(t.memory.taskHeapBytes)}, managed {gigabytes(t.memory.managedBytes)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {c.pods?.length > 0 && (
              <ul className="flink__pods" aria-label="Flink pods">
                {c.pods.map((p) => (
                  <li key={p.name} className="row">
                    <StatusBadge kind="health" value={p.ready ? 'ok' : 'error'} label={p.ready ? 'Ready' : (p.phase ?? 'Not ready')} />
                    <span className="mono">{p.name}</span>
                    {p.restarts > 0 && <span className="muted">{`${p.restarts} restart${p.restarts === 1 ? '' : 's'}`}</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )
      }}
    </DataView>
  )
}

/* ── Jobs ───────────────────────────────────────────────────────────────── */

/** The verdict on stream processing, with its reason; shown once, in the Cluster section. */
function Health({ health }) {
  return (
    <div className="stack flink__health">
      <div className="row" data-testid="stream-health">
        <StatusBadge kind="streamHealth" value={health.status} label={`Stream processing: ${STREAM_HEALTH_LABEL[health.status]}`} />
      </div>
      {health.reason && <p data-testid="stream-health-reason">{health.reason}</p>}
    </div>
  )
}

/** Where the verdict on stream processing is: the Health pane. The Jobs section gives none of its own. */
function HealthLink() {
  return <a href="#health" className="muted" data-testid="health-link">Stream-processing health: see the Health pane</a>
}

const STREAM_HEALTH_LABEL = { healthy: 'Healthy', degraded: 'Degraded', unhealthy: 'Unhealthy' }

/** The worst backpressure of a running job, and on request its vertices. */
function useBackpressure(job, round) {
  return useData('streaming', 'getJobBackpressure', [job.id, { fresh: round > 0 }], {
    refreshMs: REFRESH_MS, refreshKey: round, enabled: job.state === 'RUNNING',
  })
}

function JobRow({ job, round, undeploy }) {
  const [open, setOpen] = useState(false)
  const pressure = useBackpressure(job, round)
  const running = job.state === 'RUNNING'
  const label = `Vertices of ${job.name}`
  return (
    <Fragment>
      <tr data-job={job.id}>
        <th scope="row">
          {job.name}
          {job.role && <span className="muted"> · {job.role === 'core' ? 'core' : 'validation'}</span>}
          <div className="muted mono flink__id">{job.id}</div>
          {undeploy && (
            <Button size="sm" variant="ghost" className="flink__job-action" aria-label={`Undeploy ${job.name}…`} onClick={undeploy}>
              Undeploy…
            </Button>
          )}
        </th>
        <td><StatusBadge kind="jobState" value={job.state} /></td>
        <td>{job.startTime ? formatTime(job.startTime) : '—'}</td>
        <td>{duration(job.durationMs)}</td>
        <td>
          {!running && <span className="muted">—</span>}
          {running && pressure.data && (
            <div className="row">
              <StatusBadge kind="backpressure" value={pressure.data.level} />
              <Button size="sm" variant="ghost" aria-label={label} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
                {open ? 'Hide' : 'Vertices'}
              </Button>
            </div>
          )}
          {running && !pressure.data && pressure.status === 'loading' && <span className="muted">Reading…</span>}
          {running && !pressure.data && pressure.status === 'error' && <span className="muted">{pressure.error?.message}</span>}
        </td>
      </tr>
      {open && pressure.data && (
        <tr className="flink__vertices-row">
          <td colSpan={5}>
            <table className="table table--compact">
              <caption>{label}</caption>
              <thead>
                <tr><th scope="col">Vertex</th><th scope="col">Parallelism</th><th scope="col">Backpressure</th><th scope="col">Backpressured</th><th scope="col">Busy</th></tr>
              </thead>
              <tbody>
                {pressure.data.vertices.map((v) => (
                  <tr key={v.id}>
                    <th scope="row" className="flink__vertex">{v.name}</th>
                    <td>{v.parallelism ?? '—'}</td>
                    <td><StatusBadge kind="backpressure" value={v.level} /></td>
                    <td>{v.ratio == null ? '—' : percent(v.ratio)}</td>
                    <td>{v.busyRatio == null ? '—' : percent(v.busyRatio)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </Fragment>
  )
}

/** The validation as the KMS deployer recorded it, and whether the operator may undeploy it. */
function useValidationPackage(round, revision) {
  const state = useData('kms', 'getKmsState', [], { refreshMs: REFRESH_MS, refreshKey: round + revision })
  const s = state.data
  if (!s?.enabled || !s.mayDeploy) return null
  return s.targets?.find((t) => t.target === 'validation')?.deployed ?? null
}

function Jobs({ result, round, revision = 0, onKmsChanged }) {
  const o = result.data
  const failed = result.status === 'error'
  const [undeploying, setUndeploying] = useState(null)
  const deployed = useValidationPackage(round, revision)
  const validationJob = o?.jobs.find((j) => j.role === 'validation')
  return (
    <Card title="Jobs" className="flink__jobs">
      {failed && (
        <div className="stack">
          <HealthLink />
          <SourceError title="Could not read Flink" error={result.error} onRetry={result.retry} />
        </div>
      )}
      {!failed && !o && <LoadingState label="Reading the jobs…" />}
      {!failed && o && (
        <div className="stack">
          <div className="row flink__summary">
            <HealthLink />
            <ReadAt at={o.checkedAt} />
          </div>
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Jobs</caption>
              <thead>
                <tr><th scope="col">Job</th><th scope="col">State</th><th scope="col">Started</th><th scope="col">Running for</th><th scope="col">Backpressure</th></tr>
              </thead>
              <tbody>
                {o.jobs.map((j) => (
                  <JobRow
                    key={j.id}
                    job={j}
                    round={round}
                    undeploy={deployed && j === validationJob ? () => setUndeploying(deployed) : null}
                  />
                ))}
              </tbody>
            </table>
          </div>
          {o.finishedJobs > 0 && (
            <p className="muted" data-testid="finished-jobs">{`${o.finishedJobs} earlier finished job${o.finishedJobs === 1 ? '' : 's'}, not listed`}</p>
          )}
          {deployed && !validationJob && (
            <p className="row" data-testid="validation-without-job">
              <span>{`The validation ${label(deployed)} is deployed but Flink runs no job of it.`}</span>
              <Button size="sm" variant="ghost" onClick={() => setUndeploying(deployed)}>Undeploy…</Button>
            </p>
          )}
          <Problems problems={o.problems} />
        </div>
      )}
      {undeploying && (
        <ActionDialog
          title={`Undeploy ${VALIDATION}`}
          request={{ target: 'validation', action: 'undeploy', digest: null }}
          holds={`Stops the validation job and removes ${label(undeploying)} (${short(undeploying.digest)}).`}
          confirmLabel="Undeploy"
          onClose={() => { setUndeploying(null); onKmsChanged?.(); result.retry?.() }}
        />
      )}
    </Card>
  )
}

/* ── Kafka ──────────────────────────────────────────────────────────────── */

const KAFKA_HEALTH_LABEL = { healthy: 'Healthy', degraded: 'Degraded' }
const kindOf = (c) => (c.kind === 'flink' ? 'Flink job' : 'Consumer group')

function Consumer({ consumer }) {
  return (
    <li className="row flink__consumer" data-testid="consumer">
      <StatusBadge kind="lag" value={consumer.behind ? 'behind' : 'current'} />
      <span>
        <strong>{consumer.name}</strong>
        <span className="muted"> · {kindOf(consumer)}{consumer.ambiguous ? ' (topic name ambiguous)' : ''}</span>
      </span>
      <span className="flink__lag">{number(consumer.lag)}</span>
    </li>
  )
}

/** One indicator for Kafka; the topics and their consumers on request. */
function Kafka({ round }) {
  const result = useData('streaming', 'getKafkaLag', [{ fresh: round > 0 }], { refreshMs: REFRESH_MS, refreshKey: round })
  if (result.status === 'error') {
    return (
      <Card title="Kafka" className="flink__lag-card">
        <div className="row" data-testid="kafka-health"><StatusBadge kind="streamHealth" value="unhealthy" label="Kafka: Unhealthy" /></div>
        <SourceError title="Could not read Kafka" error={result.error} onRetry={result.retry} />
      </Card>
    )
  }
  return (
    <Card title="Kafka" className="flink__lag-card">
      <DataView result={result} loadingLabel="Reading Kafka…" errorTitle="Could not read Kafka">
        {(l) => (
          <div className="stack">
            <div className="row flink__summary">
              <div className="row" data-testid="kafka-health">
                <StatusBadge kind="streamHealth" value={l.health.status} label={`Kafka: ${KAFKA_HEALTH_LABEL[l.health.status]}`} />
                <span className="muted">
                  {l.health.behind.length
                    ? `${l.health.behind.length} consumer${l.health.behind.length === 1 ? ' is' : 's are'} behind`
                    : `All consumers keep up, on ${l.topics.length} topics`}
                </span>
              </div>
              <ReadAt at={l.checkedAt} />
            </div>
            {l.health.behind.length > 0 && (
              <ul className="flink__consumers" aria-label="Consumers behind">
                {l.health.behind.map((b) => (
                  <li key={`${b.topic}:${b.kind}:${b.name}`} className="row flink__consumer" data-testid="behind">
                    <span><strong>{b.name}</strong><span className="muted">{` · ${kindOf(b)} on `}</span><span className="mono">{b.topic}</span></span>
                    <span className="flink__lag">{`${number(b.lag)} records`}</span>
                  </li>
                ))}
              </ul>
            )}
            <details className="flink__details">
              <summary>Topics and consumers</summary>
              <div className="stack">
                <p className="muted" data-testid="grace">
                  {`${l.topics.length} KafkaTopic resources, from ${l.bootstrap}. A consumer is behind when it lags at least ${number(l.grace.minRecords)} records `
                    + `behind where the topic ended ${l.grace.stalenessS} s earlier, in ${l.grace.samples} readings in a row; the lag shown is against the end now.`}
                </p>
                <ul className="flink__topics">
                  {l.topics.map((t) => (
                    <li key={t.topic} data-topic={t.topic} className="flink__topic">
                      <div className="row flink__topic-head">
                        <strong className="mono">{t.topic}</strong>
                        <span className="muted">{`${t.partitions} partition${t.partitions === 1 ? '' : 's'}, end offset ${number(t.endOffset)}`}</span>
                      </div>
                      {t.consumers.length === 0
                        ? <p className="muted">No consumer</p>
                        : <ul className="flink__consumers">{t.consumers.map((c) => <Consumer key={`${c.kind}:${c.name}`} consumer={c} />)}</ul>}
                    </li>
                  ))}
                </ul>
              </div>
            </details>
            <Problems problems={l.problems} />
          </div>
        )}
      </DataView>
    </Card>
  )
}

/**
 * Flink area in panes, each with its own address: Health (the Flink cluster headed by the one verdict on stream
 * processing, computed once by streamVerdict and shown nowhere else, and
 * Kafka's health with its topics and consumers on request), Deployment (the jobs with their backpressure, and KMS
 * packages; the KMS deployer's actions only for an operator allowed to) and Logs (each job's exceptions and restarts,
 * and the history of KMS actions). Each section loads and fails on its own; the area reads again every 15 seconds
 * while open.
 */
export default function Flink() {
  const [round, setRound] = useState(0)
  const [pane, choose] = usePane(paneOf)
  // Bumped when the validation is undeployed from its job, so the KMS section reads what it holds again.
  const [kmsRevision, setKmsRevision] = useState(0)
  const overview = useData('streaming', 'getFlinkOverview', [{ fresh: round > 0 }], { refreshMs: REFRESH_MS, refreshKey: round })
  const content = {
    health: (
      <div className="flink__top">
        <Cluster result={overview} />
        <Kafka round={round} />
      </div>
    ),
    deployment: (
      <div className="stack flink__sections">
        <Jobs result={overview} round={round} revision={kmsRevision} onKmsChanged={() => setKmsRevision((r) => r + 1)} />
        <KmsPackages round={round + kmsRevision} refreshMs={REFRESH_MS} />
      </div>
    ),
    logs: <FlinkLogs overview={overview} round={round + kmsRevision} refreshMs={REFRESH_MS} />,
  }
  return (
    <section className="page flink" aria-labelledby="page-title">
      <div className="page__header">
        <h1 id="page-title">Flink</h1>
        <Button size="sm" onClick={() => setRound((r) => r + 1)}>Read again</Button>
      </div>
      <Tabs label="Flink panes" value={pane} onChange={choose} tabs={FLINK_PANES.map((p) => ({ ...p, content: content[p.id] }))} />
    </section>
  )
}
