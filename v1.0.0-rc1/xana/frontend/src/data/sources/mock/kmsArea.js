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
 * Mock implementation of the `kms` area, as the backend drives the platform's deployer Job: the validation holds
 * `example 0.9.0` and `example 1.0.0` is uploaded; importing a package's main model creates its entities the first
 * time and updates them after. An action advances one step each time it is read. The development controls (`kms`)
 * turn KMS deployment off, take the roles away, make a target busy or make an action on a target fail. Every deploy,
 * undeploy and import asked for goes into the history, as the backend keeps it: refused, failed or running until its
 * action ends; it starts with an earlier dry run and an undeploy refused to `kim`.
 */

export const ROLE = 'kms-admin'
export const IMPORT_ROLES = ['Factory-Admin', 'kms-admin']
export const OLD_DIGEST = `sha256:${'9'.repeat(64)}`
export const NEW_DIGEST = `sha256:${'1'.repeat(64)}`
/** An earlier dry run in the record. */
export const EARLIER_JOB = 'kms-xana-validation-deploy-mock-0000'
/** The refusal in the history: an undeploy asked for by an operator without kms-admin. */
export const REFUSED = { operator: 'kim', reason: 'Only an operator with the role kms-admin can deploy packages.' }
const HISTORY_ACTIONS = ['deploy', 'undeploy', 'import']
const STEPS = {
  deploy: ['lease', 'fetch', 'verify', 'deploy'], undeploy: ['lease', 'undeploy'], import: ['lease', 'fetch', 'verify', 'import'], verify: ['fetch', 'verify'],
}
const ALLOWED = ['validation:deploy', 'validation:undeploy', 'model:import', 'package:verify']
const SDK = { version: '0.1.0', id: '0123456789abcdef' }
// The deployer's build key; the control newBuild stands for a new deployer image (the packages are prepared again).
const BUILD = 'mock-build-1'
const NEW_BUILD = 'mock-build-2'
const currentBuild = () => (settings().newBuild ? NEW_BUILD : BUILD)
// A deploy's resync (a new package: 9 steps); the progress phases after the deployer reports it deployed.
const RESYNC = [
  'mark the validation degraded', 'stop the validation job and empty its topics', 'close the SHACL alerts', 'reset Core Services',
  'install the new package', "start the new package's validation job", 'trigger a complete re-snapshot',
  'wait until the re-snapshot is processed', 'end the degraded state',
]
const PHASES = ['catching-up', 'snapshots-done', 'consumers-quiet']
export const MOCK_PROBLEMS = [{ severity: 'error', message: 'ex:Pump has no sh:NodeShape', file: 'shacl.ttl' }]
const MODEL_ENTITIES = 14
const PACKAGE_FILE = /^([A-Za-z0-9][A-Za-z0-9._-]*?)-(\d+\.\d+\.\d+)\.kms\.zip$/

const err = (kind, message, details) => new DataError('kms', kind, message, details)
const settings = () => ({ ...(currentControls().kms ?? {}) })
const ref = (p) => (p ? { name: p.name, version: p.version, digest: p.digest } : null)

let state = null

