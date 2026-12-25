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

/** KMS packages through the backend's `/api/kms` routes. */
export const kms = {
  getKmsState: () => request('kms', 'GET', '/api/kms'),
  // A package can be large: allow a minute to send it.
  uploadPackage: ({ name, dataUrl }) =>
    request('kms', 'POST', '/api/kms/packages', { body: { name, data_url: dataUrl }, timeoutMs: 60_000 }),
  removePackage: (digest) => request('kms', 'DELETE', `/api/kms/packages/${encodeURIComponent(digest)}`),
  startAction: ({ target, action, digest = null, dryRun = true }) =>
    request('kms', 'POST', '/api/kms/actions', { body: { target, action, digest, dry_run: dryRun } }),
  getAction: (job) => request('kms', 'GET', `/api/kms/actions/${seg(job)}`),
  listKmsHistory: (options) =>
    request('kms', 'GET', '/api/kms/history', { params: options?.limit ? { limit: String(options.limit) } : {} }),
}
