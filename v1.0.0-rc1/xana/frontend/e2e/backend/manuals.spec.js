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

// The machine manuals against a real backend with the RAG tool (backend/README.md, "Documents (RAG)"), signed in as
// the local realm's operator (Factory-Admin): a manual just under the 45 MB limit passes every hop (the UI's proxy,
// the backend, the tool's gateway and its ingestion), one just over is refused naming the limit, in the UI and by the
// backend itself. The file name is the one that failed: German, with a space. Runs only when asked:
// XANA_E2E_MANUALS=1, with XANA_E2E_SIGNIN's environment and RAG_GATEWAY_URL set on the backend.
import { expect, test } from '@playwright/test'
import { signIn } from './keycloak'

test.skip(!process.env.XANA_E2E_MANUALS, 'Set XANA_E2E_MANUALS=1 with a backend that has sign-in and the RAG tool')
test.describe.configure({ mode: 'serial' })

const OPERATOR = { username: 'operator', password: 'operator' }
const CUBE = 'Installationsanleitung CUBE.pdf'
const MIB = 1024 * 1024
const pdfOf = (size) => ({ name: CUBE, mimeType: 'application/pdf', buffer: Buffer.concat([Buffer.from('%PDF-1.4\n'), Buffer.alloc(size - 9, 32)]) })

test('a manual just under the limit reaches the RAG tool; one just over is refused naming the limit', async ({ page }) => {
  test.setTimeout(240_000)
  await signIn(page, OPERATOR, '/system#documents')
  const kb = page.getByRole('region', { name: 'Documents (RAG)' })
  await expect(kb.getByText('up to 45 MB each')).toBeVisible()

  await kb.getByLabel('Or choose files').setInputFiles(pdfOf(45 * MIB + 1))
  await expect(kb.getByRole('alert')).toHaveText(`${CUBE} was refused: the file is larger than 45 MB.`)

  // The backend refuses it as well, whoever sends it.
  const over = await page.request.post('/api/manuals', {
    headers: { 'X-XANA-Request': '1' },
    data: { name: CUBE, data_url: `data:application/pdf;base64,${pdfOf(45 * MIB + 1).buffer.toString('base64')}` },
    timeout: 120_000,
  })
  expect(over.status()).toBe(422)
  expect((await over.json()).error.message).toBe(`${CUBE} is too large: a document may have at most 45 MB.`)

  await kb.getByLabel('Or choose files').setInputFiles(pdfOf(45 * MIB - 1024))
  const row = kb.locator(`tr[data-document="${CUBE}"]`)
  await expect(row).toBeVisible({ timeout: 180_000 })
  await expect(kb.getByRole('alert')).toHaveCount(0)

  // Clean up: the tool may still be ingesting it; deleting removes it either way.
  const gone = await page.request.delete(`/api/manuals/${encodeURIComponent(CUBE)}`, { headers: { 'X-XANA-Request': '1' } })
  expect(gone.status()).toBe(204)
})