function initial() {
  const at = new Date(Date.now() - 3_600_000).toISOString()
  const earlier = new Date(Date.now() - 5_400_000).toISOString()
  return {
    history: [{
      id: 2, at, operator: 'operator', action: 'deploy', target: 'validation', dryRun: true, package: { name: 'example', version: '1.0.0', digest: NEW_DIGEST },
      job: EARLIER_JOB, result: 'ok', reason: null, finishedAt: at,
    }, {
      id: 1, at: earlier, operator: REFUSED.operator, action: 'undeploy', target: 'validation', dryRun: true,
      package: { name: 'example', version: '0.9.0', digest: OLD_DIGEST }, job: null, result: 'refused', reason: REFUSED.reason, finishedAt: null,
    }],
    deployed: { validation: { name: 'example', version: '0.9.0', digest: OLD_DIGEST } },
    imported: new Set(),
    built: new Map([[NEW_DIGEST, BUILD]]),
    packages: [{ name: 'example', version: '1.0.0', format: 1, digest: NEW_DIGEST, size: 48_213, uploadedBy: 'operator', uploadedAt: at }],
    actions: [{
      job: EARLIER_JOB, target: 'validation', action: 'deploy', dryRun: true, package: { name: 'example', version: '1.0.0', digest: NEW_DIGEST },
      requestedBy: 'operator', requestedAt: at, outcome: 'succeeded', exitCode: 0, finishedAt: at, shown: 4,
      result: { contract: 1, target: 'validation', action: 'deploy', dryRun: true, outcome: 'succeeded', package: { name: 'example', version: '1.0.0', digest: NEW_DIGEST },
        step: '', message: '', validation: { decision: 'replace', job: 'b2d4f6a8b2d4f6a8b2d4f6a8b2d4f6a8', fingerprint: 'f'.repeat(64) }, truncated: false },
    }, {
      job: 'kms-xana-package-verify-mock-0000', target: 'package', action: 'verify', dryRun: false, package: { name: 'example', version: '1.0.0', digest: NEW_DIGEST },
      requestedBy: 'operator', requestedAt: at, outcome: 'succeeded', exitCode: 0, finishedAt: at, shown: 2, build: BUILD,
      result: { contract: 1, target: 'package', action: 'verify', outcome: 'succeeded', step: '', message: 'verified', verification: { sdk: SDK, problems: [], truncated: false } },
    }],
    seq: 0,
  }
}

/** Back to the state above, for tests. */
export function resetKms() {
  state = initial()
}

function store() {
  if (!state) state = initial()
  return state
}

function mayDeploy() {
  const { authEnabled } = currentControls()
  return Boolean(authEnabled) && !settings().notAdmin
}

function mayImport() {
  const { authEnabled } = currentControls()
  return Boolean(authEnabled) && !settings().noImportRole
}

function requireRole(importing) {
  if (settings().off) throw err('conflict', 'KMS deployment is off in this XANA.')
  if (importing && !mayImport()) throw err('unauthorized', `Only an operator with the role ${IMPORT_ROLES.join(' or ')} can do this.`)
  if (!importing && !mayDeploy()) throw err('unauthorized', `Only an operator with the role ${ROLE} can deploy packages.`)
}

/** A stable fake digest of a file name and its content. */
function fakeDigest(text) {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193) >>> 0
  return `sha256:${h.toString(16).padStart(8, '0').repeat(8)}`
}

const checksOf = (s, digest) => s.actions.filter((a) => a.action === 'verify' && a.package?.digest === digest)

/**
 * A package's verification, as the backend derives it from the record: its newest verdict stays while it is checked
 * again; without one, verifying while a check runs, else the newest check that could not run, else unverified.
 */
function verificationOf(s, digest) {
  const checks = checksOf(s, digest)
  const of = (status, extra = {}) => ({ status, sdk: null, problems: [], truncated: false, message: null, ...extra })
  const verdict = checks.find((a) => ['succeeded', 'rejected'].includes(a.outcome))
  if (!verdict && checks.some((a) => !a.finishedAt)) return of('verifying')
  const latest = verdict ?? checks[0]
  if (!latest) return of('unverified')
  const found = latest.result?.verification ?? {}
  if (latest.outcome === 'succeeded') return of('verified', { sdk: found.sdk?.id ?? null })
  if (latest.outcome === 'rejected') return of('rejected', { sdk: found.sdk?.id ?? null, problems: found.problems ?? [], truncated: Boolean(found.truncated) })
  return of('failed', { message: latest.result?.message ?? latest.outcome })
}

