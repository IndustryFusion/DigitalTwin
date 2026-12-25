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

import { useEffect, useId, useState } from 'react'
import { useManualsAccess } from '../../app/session'
import { knowledgeBase } from '../../data'
import { useData } from '../../data/useData'
import { Button, Card, DataView, EmptyState, ErrorState, LoadingState, StatusBadge, useToast } from '../../ui/components'
import { formatDate, formatSize } from '../../ui/format'
import { ConfirmDialog } from '../../ui/structured'
import { ACCEPT, ACTIVE_INGEST, DEFAULT_PASSAGES, documentProblem, INGEST_POLL_MS, ingestStage, MAX_PASSAGES, readAsDataUrl } from './documents'

/**
 * Machine manuals of the operator's realm: the documents with their ingestion, upload by drop or file picker with
 * progress, description edit, delete, and a test query showing the passages the agent would find. Who may not
 * change the manuals sees them without the controls that would.
 */
export default function KnowledgeBase() {
  const access = useManualsAccess()
  return access.may ? <Manuals mayChange={access.mayChange} /> : (
    <Card title="Documents (RAG)" className="knowledge-base">
      <p className="muted">{access.reason}</p>
    </Card>
  )
}

function Manuals({ mayChange }) {
  const docs = useData('knowledgeBase', 'listDocuments', [])
  const jobs = useIngestJobs(docs)
  const [refused, setRefused] = useState([])
  const [deleting, setDeleting] = useState(null)
  const notify = useToast()

  async function addFiles(fileList) {
    const problems = []
    let added = 0
    for (const file of [...fileList]) {
      const problem = documentProblem(file)
      if (problem) {
        problems.push(`${file.name} was refused: ${problem}.`)
        continue
      }
      try {
        const dataUrl = await readAsDataUrl(file)
        await knowledgeBase.uploadDocument({ file: { name: file.name, type: file.type, size: file.size, dataUrl } })
        added++
      } catch (err) {
        problems.push(`${file.name} was not uploaded: ${err.message}`)
      }
    }
    setRefused(problems)
    if (added) {
      notify(`${added} ${added === 1 ? 'document' : 'documents'} added to the documents (RAG); ingestion started.`)
      docs.refresh()
    }
  }

  return (
    <Card title="Documents (RAG)" className="knowledge-base">
      <div className="stack">
        <p className="muted">
          Manuals, maintenance procedures and specification sheets of your realm. The agent searches them when it
          diagnoses a machine and names the ones it relied on. Documents are indexed by section, with their tables
          and figures; a description of what a document covers, such as the machine type, helps the agent choose it.
        </p>

        {mayChange && <DropZone onFiles={addFiles} />}
        {refused.length > 0 && (
          <div className="form-error" role="alert">
            <ul className="plain-list" aria-label="Files not added">
              {refused.map((r) => <li key={r}>{r}</li>)}
            </ul>
          </div>
        )}

        <DataView
          result={docs}
          errorTitle="Could not load the documents"
          isEmpty={(list) => list.length === 0}
          empty={(
            <EmptyState title="No documents have been uploaded yet.">
              {mayChange ? 'Drop documents above or choose files to add them.' : 'A Factory-Admin or tenant superuser can add them.'}
            </EmptyState>
          )}
        >
          {(list) => (
            <DocumentTable
              documents={list} jobs={jobs} mayChange={mayChange} caption="Documents (RAG)"
              onChanged={docs.refresh} onDelete={setDeleting}
            />
          )}
        </DataView>

        <TestQuery />
      </div>
      <ConfirmDialog
        open={!!deleting}
        title={deleting ? `Delete ${deleting.name}?` : ''}
        confirmLabel="Delete"
        variant="danger"
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          await knowledgeBase.deleteDocument(deleting.name)
          notify(`${deleting.name} was deleted.`)
          docs.refresh()
        }}
      >
        {deleting && <p>{deleting.name} is removed from the documents (RAG); the agent no longer finds its passages.</p>}
      </ConfirmDialog>
    </Card>
  )
}

