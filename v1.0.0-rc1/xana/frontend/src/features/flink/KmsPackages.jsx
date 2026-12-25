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
import { kms } from '../../data'
import { useData } from '../../data/useData'
import { Button, Card, DataView, StatusBadge } from '../../ui/components'
import { formatTime } from '../../ui/format'
import { ConfirmDialog } from '../../ui/structured'
import { readAsDataUrl } from '../system/documents'
import { ACTION_POLL_MS, ActionDialog, Digest, PackageStatus, Problems, VALIDATION, blockedBy, describeAction, label, packageStatus, short } from '../kms/KmsAction'

/**
 * KMS packages in the Flink area: what the validation holds, the uploaded packages, and the deployer runs (each Job the
 * KMS deployer ran and each removal). Who asked for which deploy, undeploy or import, refusals included, is the Logs
 * pane's history of KMS actions.
 * An operator who may import uploads packages (the Data Explorer imports their main model); one with the admin role
 * deploys a package to the validation in a dialog that first runs it as a dry run. Undeploying the validation is an
 * action on its job, in the Jobs section.
 */
export default function KmsPackages({ round = 0, refreshMs = 0, pollMs = ACTION_POLL_MS }) {
  const [revision, setRevision] = useState(0)
  const [request, setRequest] = useState(null)
  const [removing, setRemoving] = useState(null)
  const state = useData('kms', 'getKmsState', [], { refreshMs, refreshKey: round + revision })
  const reload = useCallback(() => setRevision((r) => r + 1), [])
  return (
    <Card title="KMS packages" className="flink__kms">
      <DataView result={state} loadingLabel="Reading KMS packages…" errorTitle="Could not read KMS packages">
        {(s) => (s.enabled
          ? <Packages state={s} pollMs={pollMs} onDeploy={setRequest} onRemove={setRemoving} onUploaded={reload} />
          : <p className="muted" data-testid="kms-off">KMS deployment is off in this XANA.</p>)}
      </DataView>
      {request && (
        <ActionDialog
          title={`Deploy ${label(request.package)} to ${VALIDATION}`}
          request={{ target: 'validation', action: 'deploy', digest: request.package.digest }}
          holds={holds(request.deployed, request.package)}
          confirmLabel="Deploy"
          instant={{ ready: packageStatus(request.package).status === 'ready', decision: request.package.decision }}
          pollMs={pollMs}
          onClose={() => { setRequest(null); reload() }}
        />
      )}
      <ConfirmDialog
        open={Boolean(removing)}
        title={`Remove ${label(removing)}?`}
        confirmLabel="Remove"
        variant="danger"
        onConfirm={async () => { await kms.removePackage(removing.digest); reload() }}
        onClose={() => setRemoving(null)}
      >
        <p>XANA forgets the uploaded file. The validation, the imported entities and the deployer runs stay as they are.</p>
      </ConfirmDialog>
    </Card>
  )
}

function holds(deployed, pkg) {
  if (!deployed) return 'The validation holds no package now.'
  if (deployed.digest === pkg?.digest) return `The validation holds ${label(deployed)} already.`
  return `Replaces ${label(deployed)} (${short(deployed.digest)}).`
}