/** Whether a package is built for the deployer's current build key, as the backend derives it. */
function preparationOf(s, digest) {
  const build = currentBuild()
  const latest = checksOf(s, digest)[0]
  if (latest && !latest.finishedAt) return { status: 'preparing', build, message: null }
  if (s.built.get(digest) === build) return { status: 'ready', build, message: null }
  if (latest?.build === build) {
    const r = latest.result ?? {}
    return { status: 'failed', build, message: r.prepareMessage ?? (latest.outcome !== 'succeeded' ? r.message : null) ?? 'the deployer stored no build' }
  }
  return { status: 'not_prepared', build, message: null }
}

/**
 * What a deploy of a ready package does, before any Job: its build's fingerprint (here: the digest's hex) against the
 * running validation's. None when it is not ready.
 */
function decisionOf(s, digest) {
  if (preparationOf(s, digest).status !== 'ready') return null
  const running = s.deployed.validation?.digest
  if (!running) return 'first'
  return running === digest ? 'unchanged' : 'replace'
}

/** As the backend's watch: the newest package not built for the current key, one at a time, never beside an action. */
function prepareNext(s) {
  if (settings().busy || s.actions.some((a) => !a.finishedAt)) return
  const next = s.packages.find((p) => verificationOf(s, p.digest).status !== 'rejected' && preparationOf(s, p.digest).status === 'not_prepared')
  if (next) start({ target: 'package', action: 'verify', digest: next.digest, dryRun: false }, 'xana')
}

/** The Lease of a target: held by the other holder of the busy control, or by a running deploy or undeploy. */
function holderOf(s, target) {
  if (settings().busy === target) return { holder: 'kms-deploy-other/kms-deploy-other-x1', since: new Date(Date.now() - 120_000).toISOString() }
  const running = s.actions.find((a) => a.target === target && !a.dryRun && !a.finishedAt && a.shown > 0)
  return running ? { holder: `${running.job}/${running.job}-abcde`, since: running.requestedAt } : null
}

function kmsState() {
  if (settings().off) return { enabled: false }
  const s = store()
  // The backend completes running actions when the state is read; a verify Job moves one step per read here.
  for (const a of s.actions.filter((x) => x.action === 'verify' && !x.finishedAt)) progress(a.job)
  prepareNext(s)
  return {
    enabled: true,
    role: ROLE,
    mayDeploy: mayDeploy(),
    mayImport: mayImport(),
    importRoles: IMPORT_ROLES,
    targets: ['validation'].map((target) => ({
      target,
      deployed: s.deployed[target],
      busy: holderOf(s, target),
    })),
    build: currentBuild(),
    packages: s.packages.map((p) => ({ ...p, verification: verificationOf(s, p.digest), preparation: preparationOf(s, p.digest), decision: decisionOf(s, p.digest) })),
    actions: s.actions.slice(0, 50).map(({ shown: _shown, make: _make, catchup: _catchup, ...a }) => a),
    problems: [],
  }
}

function upload({ name, dataUrl } = {}) {
  requireRole(true)
  const match = PACKAGE_FILE.exec(name ?? '')
  if (!match || !String(dataUrl ?? '').startsWith('data:')) throw err('invalid', 'The archive has no kms.yaml: it is not a KMS package.')
  const s = store()
  const digest = fakeDigest(`${name}:${dataUrl}`)
  let found = s.packages.find((p) => p.digest === digest)
  if (!found) {
    found = { name: match[1], version: match[2], format: 1, digest, size: Math.round(dataUrl.length * 0.75), uploadedBy: 'operator', uploadedAt: new Date().toISOString() }
    s.packages.unshift(found)
  }
  // Verified once, at upload: a package with a verdict, or one being checked, is not checked again.
  // Checked and built once: again only without a verdict, or verified but not built for the current key.
  const verified = verificationOf(s, digest).status
  const unbuilt = verified === 'verified' && ['not_prepared', 'failed'].includes(preparationOf(s, digest).status)
  if (['unverified', 'failed'].includes(verified) || unbuilt) start({ target: 'package', action: 'verify', digest, dryRun: false })
  return { ...found, file: name, verification: verificationOf(s, digest), preparation: preparationOf(s, digest) }
}