/** Polls the ingestion jobs of listed documents every second until they finish, then reloads the list. */
function useIngestJobs(docs) {
  const [jobs, setJobs] = useState({})
  const active = (docs.data ?? []).filter((d) => d.jobId && ACTIVE_INGEST.includes(d.status)).map((d) => d.jobId)
  const activeKey = active.join(',')
  const { refresh } = docs

  useEffect(() => {
    if (!activeKey) return undefined
    const ids = activeKey.split(',')
    let cancelled = false
    const id = setInterval(async () => {
      const settled = await Promise.allSettled(ids.map((jobId) => knowledgeBase.getIngestJob(jobId)))
      if (cancelled) return
      const found = settled.filter((s) => s.status === 'fulfilled').map((s) => s.value)
      setJobs((all) => ({ ...all, ...Object.fromEntries(found.map((j) => [j.jobId, j])) }))
      if (found.length < ids.length || found.some((j) => !ACTIVE_INGEST.includes(j.status))) refresh()
    }, INGEST_POLL_MS)
    return () => { cancelled = true; clearInterval(id) }
  }, [activeKey, refresh])

  return jobs
}

function DropZone({ onFiles }) {
  const [dragging, setDragging] = useState(false)
  const inputId = useId()
  const hintId = useId()

  function drop(e) {
    e.preventDefault()
    setDragging(false)
    if (e.dataTransfer?.files?.length) onFiles(e.dataTransfer.files)
  }

  return (
    <div
      className={`drop-zone${dragging ? ' drop-zone--active' : ''}`}
      role="group" aria-label="Add documents"
      onDragEnter={(e) => { e.preventDefault(); setDragging(true) }}
      onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
      onDragLeave={() => setDragging(false)}
      onDrop={drop}
    >
      <p className="drop-zone__title">Drop documents here to add them</p>
      <p id={hintId} className="muted">PDF, Word (.docx), PowerPoint (.pptx), HTML or Markdown, up to 45 MB each.</p>
      <label className="field drop-zone__picker" htmlFor={inputId}>
        <span className="field__label">Or choose files</span>
        <input
          id={inputId} type="file" multiple accept={ACCEPT} aria-describedby={hintId}
          onChange={(e) => { const files = [...e.target.files]; e.target.value = ''; onFiles(files) }}
        />
      </label>
    </div>
  )
}

