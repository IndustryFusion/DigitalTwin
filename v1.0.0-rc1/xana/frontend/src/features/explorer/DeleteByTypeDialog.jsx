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

import { useEffect, useId, useRef, useState } from 'react'
import { entities } from '../../data'
import { Button, Dialog } from '../../ui/components'
import { Iri, shortenText } from './Iri'

const entityCount = (n) => `${n} ${n === 1 ? 'entity' : 'entities'}`

/**
 * Deletes all entities of the selected types: choose types, see how many
 * entities each has and in total, confirm that number, then see the number
 * deleted per type, and whether it differs from the one confirmed. The
 * backend records every such deletion (System page, "Bulk deletions").
 */
export default function DeleteByTypeDialog({ open, types, onClose, onDeleted }) {
  const [selected, setSelected] = useState([])
  const [step, setStep] = useState('select')
  const [results, setResults] = useState(null)
  const [counted, setCounted] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const legendId = useId()

  useEffect(() => {
    if (!open) return
    setSelected([])
    setStep('select')
    setResults(null)
    setCounted(null)
    setError(null)
  }, [open])

  const toggle = (type) => setSelected((s) => (s.includes(type) ? s.filter((t) => t !== type) : [...s, type]))

  // "Select all types": ticked when every listed type is selected, half-ticked
  // when some are; it selects all of them, in the list's order, or none. The
  // types are still sent by name, never as a wildcard the backend would refuse.
  const allSelected = types.length > 0 && types.every((t) => selected.includes(t))
  const someSelected = !allSelected && types.some((t) => selected.includes(t))
  const selectAllRef = useRef(null)
  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = someSelected
  }, [someSelected, step])
  const toggleAll = () => setSelected(allSelected ? [] : [...types])

  // The count is read before the confirmation; nothing can be deleted without it.
  async function count() {
    setStep('confirm')
    setCounted(null)
    setBusy(true)
    setError(null)
    try {
      setCounted(await entities.countByTypes(selected))
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      const expected = Object.fromEntries(counted.types.map((t) => [t.type, t.count]))
      setResults(await entities.deleteByTypes(counted.types.map((t) => t.type), expected))
      setStep('done')
      onDeleted()
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }

  let footer
  if (step === 'select') {
    footer = <><Button onClick={onClose}>Cancel</Button><Button variant="danger" disabled={selected.length === 0} onClick={count}>Delete entities…</Button></>
  } else if (step === 'confirm') {
    const deletable = counted && counted.total > 0
    footer = (
      <>
        <Button onClick={() => { setStep('select'); setError(null) }} disabled={busy}>Back</Button>
        {deletable && <Button variant="danger" onClick={remove} disabled={busy}>{busy ? 'Deleting…' : `Delete ${entityCount(counted.total)}`}</Button>}
      </>
    )
  } else {
    footer = <Button variant="primary" onClick={onClose}>Done</Button>
  }

  return (
    <Dialog open={open} title="Delete entities by type" busy={busy} onClose={onClose} footer={footer}>
      <div className="stack">
        {step === 'select' && (
          <fieldset className="plain-fieldset stack" aria-labelledby={legendId}>
            <legend id={legendId} className="field__label">Entity types to delete</legend>
            {types.length === 0 && <p className="muted">There are no entity types.</p>}
            {types.length > 1 && (
              <label className="row"><input ref={selectAllRef} type="checkbox" checked={allSelected} onChange={toggleAll} /> <strong>Select all types</strong></label>
            )}
            {types.map((t) => (
              <label key={t} className="row"><input type="checkbox" checked={selected.includes(t)} onChange={() => toggle(t)} /> <Iri value={t} /></label>
            ))}
          </fieldset>
        )}
        {step === 'confirm' && !counted && !error && <p className="muted" role="status">Counting the entities…</p>}
        {step === 'confirm' && counted && (
          <>
            <ul className="plain-list" aria-label="Entities to delete">
              {counted.types.map((t) => <li key={t.type}><strong><Iri value={t.type} /></strong>: {entityCount(t.count)}</li>)}
            </ul>
            {counted.total > 0
              ? <p><strong>{entityCount(counted.total)}</strong> {counted.total === 1 ? 'is' : 'are'} deleted. This cannot be undone.</p>
              : <p className="muted">These types have no entities: there is nothing to delete.</p>}
          </>
        )}
        {step === 'done' && results && (
          <section className="stack" aria-label="Deleted entities">
            <p role="status">Deletion finished.</p>
            <ul className="plain-list">
              {results.map((r) => (
                <li key={r.type}>
                  <strong><Iri value={r.type} /></strong>: {entityCount(r.count)} deleted
                  {r.expected != null && r.expected !== r.count && ` (${r.expected} ${r.expected === 1 ? 'was' : 'were'} counted: the count changed before the delete)`}
                </li>
              ))}
            </ul>
            <p className="muted">The deletion is recorded on the System page.</p>
          </section>
        )}
        {error && <p className="form-error" role="alert">{shortenText(error.message)}</p>}
      </div>
    </Dialog>
  )
}