/** Takes a package off the list, as the backend does: not the one the validation runs, nor one an action still uses. */
function remove(digest) {
  requireRole(true)
  const s = store()
  const found = s.packages.find((p) => p.digest === digest)
  if (!found) throw err('not_found', `No uploaded package has the digest ${digest}.`)
  const pkg = ref(found)
  if (s.deployed.validation?.digest === digest) {
    throw err('conflict', `The validation runs ${pkg.name} ${pkg.version}: undeploy it or deploy another package before removing this one.`)
  }
  // A running check doesn't hold the package: it then finds none, and nothing is changed by it.
  if (s.actions.some((a) => a.package?.digest === digest && !a.finishedAt && a.action !== 'verify')) {
    throw err('conflict', `An action with ${pkg.name} ${pkg.version} has not ended yet: remove it afterwards.`)
  }
  s.packages = s.packages.filter((p) => p.digest !== digest)
  s.built.delete(digest)
  const at = new Date().toISOString()
  s.seq += 1
  s.actions.unshift({
    job: `xana-package-remove-${s.seq}`, target: 'package', action: 'remove', dryRun: false, package: pkg, requestedBy: 'operator', requestedAt: at,
    outcome: 'succeeded', exitCode: 0, result: { message: "removed from XANA's list" }, finishedAt: at, shown: 0,
  })
  return { removed: pkg }
}

/** Who asks: the signed-in operator, or XANA when nobody is signed in. */
const operatorName = () => (currentControls().authEnabled ? 'operator' : 'xana')

function note(entry) {
  const s = store()
  s.history.unshift({ id: (s.history[0]?.id ?? 0) + 1, at: new Date().toISOString(), job: null, reason: null, finishedAt: null, ...entry })
}

/** Starts an action as the backend does; a deploy, undeploy or import goes into the history whatever comes of it. */
function startRecorded(body = {}) {
  const { target, action, digest = null, dryRun = true } = body
  if (!HISTORY_ACTIONS.includes(action)) return start(body)
  const s = store()
  const named = action === 'undeploy' ? s.deployed.validation : s.packages.find((p) => p.digest === digest)
  const base = { operator: operatorName(), action, target, dryRun: Boolean(dryRun), package: named ? ref(named) : digest ? { name: null, version: null, digest } : null }
  try {
    const answer = start(body)
    note({ ...base, package: answer.package ?? base.package, job: answer.job, result: 'running' })
    return answer
  } catch (error) {
    note({ ...base, result: error.kind === 'unavailable' ? 'failed' : 'refused', reason: error.message })
    throw error
  }
}

function history({ limit = 50 } = {}) {
  if (settings().off) return { enabled: false, actions: [], detail: 'KMS deployment is off in this XANA.' }
  if (!Number.isInteger(limit) || limit < 1 || limit > 200) throw err('invalid', 'limit must be from 1 to 200.')
  return { enabled: true, actions: store().history.slice(0, limit).map((e) => ({ ...e })), detail: null }
}

function start({ target, action, digest = null, dryRun = true } = {}, by = null) {
  if (!ALLOWED.includes(`${target}:${action}`)) throw err('invalid', `The ${target} can't be asked to ${action}.`)
  if (!by) requireRole(action === 'import' || action === 'verify')
  const s = store()
  let pkg = null
  if (action !== 'undeploy') {
    pkg = s.packages.find((p) => p.digest === digest)
    if (!pkg) throw err('not_found', `No uploaded package has the digest ${digest}.`)
  }
  if (action === 'verify') dryRun = false
  else if (pkg) {
    const found = verificationOf(s, digest)
    if (found.status === 'verifying') throw err('conflict', `${pkg.name} ${pkg.version} is still being verified: try again once it is verified.`)
    if (found.status === 'rejected') {
      const n = found.problems.length
      throw err('conflict', `${pkg.name} ${pkg.version} was rejected by its verification (${n} problem${n === 1 ? '' : 's'}): ${found.problems[0]?.message ?? ''}`)
    }
  }
  s.seq += 1
  const job = `kms-xana-${target}-${action}-mock-${String(s.seq).padStart(4, '0')}`
  const record = {
    job, target, action, dryRun, package: ref(pkg), requestedBy: by ?? 'operator', requestedAt: new Date().toISOString(),
    outcome: null, exitCode: null, result: null, finishedAt: null, shown: 0, build: ['deploy', 'verify'].includes(action) ? currentBuild() : null,
  }
  s.actions.unshift(record)
  return view(record)
}

