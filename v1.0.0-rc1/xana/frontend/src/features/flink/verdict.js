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

/**
 * The one verdict on stream processing, computed once from the Flink overview's reading and shown only in the Health
 * pane's Cluster section: the overview's health while Flink can be read (healthy, degraded or unhealthy, with its
 * reason); unhealthy while it can't, with the error as the reason and the address tried; none before the first answer.
 *
 * @param {{ status: 'loading' | 'success' | 'error', data?: object, error?: object }} result the overview's useData result
 * @returns {{ status: 'healthy' | 'degraded' | 'unhealthy', reason: string | null, probe: string | null } | null}
 */
export function streamVerdict(result) {
  if (result?.status === 'error') {
    return {
      status: 'unhealthy',
      reason: result.error?.message || "Flink can't be read.",
      probe: result.error?.details?.probe ?? null,
    }
  }
  const health = result?.data?.health
  if (!health) return null
  return { status: health.status, reason: health.reason ?? null, probe: null }
}
