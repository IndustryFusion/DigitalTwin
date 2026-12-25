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
import { DataError } from '../../errors'
import { applyControls, currentControls } from './controls'

/**
 * Mock implementation of the `streaming` area: a Flink session cluster with Core Services and the SHACL
 * validation running (the validation restarted twice, with its exceptions), and the platform's Kafka topics. The development controls (`streaming`) stop either job,
 * take Flink or Kafka down, add backpressure and lag.
 */

export const FLINK_URL = 'http://flink-deployment-rest.iff.svc.cluster.local:8081'
export const KAFKA_BOOTSTRAP = 'my-cluster-kafka-bootstrap.iff.svc.cluster.local:9092'
export const CORE_ID = 'a1c3e5f7a1c3e5f7a1c3e5f7a1c3e5f7'
export const VALIDATION_ID = 'b2d4f6a8b2d4f6a8b2d4f6a8b2d4f6a8'
const OLD_ID = 'c3e5f7a9c3e5f7a9c3e5f7a9c3e5f7a9'
const GB = 2_621_440_000

const TOPICS = [
  'iff.alerts', 'iff.alerts.bulk', 'iff.ngsild-updates', 'iff.ngsild.attributes', 'iff.ngsild.attributes-insert',
  'iff.ngsild.entities', 'iff.ngsild.flink.constraint-table', 'iff.ngsild.public.entity', 'scorpio.entity', 'scorpio.registry',
]
const END = { 'iff.alerts': 56_683, 'iff.alerts.bulk': 2_880_273, 'iff.ngsild-updates': 14_619_284, 'iff.ngsild.attributes': 10_712_435,
  'iff.ngsild.attributes-insert': 41_022, 'iff.ngsild.entities': 165_976, 'iff.ngsild.flink.constraint-table': 9_120,
  'iff.ngsild.public.entity': 6_935_830, 'scorpio.entity': 6_802_490, 'scorpio.registry': 0 }
const GROUPS = { 'iff.alerts': ['alertakafkabridge'], 'iff.ngsild-updates': ['statekafkabridge'],
  'iff.ngsild.attributes': ['timescaledbkafkabridge'], 'iff.ngsild.entities': ['timescaledbkafkabridge'],
  'iff.ngsild.public.entity': ['debeziumBridgeGroup'], 'scorpio.entity': ['aio-runner'] }
const FLINK_READERS = { 'iff.alerts.bulk': ['Core Services'], 'iff.ngsild.attributes': ['Core Services', 'iff/shacl-validation'],
  'iff.ngsild.attributes-insert': ['Core Services'], 'iff.ngsild.flink.constraint-table': ['iff/shacl-validation'] }

const settings = () => ({ ...(currentControls().streaming ?? {}) })
const err = (kind, message, details) => new DataError('streaming', kind, message, details)
const ago = (ms) => new Date(Date.now() - ms).toISOString()

function job(id, name, state, role, startedMsAgo) {
  return { id, name, state, startTime: ago(startedMsAgo), durationMs: startedMsAgo, tasksTotal: role === 'core' ? 10 : 105,
    tasksRunning: state === 'RUNNING' ? (role === 'core' ? 10 : 105) : 0, role }
}

function healthOf(core, validation) {
  if (core !== 'RUNNING') return { status: 'unhealthy', reason: 'Core Services is not running.', core, validation }
  if (validation !== 'RUNNING') return { status: 'degraded', reason: 'SHACL validation is not running.', core, validation }
  return { status: 'healthy', reason: null, core, validation }
}

