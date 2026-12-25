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
// Records the machine manuals' answers (/api/manuals) for the shape tests of the backend source
// (tests/data/backend-fixtures/), signed in as the local realm's operator (Factory-Admin). Run it against the local
// environment with sign-in and the RAG tool (backend/README.md, "Machine manuals"):
//
//   node scripts/record-manuals-fixtures.mjs               # BACKEND_URL, default http://localhost:8000
//
// It uploads a small Markdown manual `recorded-<time>.md`, waits until it is ingested, and deletes it again.
import { writeFileSync } from 'node:fs'
import { signIn } from './sign-in.mjs'

const BACKEND = (process.env.BACKEND_URL || 'http://localhost:8000').replace(/\/$/, '')
const OUT = new URL('../tests/data/backend-fixtures/', import.meta.url).pathname
const USER = { username: process.env.RECORD_USERNAME || 'operator', password: process.env.RECORD_PASSWORD || 'operator' }
const MANUAL = '# Oil temperature\nAbove 60 degrees the oil cooler is clogged or the pump is worn.\n# Filter\nReplace the filter every 2000 hours.\n'
let cookie = ''

async function call(method, path, body) {
  const response = await fetch(`${BACKEND}${path}`, {
    method,
    headers: {
      Cookie: cookie,
      ...(method === 'GET' ? {} : { 'X-XANA-Request': '1' }),
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const text = await response.text()
  return { method, path, status: response.status, body: text ? JSON.parse(text) : null }
}

function record(op, answer) {
  if (answer.status >= 400) throw new Error(`${op}: HTTP ${answer.status} ${JSON.stringify(answer.body)}`)
  // The upload's request body holds the whole file; the recording keeps the answer only.
  writeFileSync(`${OUT}${op}.json`, `${JSON.stringify(answer, null, 2)}\n`)
  console.log(`${op}: HTTP ${answer.status}`)
  return answer.body
}

cookie = await signIn(BACKEND, USER)
const name = `recorded-${Date.now().toString(36)}.md`
try {
  const dataUrl = `data:text/markdown;base64,${Buffer.from(MANUAL).toString('base64')}`
  const job = record('knowledgeBase.uploadDocument', await call('POST', '/api/manuals', { name, data_url: dataUrl }))
  let state
  for (let i = 0; i < 300; i++) {
    state = await call('GET', `/api/manuals/jobs/${encodeURIComponent(job.job_id)}`)
    if (['done', 'failed'].includes(state.body?.status)) break
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  record('knowledgeBase.getIngestJob', state)
  record('knowledgeBase.updateDescription', await call('PUT', `/api/manuals/${encodeURIComponent(name)}/description`, { description: 'Hydraulic press P-200' }))
  record('knowledgeBase.listDocuments', await call('GET', '/api/manuals'))
  record('knowledgeBase.query', await call('POST', '/api/manuals/search', { text: 'oil cooler temperature', limit: 3 }))
  record('knowledgeBase.deleteDocument', await call('DELETE', `/api/manuals/${encodeURIComponent(name)}`))
} finally {
  await call('POST', '/api/auth/logout')
}
console.log(`Fixtures written to ${OUT}`)
