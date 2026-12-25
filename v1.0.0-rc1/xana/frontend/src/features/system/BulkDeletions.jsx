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
import { Button, Card, DataView } from '../../ui/components'
import { formatTime } from '../../ui/format'
import { Iri } from '../explorer/Iri'

const OUTCOMES = { succeeded: 'Succeeded', failed: 'Failed' }

/** One type of a deletion: deleted of confirmed, and whether the two differ. */
function TypeCount({ type, expected, count }) {
  let text
  if (count == null) text = 'not reached'
  else if (expected == null) text = `${count}`
  else text = `${count} of ${expected}${count !== expected ? ' (changed)' : ''}`
  return <li><Iri value={type} />: {text}</li>
}

/**
 * The record of bulk deletions ("Delete by type" in the Data Explorer): who
 * deleted which types, how many entities per type (of the number confirmed)
 * and in total, and the outcome, newest first.
 */
export default function BulkDeletions() {
  const result = useData('entities', 'listDeletions')
  return (
    <Card title="Bulk deletions" className="bulk-deletions" actions={<Button onClick={result.refresh}>Refresh</Button>}>
      <p className="muted">Every “Delete by type” in the Data Explorer, newest first. A count reads “deleted of confirmed”.</p>
      <DataView result={result} errorTitle="Could not load the bulk deletions">
        {({ deletions, detail }) => (
          <div className="stack">
            {detail && <p className="muted" role="status">{detail}</p>}
            {deletions.length === 0 && !detail && <p className="muted">No entities were deleted by type.</p>}
            {deletions.length > 0 && (
              <div className="table-wrap">
                <table className="table bulk-deletions__table">
                  <caption className="visually-hidden">Bulk deletions, newest first</caption>
                  <thead>
                    <tr>
                      <th scope="col">When</th>
                      <th scope="col">Who</th>
                      <th scope="col">Types</th>
                      <th scope="col">Deleted</th>
                      <th scope="col">Outcome</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deletions.map((d, i) => (
                      <tr key={`${d.at}-${i}`}>
                        <td><time dateTime={d.at}>{formatTime(d.at)}</time></td>
                        <td>{d.requestedBy ?? <span className="muted">not signed in</span>}</td>
                        <td><ul className="plain-list">{d.types.map((t) => <TypeCount key={t.type} {...t} />)}</ul></td>
                        <td>{d.total}</td>
                        <td>
                          {OUTCOMES[d.outcome] ?? d.outcome}
                          {d.message && <div className="muted bulk-deletions__message">{d.message}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </DataView>
    </Card>
  )
}
