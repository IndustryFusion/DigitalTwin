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

import { useData } from '../../data/useData'
import { Button, Card, DataView, StatusBadge } from '../../ui/components'
import { formatClock } from '../../ui/format'
import { describeStatus } from '../../ui/status'

/** The models the agent uses, whether each is available, and which provider serves it. */
function Models({ models = [] }) {
  if (!models.length) return null
  return (
    <div className="health__models" data-testid="health-models">
      <h3 className="health__models-title">Models</h3>
      <ul className="health__model-list">
        {models.map((m) => (
          <li key={`${m.role}-${m.name}`} className="row" data-model-role={m.role}>
            <StatusBadge
              kind="health"
              value={m.available == null ? 'unknown' : m.available ? 'ok' : 'error'}
              label={m.available == null ? 'Not checked' : m.available ? 'Available' : 'Not available'}
            />
            <span><strong>{m.name}</strong> <span className="muted">{ROLES[m.role] ?? m.role} · {m.provider}</span></span>
          </li>
        ))}
      </ul>
    </div>
  )
}

const ROLES = {
  agent: 'Agent',
  rag_embedding: 'Documents (RAG): embedding',
  rag_vlm: 'Documents (RAG): figures and descriptions',
  rag_reranker: 'Documents (RAG): reranker',
}

/** What the signed-in operator may do, from the health report: read, change, live updates. */
export function AccessSection() {
  const result = useData('system', 'getHealth', [{ fresh: false }])
  return <Access access={result.data?.access} />
}

function Access({ access }) {
  if (!access?.length) return null
  return (
    <Card title="Your access" className="health">
      <div className="table-wrap">
        <table className="table health-table">
          <caption className="visually-hidden">What the signed-in operator may do</caption>
          <thead>
            <tr>
              <th scope="col">Access</th>
              <th scope="col">Status</th>
              <th scope="col">Detail</th>
            </tr>
          </thead>
          <tbody>
            {access.map((a) => (
              <tr key={a.id} data-access={a.id}>
                <th scope="row">{a.label}</th>
                <td><StatusBadge kind="access" value={a.status} /></td>
                <td className="health-table__detail">{a.detail ?? <span className="muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

/** Every dependency with status, latency, detail and time of the check, plus overall health. */
export default function HealthSection({ round, onCheckAgain }) {
  const result = useData('system', 'getHealth', [{ fresh: round > 0 }], { refreshKey: round })
  const health = result.data
  const checking = result.status === 'loading'
  return (
    <>
    <Card
      title="Dependency health"
      className="health"
      actions={<Button size="sm" onClick={onCheckAgain}>{checking && health ? 'Checking…' : 'Check again'}</Button>}
    >
      <DataView result={result} errorTitle="Could not check the dependencies" loadingLabel="Checking dependencies…">
        {(h) => (
          <div className="stack">
            <div className="row health__summary">
              <StatusBadge kind="health" value={h.overall} label={`Overall health: ${describeStatus('health', h.overall).label}`} />
              <span className="muted">Checked at <time dateTime={h.checkedAt}>{formatClock(h.checkedAt)}</time></span>
            </div>
            <div className="table-wrap">
              <table className="table health-table">
                <caption className="visually-hidden">Dependencies and their health</caption>
                <thead>
                  <tr>
                    <th scope="col">Dependency</th>
                    <th scope="col">Status</th>
                    <th scope="col">Latency</th>
                    <th scope="col">Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {h.checks.map((c) => (
                    <tr key={c.id} data-check={c.id}>
                      <th scope="row">{c.label}</th>
                      <td><StatusBadge kind="health" value={c.status} /></td>
                      <td>{c.latencyMs != null ? `${c.latencyMs} ms` : <span className="muted">—</span>}</td>
                      <td className="health-table__detail">
                        {c.detail ?? <span className="muted">—</span>}
                        {c.probe && <div className="muted mono" data-testid="check-probe">{c.probe}</div>}
                        {c.hint && c.status !== 'ok' && c.status !== 'not_configured' && <div className="muted" data-testid="check-hint">{c.hint}</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Models models={h.models} />
          </div>
        )}
      </DataView>
    </Card>
    </>
  )
}
