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
import { chunkCount, KB_SIZE_LIMIT } from './kbContent'

/**
 * Mock implementation of the `knowledgeBase` area, the machine manuals:
 * documents, simulated ingestion jobs and retrieval by term overlap.
 */

/** Ingestion advances in steps of this duration (divided by the playback speed). */
export const INGEST_STEP_MS = 800
const STEPS = 5
/** Ingestion of a file whose name contains this word fails, to demonstrate failure. */
export const FAILING_NAME = 'corrupt'
/** The stage of a mock ingestion at each of its steps: queued, then the RAG tool's stages. */
const MOCK_STAGES = ['queued', 'parsing', 'chunking', 'embedding', 'describing']
export const FAILURE_REASON = 'The document could not be parsed: the file is damaged or encrypted.'
const DEFAULT_RESULTS = 8
const MAX_RESULTS = 20

export const DOCUMENT_TYPES = {
  pdf: ['application/pdf'],
  docx: ['application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
  pptx: ['application/vnd.openxmlformats-officedocument.presentationml.presentation'],
  html: ['text/html'],
  htm: ['text/html'],
  md: ['text/markdown', 'text/x-markdown', 'text/plain'],
  markdown: ['text/markdown', 'text/x-markdown', 'text/plain'],
}

/** Why a file cannot be ingested, or null. Accepted by extension and MIME type. */
export function fileProblem({ name, type, size }) {
  const ext = String(name ?? '').toLowerCase().split('.').pop()
  const types = DOCUMENT_TYPES[ext]
  if (!types || (type && !types.includes(type))) return 'Only PDF, Word (.docx), PowerPoint (.pptx), HTML and Markdown documents can be ingested.'
  if (size > KB_SIZE_LIMIT) return 'The file is larger than 45 MB.'
  return null
}

const STOP_WORDS = new Set(['the', 'and', 'for', 'with', 'what', 'when', 'how', 'why', 'does', 'are', 'was', 'from', 'that', 'this', 'which', 'after', 'before', 'into', 'our'])
const terms = (text) => [...new Set(String(text).toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [])].filter((t) => t.length > 2 && !STOP_WORDS.has(t))

/** Passages of an ingested file: Markdown is split into its sections; other files yield their title. */
function extractPassages({ name, type, dataUrl }) {
  const markdown = /\.(md|markdown)$/i.test(name) || type === 'text/markdown'
  const text = markdown ? decodeDataUrl(dataUrl) : null
  if (!text) return [{ location: 'page 1', text: `${name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ')}.` }]
  const sections = []
  let current = { location: 'section 1', lines: [] }
  for (const line of text.slice(0, 20_000).split(/\r?\n/)) {
    const heading = line.match(/^#{1,6}\s+(.*)$/)
    if (heading) {
      if (current.lines.join(' ').trim()) sections.push(current)
      current = { location: `section ${heading[1].trim()}`, lines: [] }
    } else {
      current.lines.push(line)
    }
  }
  if (current.lines.join(' ').trim()) sections.push(current)
  return sections.map((s) => ({ location: s.location, text: s.lines.join(' ').replace(/\s+/g, ' ').trim().slice(0, 600) }))
}

function decodeDataUrl(dataUrl) {
  const match = String(dataUrl ?? '').match(/^data:[^,]*?(;base64)?,(.*)$/s)
  if (!match) return null
  try {
    if (!match[1]) return decodeURIComponent(match[2])
    const bytes = Uint8Array.from(atob(match[2]), (c) => c.charCodeAt(0))
    return new TextDecoder().decode(bytes)
  } catch {
    return null
  }
}

export function createKnowledgeBaseArea(store) {
  const withControls = (fn) => async (...args) => {
    await applyControls('knowledgeBase')
    advance()
    return fn(...args)
  }
  const fail = (kind, message) => new DataError('knowledgeBase', kind, message)
  const speed = () => Number(currentControls().speed) || 1

  /** Moves every running job forward according to the time elapsed since it started. */
  function advance() {
    const now = Date.now()
    const running = Object.values(store.get().kb.jobs).filter((j) => ['queued', 'processing'].includes(j.status))
    if (running.length === 0) return
    store.update((s) => {
      for (const job of Object.values(s.kb.jobs)) {
        if (!['queued', 'processing'].includes(job.status)) continue
        const step = Math.min(STEPS, Math.floor(((now - job.startedAt) * speed()) / INGEST_STEP_MS))
        job.progress = step / STEPS
        job.status = step === 0 ? 'queued' : 'processing'
        // The steps the RAG tool reports: reading, sections, indexing (counted), description.
        const stage = MOCK_STAGES[step] ?? null
        if (stage !== job.stage) Object.assign(job, { stage, stageSince: stage ? new Date(now).toISOString() : null })
        job.total = stage === 'embedding' ? job.passages.length * 2 + 2 : null
        job.processed = stage === 'embedding' ? Math.ceil(job.total / 2) : null
        const doc = s.kb.documents.find((d) => d.jobId === job.jobId)
        if (job.fails && step >= 3) {
          Object.assign(job, { status: 'failed', error: FAILURE_REASON, passages: [] })
        } else if (step === STEPS) {
          job.status = 'done'
          job.chunks = chunkCount(job.size, job.passages.length)
          s.kb.passages.push(...job.passages.map((p) => ({ document: job.name, ...p })))
          job.passages = []
        }
        if (doc) Object.assign(doc, { status: job.status, chunks: job.chunks ?? 0, error: job.error ?? null })
      }
      return s
    })
  }

  const findDocument = (name) => store.get().kb.documents.find((d) => d.name === name)
  const running = (job) => ['queued', 'processing'].includes(job.status)
  const stageOf = (job) => (running(job)
    ? { stage: job.stage ?? 'queued', stageSince: job.stageSince ?? null, processed: job.processed ?? null, total: job.total ?? null }
    : { stage: null, stageSince: null, processed: null, total: null })
  const jobResult = (job) => ({
    jobId: job.jobId, name: job.name, status: job.status, progress: job.progress,
    error: job.error ?? null, chunks: job.chunks ?? null, ...stageOf(job),
  })

  return {
    listDocuments: withControls(() => {
      const { documents, jobs } = store.get().kb
      return [...documents]
        .sort((a, b) => b.uploadedAt.localeCompare(a.uploadedAt) || a.name.localeCompare(b.name))
        .map((d) => {
          const job = d.jobId ? jobs[d.jobId] : null
          return { ...structuredClone(d), progress: job ? job.progress : null, ...(job ? stageOf(job) : {}) }
        })
    }),

    uploadDocument: withControls(({ file } = {}) => {
      if (!file?.name) throw fail('invalid', 'Choose a file to upload.')
      const problem = fileProblem(file)
      if (problem) throw fail('invalid', `${file.name}: ${problem}`)
      if (findDocument(file.name)) throw fail('conflict', `${file.name} is already in the documents; delete it first to ingest it again.`)
      let jobId
      store.update((s) => {
        jobId = `job-${s.counters.job++}`
        s.kb.jobs[jobId] = {
          jobId, name: file.name, status: 'queued', progress: 0, error: null, chunks: null,
          size: file.size, startedAt: Date.now(), fails: file.name.toLowerCase().includes(FAILING_NAME), passages: extractPassages(file),
        }
        s.kb.documents.push({ name: file.name, status: 'queued', uploadedAt: new Date().toISOString(), size: file.size, chunks: 0, description: '', error: null, jobId })
        return s
      })
      return { jobId }
    }),

    getIngestJob: withControls((jobId) => {
      const job = store.get().kb.jobs[jobId]
      if (!job) throw fail('not_found', `Ingestion job ${jobId} does not exist.`)
      return jobResult(job)
    }),

    updateDescription: withControls((name, description) => {
      if (!findDocument(name)) throw fail('not_found', `${name} is not in the documents.`)
      store.update((s) => {
        s.kb.documents.find((d) => d.name === name).description = String(description ?? '').trim()
        return s
      })
    }),

    deleteDocument: withControls((name) => {
      const doc = findDocument(name)
      if (!doc) throw fail('not_found', `${name} is not in the documents.`)
      store.update((s) => {
        s.kb.documents = s.kb.documents.filter((d) => d.name !== name)
        s.kb.passages = s.kb.passages.filter((x) => x.document !== name)
        if (doc.jobId) delete s.kb.jobs[doc.jobId]
        return s
      })
    }),

    query: withControls(({ text, limit = DEFAULT_RESULTS } = {}) => {
      if (!Number.isInteger(limit) || limit < 1 || limit > MAX_RESULTS) throw fail('invalid', `Choose 1 to ${MAX_RESULTS} passages.`)
      const wanted = terms(text)
      if (wanted.length === 0) throw fail('invalid', 'Enter a question.')
      const done = new Set(store.get().kb.documents.filter((d) => d.status === 'done').map((d) => d.name))
      return store.get().kb.passages
        .filter((x) => done.has(x.document))
        .map((x) => {
          const words = terms(`${x.location} ${x.text}`)
          const hits = wanted.filter((t) => words.some((w) => w === t || (t.length > 4 && w.startsWith(t.slice(0, -1)))))
          return { document: x.document, location: x.location, text: x.text, score: Math.round((hits.length / wanted.length) * 100) / 100 }
        })
        .filter((x) => x.score > 0)
        .sort((a, b) => b.score - a.score || a.document.localeCompare(b.document) || a.location.localeCompare(b.location))
        .slice(0, limit)
    }),
  }
}
