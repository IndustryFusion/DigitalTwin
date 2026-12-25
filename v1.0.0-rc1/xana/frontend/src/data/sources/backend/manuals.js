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

import { request, seg } from './http'

/**
 * The machine manuals through the backend's `/api/manuals` routes: always the operator's realm, which the backend
 * chooses, never the UI. Answers are mapped to camelCase by `request`.
 */
export const knowledgeBase = {
  listDocuments: () => request('knowledgeBase', 'GET', '/api/manuals'),
  // A document can be large: allow two minutes to send it.
  uploadDocument: ({ file }) =>
    request('knowledgeBase', 'POST', '/api/manuals', { body: { name: file.name, data_url: file.dataUrl }, timeoutMs: 120_000 }),
  getIngestJob: (jobId) => request('knowledgeBase', 'GET', `/api/manuals/jobs/${seg(jobId)}`),
  updateDescription: (name, description) =>
    request('knowledgeBase', 'PUT', `/api/manuals/${seg(name)}/description`, { body: { description } }),
  deleteDocument: (name) => request('knowledgeBase', 'DELETE', `/api/manuals/${seg(name)}`),
  query: ({ text, limit = 8 }) => request('knowledgeBase', 'POST', '/api/manuals/search', { body: { text, limit } }),
}