/** A real deploy reports itself deployed, then catches up (one more phase per read) before its Job ends. */
const catchesUp = (record) => record.target === 'validation' && record.action === 'deploy' && !record.dryRun

function view(record) {
  const { shown, make, catchup = 0, ...rest } = record
  const steps = STEPS[record.action].slice(0, shown)
  const at = record.requestedAt
  const failed = record.outcome === 'failed' ? record.result?.step : null
  const list = steps.map((step) => ({
    step,
    status: step === failed ? 'failed' : 'completed',
    at,
    reason: step === failed ? record.result?.message ?? null : null,
  }))
  const state = record.finishedAt ? 'finished' : shown === 0 ? 'pending' : 'running'
  if (state === 'running' && list.length) list[list.length - 1].status = 'started'
  const log = list.map((s) => `${at.replace(/\.\d+Z$/, 'Z')} kms-deployer: ${s.step} ${s.status}${s.reason ? `: ${s.reason}` : ''}`)
  if (make) log.splice(Math.max(0, log.length - 1), 0, ...make)
  let deployed = null
  let progress = null
  let resync = null
  for (let i = 0; i < catchup; i++) {
    const k = 6 + i
    resync = { step: k + 1, steps: RESYNC.length, name: RESYNC[k], status: 'started' }
    progress = { phase: PHASES[i], validation: 'running', job: 'b2d4f6a8b2d4f6a8b2d4f6a8b2d4f6a8', step: k, steps: RESYNC.length }
    deployed ??= progress
    log.push(`${at.replace(/\.\d+Z$/, 'Z')} kms-deployer progress: ${JSON.stringify(progress)}`, `step ${k + 1}/${RESYNC.length} ${RESYNC[k]}: started`)
  }
  const phase = state === 'finished' ? 'finished' : deployed ? 'catching_up' : state
  return { ...rest, state, phase, steps: list, log, deployed, progress, resync }
}