function DocumentTable({ documents, jobs, mayChange, caption, onChanged, onDelete }) {
  return (
    <div className="table-wrap">
      <table className="table document-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Document</th>
            <th scope="col">Status</th>
            <th scope="col">Added</th>
            <th scope="col">Chunks</th>
            <th scope="col">Description</th>
            {mayChange && <th scope="col"><span className="visually-hidden">Actions</span></th>}
          </tr>
        </thead>
        <tbody>
          {documents.map((d) => {
            const job = d.jobId ? jobs[d.jobId] : null
            const status = job && ACTIVE_INGEST.includes(d.status) ? job.status : d.status
            const running = job && ACTIVE_INGEST.includes(d.status) ? { ...d, ...job } : d
            return (
              <tr key={d.name} data-document={d.name}>
                <th scope="row">
                  {d.name}
                  {d.size != null && <span className="muted document-table__size">{formatSize(d.size)}</span>}
                </th>
                <td>
                  <StatusBadge kind="ingest" value={status} />
                  {ACTIVE_INGEST.includes(status) && <IngestProgress name={d.name} state={{ ...running, status }} />}
                  {status === 'failed' && d.error && <span className="field__error document-table__error">{d.error}</span>}
                </td>
                <td>{d.uploadedAt ? <time dateTime={d.uploadedAt}>{formatDate(d.uploadedAt)}</time> : <span className="muted">—</span>}</td>
                <td>{d.status === 'done' ? d.chunks : <span className="muted">—</span>}</td>
                <td><Description document={d} mayChange={mayChange} onSaved={onChanged} /></td>
                {mayChange && <td><Button size="sm" onClick={() => onDelete(d)} aria-label={`Delete ${d.name}`}>Delete…</Button></td>}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/**
 * The step a running ingestion is in, its count while indexing and how long the step has run, with a bar: filled
 * by the count while indexing, moving while no count is known (reading a large PDF takes minutes).
 */
function IngestProgress({ name, state }) {
  const now = useNow(1000)
  const { text, fraction } = ingestStage(state.status === 'queued' ? { ...state, stage: state.stage ?? 'queued' } : state, now)
  return (
    <span className="ingest-progress" data-stage={state.stage ?? 'queued'}>
      {fraction != null
        ? <progress max="100" value={Math.round(fraction * 100)} aria-label={`Ingestion progress of ${name}`} />
        : <progress aria-label={`Ingestion of ${name} is going on`} />}
      <span>{text}</span>
    </span>
  )
}

/** The current time, renewed every `ms`, so a duration on screen keeps counting. */
function useNow(ms) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}

function Description({ document: doc, mayChange, onSaved }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(doc.description)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const inputId = useId()

  async function save(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await knowledgeBase.updateDescription(doc.name, text)
      setEditing(false)
      onSaved()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!editing) {
    return (
      <div className="description">
        {doc.description ? <span>{doc.description}</span> : <span className="muted">No description.</span>}
        {mayChange && <Button size="sm" variant="ghost" onClick={() => { setText(doc.description); setEditing(true) }} aria-label={`Edit description of ${doc.name}`}>Edit</Button>}
      </div>
    )
  }
  return (
    <form className="stack description__form" onSubmit={save} aria-label={`Editing the description of ${doc.name}`}>
      <label className="visually-hidden" htmlFor={inputId}>Description of {doc.name}</label>
      <textarea id={inputId} value={text} onChange={(e) => setText(e.target.value)} disabled={busy} autoFocus rows={2} />
      {error && <span className="field__error" role="alert">{error}</span>}
      <div className="row">
        <Button type="submit" size="sm" variant="primary" disabled={busy}>Save description</Button>
        <Button size="sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</Button>
      </div>
    </form>
  )
}

function TestQuery() {
  const [text, setText] = useState('')
  const [limit, setLimit] = useState(String(DEFAULT_PASSAGES))
  const [state, setState] = useState({ status: 'idle' })
  const inputId = useId()
  const limitId = useId()
  const count = Number(limit)
  const countValid = Number.isInteger(count) && count >= 1 && count <= MAX_PASSAGES

  async function run(e) {
    e.preventDefault()
    if (!text.trim()) {
      setState({ status: 'invalid' })
      return
    }
    if (!countValid) {
      setState({ status: 'invalid_limit' })
      return
    }
    setState({ status: 'loading' })
    try {
      setState({ status: 'success', results: await knowledgeBase.query({ text, limit: count }) })
    } catch (error) {
      setState({ status: 'error', error })
    }
  }

  return (
    <section className="stack test-query" aria-labelledby={`${inputId}-title`}>
      <h3 id={`${inputId}-title`}>Test retrieval</h3>
      <form className="form-row test-query__form" onSubmit={run} noValidate>
        <div className="field test-query__field">
          <label className="field__label" htmlFor={inputId}>Question</label>
          <input id={inputId} type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. burr on 3 mm steel" aria-invalid={state.status === 'invalid' ? 'true' : undefined} />
        </div>
        <div className="field test-query__limit">
          <label className="field__label" htmlFor={limitId}>Passages</label>
          <input
            id={limitId} type="number" inputMode="numeric" min="1" max={MAX_PASSAGES} step="1" value={limit}
            onChange={(e) => setLimit(e.target.value)} aria-invalid={state.status === 'invalid_limit' ? 'true' : undefined}
            aria-describedby={`${limitId}-hint`}
          />
          <span id={`${limitId}-hint`} className="visually-hidden">How many passages to show, 1 to {MAX_PASSAGES}</span>
        </div>
        <Button type="submit" variant="primary">Run test query</Button>
      </form>
      <p className="muted">Searches the documents as the agent does and shows the passages it would find, most relevant first.</p>
      {state.status === 'invalid' && <p className="form-error" role="alert">Enter a question.</p>}
      {state.status === 'invalid_limit' && <p className="form-error" role="alert">Choose 1 to {MAX_PASSAGES} passages.</p>}
      {state.status === 'loading' && <LoadingState label="Searching…" />}
      {state.status === 'error' && <ErrorState title="The test query failed" error={state.error} />}
      {state.status === 'success' && (state.results.length === 0
        ? <EmptyState title="No passages were found." />
        : (
          <ol className="passages" aria-label="Retrieved passages">
            {state.results.map((r, i) => (
              <li key={`${r.document}-${r.location}`} className="passage">
                <div className="row passage__head">
                  <strong>{r.document}</strong>
                  <span className="muted">{r.location}</span>
                  <span className="passage__score">Score {r.score.toFixed(2)}</span>
                  <span className="visually-hidden">, rank {i + 1}</span>
                </div>
                <blockquote className="passage__text">{r.text}</blockquote>
              </li>
            ))}
          </ol>
        ))}
    </section>
  )
}
