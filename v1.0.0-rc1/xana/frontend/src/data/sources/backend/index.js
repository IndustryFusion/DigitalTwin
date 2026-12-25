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
 * Backend data source: every operation of the interface comes from the backend. Nothing here uses the mock
 * source, and a test keeps it that way.
 */
import { alerts as backendAlerts } from './alerts'
import { dataspace as backendDataspace } from './dataspace'
import { entities as backendEntities } from './entities'
import { incidents as backendIncidents } from './incidents'
import { runs as backendRuns } from './runs'
import { session as backendSession } from './session'
import { streaming as backendStreaming } from './streaming'
import { kms as backendKms } from './kms'
import { knowledgeBase as backendKnowledgeBase } from './manuals'
import { system as backendSystem } from './system'
import { users as backendUsers } from './users'

export const session = backendSession
export const runs = backendRuns
export const incidents = backendIncidents
export const entities = backendEntities
export const alerts = backendAlerts
export const dataspace = backendDataspace
export const system = backendSystem
export const streaming = backendStreaming
export const kms = backendKms
export const knowledgeBase = backendKnowledgeBase
export const users = backendUsers

/** The operations of each area that the backend serves. */
export const SERVED = Object.fromEntries(
  Object.entries({ session, runs, incidents, entities, alerts, dataspace, knowledgeBase, system, streaming, kms, users }).map(([name, ops]) => [name, Object.keys(ops)]),
)

export const info = { name: 'backend' }