function resultOf(record, s) {
  const { target, action, dryRun } = record
  const base = { contract: 1, target, action, dryRun, package: record.package ?? s.deployed[target], step: '', message: '', truncated: false }
  const { busy, fail, failDryRun, rejectVerify, failVerify, failPrepare, failCatchUp } = settings()
  if (target === 'package') {
    if (failVerify) return { code: 1, result: { ...base, outcome: 'failed', step: 'fetch', message: 'the deployer could not fetch the package (simulated)' } }
    if (rejectVerify) {
      return { code: 3, result: { ...base, outcome: 'rejected', step: 'verify', message: `1 problem: ${MOCK_PROBLEMS[0].message}`, verification: { sdk: SDK, problems: MOCK_PROBLEMS, truncated: false }, prepared: false, prepareMessage: null, build: record.build } }
    }
    const built = failPrepare
      ? { prepared: false, prepareMessage: 'helmfile template failed (simulated)', build: record.build }
      : { prepared: true, prepareMessage: null, build: record.build }
    return { code: 0, result: { ...base, outcome: 'succeeded', message: 'verified', verification: { sdk: SDK, problems: [], truncated: false }, ...built } }
  }
  if (failCatchUp && catchesUp(record)) {
    return { code: 1, catchUp: true, result: { ...base, outcome: 'failed', step: 'deploy', message: 'RESYNC FAILED in step 8/9 wait until the re-snapshot is processed (simulated)' } }
  }
  if (busy === target) {
    return { code: 4, result: { ...base, outcome: 'busy', step: 'lease', message: 'another deploy holds the Lease', lease: { holder: 'kms-deploy-other/kms-deploy-other-x1', since: new Date(Date.now() - 120_000).toISOString() } } }
  }
  if (action === 'undeploy' && !s.deployed[target]) {
    return { code: 5, result: { ...base, outcome: 'precondition', step: 'undeploy', message: `no ${target} is recorded as deployed` } }
  }
  if (failDryRun === target && dryRun && action === 'deploy') {
    // As the real deployer fails on a package without an instance model: make's error, then its own line.
    const make = ["make[1]: *** No rule to make target 'model-instance.jsonld', needed by 'build'.  Stop.", 'make: *** [Makefile:241: validation-deploy] Error 2']
    return { code: 1, make, result: { ...base, outcome: 'failed', step: 'deploy', message: 'make validation-deploy exited with 2; see the log above' } }
  }
  if (fail === target && !dryRun) {
    return { code: 1, result: { ...base, outcome: 'failed', step: action, message: 'the broker refused the batch (simulated)' } }
  }
  if (target === 'model') {
    const again = s.imported.has(record.package.digest)
    const model = { entities: MODEL_ENTITIES, create: again ? 0 : MODEL_ENTITIES, update: again ? MODEL_ENTITIES : 0 }
    return { code: 0, result: { ...base, requestedBy: record.requestedBy, outcome: 'succeeded', model } }
  }
  const same = action === 'deploy' && s.deployed.validation?.digest === record.package?.digest
  return { code: 0, result: { ...base, outcome: 'succeeded', validation: { decision: same ? 'unchanged' : 'replace', job: 'b2d4f6a8b2d4f6a8b2d4f6a8b2d4f6a8', fingerprint: 'f'.repeat(64) } } }
}

function progress(job) {
  if (settings().off) throw err('conflict', 'KMS deployment is off in this XANA.')
  const s = store()
  const record = s.actions.find((a) => a.job === job)
  if (!record) throw err('not_found', `XANA started no action ${job}.`)
  if (!record.finishedAt) {
    const { code, result, make, catchUp } = resultOf(record, s)
    const steps = STEPS[record.action]
    const last = code === 0 || catchUp ? steps.length : Math.max(1, steps.indexOf(result.step) + 1)
    if (record.shown < last) {
      record.shown += 1
    } else if (catchesUp(record) && (code === 0 || catchUp) && (record.catchup ?? 0) < PHASES.length) {
      // Deployed: the validation runs the new package; the re-snapshot and catch-up go on, the Lease stays held.
      record.catchup = (record.catchup ?? 0) + 1
      s.deployed.validation = ref(record.package)
    } else {
      Object.assign(record, { outcome: result.outcome, exitCode: code, result, make, finishedAt: new Date().toISOString() })
      const entry = s.history.find((e) => e.job === record.job && !e.finishedAt)
      if (entry) {
        const ok = result.outcome === 'succeeded'
        Object.assign(entry, { result: ok ? 'ok' : 'failed', reason: ok ? null : `${result.outcome}: ${result.message || result.outcome}`, finishedAt: record.finishedAt })
      }
      if (code === 0 && !record.dryRun && record.target === 'model') s.imported.add(record.package.digest)
      else if (record.target === 'package') { if (result.prepared) s.built.set(record.package.digest, record.build) }
      else if (code === 0 && !record.dryRun) s.deployed[record.target] = record.action === 'deploy' ? ref(record.package) : null
    }
  }
  return view(record)
}

export function createKmsArea() {
  const withControls = (fn) => async (...args) => {
    await applyControls('kms')
    return fn(...args)
  }
  return {
    getKmsState: withControls(() => kmsState()),
    uploadPackage: withControls((file) => upload(file)),
    removePackage: withControls((digest) => remove(digest)),
    startAction: withControls((body) => startRecorded(body)),
    getAction: withControls((job) => progress(job)),
    listKmsHistory: withControls((options) => history(options)),
  }
}