function overview() {
  const c = settings()
  if (c.flinkDown) throw err('unavailable', 'Flink can\'t be reached (ConnectError).', { probe: FLINK_URL, hint: 'Is the FlinkDeployment\'s JobManager running?' })
  const hour = 3_600_000
  const jobs = []
  jobs.push(job(VALIDATION_ID, 'iff/shacl-validation', c.validationStopped ? 'CANCELED' : 'RUNNING', 'validation', 1 * hour))
  jobs.push(c.coreStopped ? job(OLD_ID, 'Core Services', 'CANCELED', 'core', 30 * hour) : job(CORE_ID, 'Core Services', 'RUNNING', 'core', 2 * hour))
  const tm = (id, free) => ({ id, slots: 3, freeSlots: free, cpuCores: 1,
    memory: { processBytes: GB, flinkBytes: 1_723_858_944, taskHeapBytes: 593_494_005, managedBytes: 689_543_587, networkBytes: 172_385_896 } })
  return {
    checkedAt: new Date().toISOString(),
    flinkUrl: FLINK_URL,
    version: '1.20.4',
    cluster: {
      taskmanagers: 2, slotsTotal: 6, slotsFree: 2,
      taskmanagerList: [tm('flink-deployment-taskmanager-1-1', 1), tm('flink-deployment-taskmanager-1-2', 1)],
      deployments: [{ name: 'flink-deployment', lifecycle: 'STABLE', jobManager: 'READY' }],
      pods: [
        { name: 'flink-deployment-6f9c7d4b8-x2m4q', component: 'jobmanager', phase: 'Running', ready: true, restarts: 0 },
        { name: 'flink-deployment-taskmanager-1-1', component: 'taskmanager', phase: 'Running', ready: true, restarts: 0 },
        { name: 'flink-deployment-taskmanager-1-2', component: 'taskmanager', phase: 'Running', ready: true, restarts: 2 },
      ],
    },
    health: healthOf(jobs.find((j) => j.role === 'core').state, jobs.find((j) => j.role === 'validation').state),
    jobs,
    finishedJobs: 31,
    problems: [],
  }
}

function backpressure(jobId) {
  const c = settings()
  if (c.flinkDown) throw err('unavailable', 'Flink can\'t be reached (ConnectError).', { probe: FLINK_URL })
  if (![CORE_ID, VALIDATION_ID].includes(jobId)) throw err('not_found', 'Flink doesn\'t know this job.')
  const high = c.backpressure && jobId === CORE_ID
  const names = jobId === CORE_ID
    ? ['Source: Kafka Source -> Filter', 'Source: attributes_source -> Calc', 'EventTimeSessionWindows', 'GroupWindowAggregate -> ConstraintEnforcer', 'Filter -> Map -> Sink: Writer']
    : ['Source: attributes_source -> Calc', 'ChangelogNormalize -> Calc', 'Join -> Calc -> Sink: alerts']
  const vertices = names.map((name, i) => {
    const sink = name.includes('Sink')
    const level = high && i === 1 ? 'low' : high && sink ? 'high' : 'ok'
    return { id: `${jobId.slice(0, 8)}-${i}`, name, parallelism: 1, level,
      ratio: level === 'high' ? 0.9 : level === 'low' ? 0.2 : 0, busyRatio: level === 'high' ? 0.95 : 0.05 }
  })
  const order = { high: 0, low: 1, ok: 2, unknown: 3 }
  vertices.sort((a, b) => order[a.level] - order[b.level] || b.ratio - a.ratio)
  return { jobId, level: vertices[0].level, vertices, checkedAt: new Date().toISOString() }
}

/** The exception history of the validation job: two failures a little while ago, each of which restarted it. */
export const VALIDATION_EXCEPTION = {
  name: 'java.lang.IllegalStateException',
  message: 'Constraint record without an entity id',
  task: 'Join -> Calc -> Sink: alerts (1/1)',
}

