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

/** Upload rules of the machine manuals: PDF, Word, PowerPoint, HTML and Markdown, by extension and MIME type, up to 45 MB (as base64 it stays within the 64 MB a request may have). */

export const MAX_DOCUMENT_BYTES = 45 * 1024 * 1024

const MARKDOWN = ['text/markdown', 'text/x-markdown', 'text/plain']
export const DOCUMENT_TYPES = {
  pdf: ['application/pdf'],
  docx: ['application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
  pptx: ['application/vnd.openxmlformats-officedocument.presentationml.presentation'],
  html: ['text/html'],
  htm: ['text/html'],
  md: MARKDOWN,
  markdown: MARKDOWN,
}

export const ACCEPT = [...Object.keys(DOCUMENT_TYPES).map((ext) => `.${ext}`), ...new Set(Object.values(DOCUMENT_TYPES).flat())].join(',')

/** Why a file is refused, or null. An empty MIME type (unknown to the browser) is judged by the extension. */
export function documentProblem(file) {
  const ext = file.name.toLowerCase().split('.').pop()
  const types = DOCUMENT_TYPES[ext]
  if (!types || (file.type && !types.includes(file.type))) return 'only PDF, Word (.docx), PowerPoint (.pptx), HTML and Markdown documents can be added'
  if (file.size > MAX_DOCUMENT_BYTES) return 'the file is larger than 45 MB'
  return null
}

export function readAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

export const ACTIVE_INGEST = ['queued', 'processing']

/** How many passages the test search shows: by default as many as the agent's validation takes, at most 20. */
export const DEFAULT_PASSAGES = 8
export const MAX_PASSAGES = 20

/** The steps of an ingestion, in order, as operators read them. */
export const INGEST_STEPS = [
  { id: 'parsing', label: 'Reading the document: text, tables and figures' },
  { id: 'chunking', label: 'Splitting it into sections' },
  { id: 'embedding', label: 'Indexing sections and figures' },
  { id: 'describing', label: 'Writing a description for the agent' },
]
const OTHER_STAGES = {
  queued: 'Waiting to start',
  downloading_models: 'Preparing the document reader (first time only)',
}

/** How long something has run, from `since` to `now`: "45 s", "3 min", "1 h 5 min"; null without a start. */
export function elapsed(since, now = Date.now()) {
  const start = Date.parse(since ?? '')
  if (Number.isNaN(start)) return null
  const s = Math.max(0, Math.round((now - start) / 1000))
  if (s < 60) return `${s} s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`
}

/**
 * What a running ingestion is doing, for one line under its status: the step and its number, the count while
 * indexing, and how long the step has run. `{ text, step, steps, fraction }`; fraction is null when no count is
 * known, so a moving bar shows that work goes on.
 */
export function ingestStage({ stage, stageSince, processed, total }, now = Date.now()) {
  const index = INGEST_STEPS.findIndex((s) => s.id === stage)
  const time = elapsed(stageSince, now)
  const parts = []
  if (index >= 0) parts.push(`Step ${index + 1} of ${INGEST_STEPS.length}: ${INGEST_STEPS[index].label}`)
  else parts.push(OTHER_STAGES[stage] ?? OTHER_STAGES.queued)
  const counted = stage === 'embedding' && Number.isInteger(processed) && Number.isInteger(total) && total > 0
  if (counted) parts.push(`${processed} of ${total}`)
  if (time) parts.push(`for ${time}`)
  return {
    text: parts.join(' · '),
    step: index >= 0 ? index + 1 : null,
    steps: INGEST_STEPS.length,
    fraction: counted ? Math.min(1, processed / total) : null,
  }
}
export const INGEST_POLL_MS = 1000