function Packages({ state, pollMs, onDeploy, onRemove, onUploaded }) {
  const may = state.mayDeploy
  // While a package is checked or built, the state is read again until it is done.
  const verifying = state.packages.some((p) => packageStatus(p).status === 'preparing')
  useEffect(() => {
    if (!verifying) return undefined
    const timer = setTimeout(onUploaded, pollMs)
    return () => clearTimeout(timer)
  }, [state, verifying, pollMs, onUploaded])
  const [verifyError, setVerifyError] = useState(null)
  async function verifyAgain(p) {
    setVerifyError(null)
    try {
      await kms.startAction({ target: 'package', action: 'verify', digest: p.digest, dryRun: false })
    } catch (err) {
      setVerifyError(`${label(p)} could not be prepared again: ${err.message}`)
    }
    onUploaded()
  }
  const validation = state.targets.find((t) => t.target === 'validation')
  return (
    <div className="stack">
      <dl className="flink__facts" data-testid="kms-target-validation">
        <div>
          <dt>{VALIDATION}</dt>
          <dd>{validation?.deployed ? <>{label(validation.deployed)} <Digest digest={validation.deployed.digest} /></> : <span className="muted">No package deployed</span>}</dd>
        </div>
        <div>
          <dt>State</dt>
          <dd>
            {validation?.busy
              ? <span><StatusBadge kind="kmsOutcome" value="busy" /> <span className="muted">{`${validation.busy.holder} since ${formatTime(validation.busy.since)}`}</span></span>
              : <span className="muted">Idle</span>}
          </dd>
        </div>
      </dl>
      {state.mayImport
        ? <Upload onUploaded={onUploaded} />
        : <p className="muted" data-testid="kms-no-role">{`Only an operator with the role ${(state.importRoles ?? [state.role]).join(' or ')} can upload packages.`}</p>}
      {state.mayImport && !may && <p className="muted" data-testid="kms-no-deploy">{`Only an operator with the role ${state.role} can deploy to the validation.`}</p>}
      <h3 className="flink__subheading">Uploaded packages</h3>
      {state.packages.length === 0
        ? <p className="muted">No package uploaded.</p>
        : (
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Uploaded packages</caption>
              <thead>
                <tr>
                  <th scope="col">Package</th><th scope="col">Digest</th><th scope="col">Uploaded</th><th scope="col">Status</th>
                  {(may || state.mayImport) && <th scope="col"><span className="visually-hidden">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {state.packages.map((p) => (
                  <tr key={p.digest} data-testid="kms-package" data-digest={p.digest}>
                    <th scope="row">{label(p)}</th>
                    <td><Digest digest={p.digest} /></td>
                    <td>{`${formatTime(p.uploadedAt)}${p.uploadedBy ? ` by ${p.uploadedBy}` : ''}`}</td>
                    <td>
                      <div className="stack">
                        <PackageStatus pkg={p} />
                        <Problems verification={p.verification} />
                        {state.mayImport && ['failed', 'not_prepared'].includes(packageStatus(p).status) && (
                          <Button size="sm" variant="ghost" aria-label={`Prepare ${label(p)} again`} onClick={() => verifyAgain(p)}>Prepare again</Button>
                        )}
                      </div>
                    </td>
                    {(may || state.mayImport) && (
                      <td>
                        <div className="row">
                          {may && (
                            <Button
                              size="sm"
                              aria-label={`Deploy ${label(p)} to ${VALIDATION}…`}
                              disabled={Boolean(blockedBy(p.verification))}
                              title={blockedBy(p.verification) ?? undefined}
                              onClick={() => onDeploy({ package: p, deployed: validation?.deployed })}
                            >
                              {`Deploy to ${VALIDATION}…`}
                            </Button>
                          )}
                          {state.mayImport && (
                            <Button
                              size="sm"
                              variant="ghost"
                              aria-label={`Remove ${label(p)}…`}
                              disabled={validation?.deployed?.digest === p.digest}
                              title={validation?.deployed?.digest === p.digest ? 'The validation runs this package: undeploy it or deploy another one first.' : undefined}
                              onClick={() => onRemove(p)}
                            >
                              Remove…
                            </Button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {verifyError && <p className="flink__error" role="alert">{verifyError}</p>}
      <DeployerRuns actions={state.actions} />
      {state.problems?.length > 0 && (
        <ul className="flink__problems" data-testid="problems">
          {state.problems.map((p) => <li key={p} className="muted">{p}</li>)}
        </ul>
      )}
    </div>
  )
}

function Upload({ onUploaded }) {
  const id = useId()
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  async function onChange(e) {
    const file = e.target.files?.[0]
    if (!file) return
    setBusy(true)
    setMessage(null)
    try {
      const p = await kms.uploadPackage({ name: file.name, dataUrl: await readAsDataUrl(file) })
      setMessage({ tone: 'ok', text: `${label(p)} uploaded (${short(p.digest)}).` })
      onUploaded()
    } catch (err) {
      setMessage({ tone: 'error', text: `${file.name} was refused: ${err.message}` })
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ''
    }
  }
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>Upload a package (.kms.zip)</label>
      <input id={id} ref={input} type="file" accept=".zip,application/zip" disabled={busy} onChange={onChange} />
      {busy && <span className="muted">Uploading…</span>}
      {message && <span role="status" className={message.tone === 'error' ? 'flink__error' : 'muted'}>{message.text}</span>}
    </div>
  )
}

/** Each Job the KMS deployer ran for a package, and each removal, with its outcome: the latest 50. */
function DeployerRuns({ actions }) {
  return (
    <>
      <h3 className="flink__subheading">Deployer runs</h3>
      <p className="muted" data-testid="deployer-runs-note">
        Each Job the KMS deployer ran for a package (verify, deploy, undeploy, import) and each removal, with its outcome; the latest 50.
      </p>
      {actions.length === 0
        ? <p className="muted">No action yet.</p>
        : (
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Deployer runs</caption>
              <thead>
                <tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">Action</th><th scope="col">Package</th><th scope="col">Digest</th><th scope="col">Outcome</th></tr>
              </thead>
              <tbody>
                {actions.map((a) => (
                  <tr key={a.job} data-testid="kms-action">
                    <td>{formatTime(a.requestedAt)}</td>
                    <td>{a.requestedBy ?? '—'}</td>
                    <td>{describeAction(a)}</td>
                    <td>{label(a.package)}</td>
                    <td><Digest digest={a.package?.digest} /></td>
                    <td>{a.outcome ? <StatusBadge kind="kmsOutcome" value={a.outcome} /> : <StatusBadge kind="kmsOutcome" value="running" />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </>
  )
}
