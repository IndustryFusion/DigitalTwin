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

import { useState } from 'react'
import { Tabs } from '../../ui/components'
import { paneReader, usePane } from '../../ui/panes'
import AllowedContexts from './AllowedContexts'
import BulkDeletions from './BulkDeletions'
import HealthSection, { AccessSection } from './HealthSection'
import KnowledgeBase from './KnowledgeBase'
import ServiceSettings from './ServiceSettings'
import SessionSection from './SessionSection'
import './system.css'

/** The panes of the System area, each with its own address: /system#<id>. The first is the default. */
export const SYSTEM_PANES = [
  { id: 'health', label: 'Health' },
  { id: 'access', label: 'Access' },
  { id: 'configuration', label: 'Configuration' },
  { id: 'logs', label: 'Logs' },
  { id: 'documents', label: 'Documents (RAG)' },
]
// Addresses the panes had before, still followed.
const ALIASES = { manuals: 'documents' }

/** The pane the address names, or the first. */
export const paneOf = paneReader(SYSTEM_PANES.map((p) => p.id), ALIASES)

/**
 * System area in panes: Health (the dependencies), Access (the session and what the operator may do),
 * Configuration (service settings and the contexts an imported entity may name), Logs (the record of bulk
 * deletions) and Documents (RAG) (the documents the agent searches). Each section keeps its own role rules.
 */
export default function System() {
  const [round, setRound] = useState(0)
  const [pane, choose] = usePane(paneOf)
  const checkAgain = () => setRound((r) => r + 1)
  const content = {
    health: <HealthSection round={round} onCheckAgain={checkAgain} />,
    access: <div className="stack"><SessionSection /><AccessSection /></div>,
    configuration: <div className="stack"><ServiceSettings onSaved={checkAgain} /><AllowedContexts /></div>,
    logs: <BulkDeletions />,
    documents: <KnowledgeBase />,
  }
  return (
    <section className="page system" aria-labelledby="page-title">
      <div className="page__header">
        <h1 id="page-title">System</h1>
      </div>
      <Tabs label="System panes" value={pane} onChange={choose} tabs={SYSTEM_PANES.map((p) => ({ ...p, content: content[p.id] }))} />
    </section>
  )
}
