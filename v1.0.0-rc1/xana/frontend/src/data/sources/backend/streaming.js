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
 * Stream processing (`/api/streaming`), read-only: the Flink overview, a job's backpressure and exceptions, Kafka
 * consumer lag.
 */
import { request, seg } from './http'

const fresh = (options) => (options?.fresh ? { fresh: 'true' } : {})

export const streaming = {
  getFlinkOverview: (options) => request('streaming', 'GET', '/api/streaming/flink', { params: fresh(options) }),
  getJobBackpressure: (jobId, options) =>
    request('streaming', 'GET', `/api/streaming/flink/jobs/${seg(jobId)}/backpressure`, { params: fresh(options) }),
  getJobExceptions: (jobId, options) =>
    request('streaming', 'GET', `/api/streaming/flink/jobs/${seg(jobId)}/exceptions`, {
      params: { ...fresh(options), ...(options?.limit ? { limit: String(options.limit) } : {}) },
    }),
  getKafkaLag: (options) => request('streaming', 'GET', '/api/streaming/kafka/lag', { params: fresh(options) }),
}