function exceptionsOf(jobId) {
  const minutes = (n) => ago(n * 60_000)
  if (jobId !== VALIDATION_ID) return { restarts: 0, exceptions: [] }
  return {
    restarts: 2,
    exceptions: [
      {
        at: minutes(42), ...VALIDATION_EXCEPTION,
        stacktrace: `${VALIDATION_EXCEPTION.name}: ${VALIDATION_EXCEPTION.message}\n\tat org.example.validation.ConstraintJoin.processElement(ConstraintJoin.java:118)\n\tat org.apache.flink.streaming.runtime.tasks.StreamTask.invoke(StreamTask.java:931)`,
        location: '10.42.0.17:6122', taskmanager: 'flink-deployment-taskmanager-1-2', concurrent: 0,
      },
      {
        at: minutes(97), name: 'java.util.concurrent.TimeoutException', message: 'Heartbeat of TaskManager timed out.',
        stacktrace: 'java.util.concurrent.TimeoutException: Heartbeat of TaskManager timed out.\n\tat org.apache.flink.runtime.heartbeat.HeartbeatMonitorImpl.run(HeartbeatMonitorImpl.java:158)',
        task: 'Source: attributes_source -> Calc (1/1)', location: '10.42.0.18:6122', taskmanager: 'flink-deployment-taskmanager-1-1', concurrent: 1,
      },
    ],
  }
}

function jobExceptions(jobId, { limit = 10 } = {}) {
  const c = settings()
  if (c.flinkDown) throw err('unavailable', 'Flink can\'t be reached (ConnectError).', { probe: FLINK_URL, hint: 'Is the FlinkDeployment\'s JobManager running?' })
  const job = overview().jobs.find((j) => j.id === jobId)
  if (!job) throw err('not_found', 'Flink doesn\'t know this job.')
  const { restarts, exceptions } = exceptionsOf(jobId)
  return {
    jobId, name: job.name, state: job.state, restarts, exceptions: exceptions.slice(0, limit), truncated: exceptions.length > limit,
    checkedAt: new Date().toISOString(), problems: [],
  }
}

/** The backend's defaults: behind = at least 100 records, in 3 readings in a row, against the end of 30 s ago. */
export const GRACE = { minRecords: 100, samples: 3, stalenessS: 30 }

/** Core Services reads the heartbeat on iff.alerts.bulk with an offset metric a few seconds old: a small lag, not behind. */
function flinkLag(c, topic, name) {
  if (c.lag && name === 'iff/shacl-validation') return 340
  return topic === 'iff.alerts.bulk' ? 13 : 0
}

function kafkaLag() {
  const c = settings()
  if (c.kafkaDown) throw err('unavailable', 'Kafka can\'t be read (KafkaConnectionError).', { probe: KAFKA_BOOTSTRAP, hint: 'Is the Kafka cluster\'s bootstrap service reachable?' })
  const flinkRuns = (name) => !c.flinkDown && !(name === 'Core Services' && c.coreStopped) && !(name === 'iff/shacl-validation' && c.validationStopped)
  const topics = TOPICS.map((topic) => {
    const consumers = [
      ...(GROUPS[topic] ?? []).map((name) => ({ kind: 'group', name, lag: c.lag && topic === 'iff.alerts' ? 1250 : 0 })),
      ...(FLINK_READERS[topic] ?? []).filter(flinkRuns).map((name) => ({ kind: 'flink', name, lag: flinkLag(c, topic, name) })),
    ].map((consumer) => ({ ...consumer, behind: consumer.lag >= GRACE.minRecords }))
      .sort((a, b) => b.lag - a.lag || a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name))
    return { topic, partitions: 1, endOffset: END[topic], consumers }
  })
  const behind = topics.flatMap((t) => t.consumers.filter((x) => x.behind).map(({ kind, name, lag }) => ({ topic: t.topic, kind, name, lag })))
  const problems = c.flinkDown ? ['Flink can\'t be read, so its jobs\' lag isn\'t shown (ConnectError).'] : []
  return {
    checkedAt: new Date().toISOString(), bootstrap: KAFKA_BOOTSTRAP,
    health: { status: behind.length ? 'degraded' : 'healthy', behind }, grace: GRACE, topics, problems,
  }
}

export function createStreamingArea() {
  const withControls = (fn) => async (...args) => {
    await applyControls('streaming')
    return fn(...args)
  }
  return {
    getFlinkOverview: withControls(() => overview()),
    getJobBackpressure: withControls((jobId) => backpressure(jobId)),
    getJobExceptions: withControls((jobId, options) => jobExceptions(jobId, options)),
    getKafkaLag: withControls(() => kafkaLag()),
  }
}
