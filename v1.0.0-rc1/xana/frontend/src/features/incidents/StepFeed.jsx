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

import { useId, useState } from 'react'
import { MESSAGE_KINDS } from '../../data/conversationActs'
import { Link, paths } from '../../app/router'
import { StatusBadge } from '../../ui/components'
import { StructuredFields } from '../../ui/structured'
import { formatTime, humanize, percent } from '../../ui/format'
import { feedSteps, referenceLabels, stepLabel } from './runModel'

const SENDERS = { operator: 'Operator', agent: 'Incident agent', machine_builder: 'Machine builder' }
const count = (list, one, many) => `${list?.length ?? 0} ${list?.length === 1 ? one : many}`
const SHOWN_PASSAGES = 3

/** What a retrieval step found, or why it found nothing. */
function retrieval(o, purpose) {
  const source = o.sources?.[0]
  if (source?.status === 'unavailable' || !o.passages?.length) return source?.detail ?? 'No passages found.'
  const documents = new Set(o.passages.map((p) => p.document))
  return `${count(o.passages, 'passage', 'passages')} from ${documents.size} ${documents.size === 1 ? 'document' : 'documents'} ${purpose}`
}

/** One-line summaries of known step kinds. */
const SUMMARIES = {
  observe: (o) => `Found ${count(o.entities, 'entity', 'entities')}, ${count(o.signals, 'signal', 'signals')}${o.partialData ?? o.partial_data ? '; continuing with partial data' : ''}`,
  retrieve_manuals: (o) => retrieval(o, 'for the issue'),
  retrieve_evidence: (o) => retrieval(o, 'for the hypotheses'),
  hypothesize: (o) => `Generated ${count(o.hypotheses, 'hypothesis', 'hypotheses')}`,
  validate: (o) => `${count(o.hypotheses, 'hypothesis', 'hypotheses')} survived validation`,
  decide: (o) => (o.rootCause ? `Root cause: ${o.rootCause}` : 'Decision pending…'),
  act: (o) => o.action,
  clarification: (o) => `Operator clarified: “${o.text || 'files only'}”${o.files?.length ? ` with ${count(o.files, 'file', 'files')}` : ''}`,
  resolution: (o) => (o.confirmed ? `Operator confirmed: ${o.rootCause}` : `Operator rejected “${o.rootCause}”: ${o.reason}`),
  escalate: (o) => `Support request ${o.escalationRef} sent to ${o.recipient}`,
  suggest: (o) => `${count(o.suggestions, 'suggested act', 'suggested acts')} for the conversation`,
  policy_check: (o) => o.decision,
  message: (o) => `${SENDERS[o.sender] ?? o.sender} (${MESSAGE_KINDS[o.act] ?? o.act}): ${o.text}`,
}

/** Short preview of any structured output: "Passages: 2 items · Query: …". */
function genericSummary(output) {
  if (!output || typeof output !== 'object') return String(output ?? '')
  return Object.entries(output).slice(0, 3).map(([k, v]) => {
    const value = Array.isArray(v) ? `${v.length} ${v.length === 1 ? 'item' : 'items'}`
      : v && typeof v === 'object' ? `${Object.keys(v).length} fields`
        : String(v).length > 60 ? `${String(v).slice(0, 57)}…` : String(v)
    return `${humanize(k)}: ${value}`
  }).join(' · ')
}

function PolicyCheck({ output }) {
  return (
    <StructuredFields value={{ tier: output.tier, recipient: output.recipient, sent: output.sent, withheld: output.withheld }} />
  )
}

/** The best passages a retrieval step found: document, place and the start of the text. */
function FoundPassages({ passages }) {
  if (!passages?.length) return null
  return (
    <ul className="plain-list step__passages" aria-label="Passages found in the documents">
      {passages.slice(0, SHOWN_PASSAGES).map((p) => (
        <li key={p.id ?? `${p.document}-${p.location}`}>
          <strong>{p.document}</strong>{p.location && <span className="muted">, {p.location}</span>}: {p.text}
        </li>
      ))}
    </ul>
  )
}

const CRITERIA = { machine: 'matches the machine', issue: 'helps with the issue', only: 'the only document', all: 'all searched' }

/** Which documents a retrieval chose, and why: the criterion it meets and the words that match. */
function ChosenDocuments({ selection }) {
  if (!selection?.length) return null
  return (
    <ul className="plain-list step__passages" aria-label="Documents chosen">
      {selection.map((d) => (
        <li key={d.name}>
          <strong>{d.name}</strong> <span className="muted">({CRITERIA[d.criterion] ?? d.criterion})</span>: {d.reason}
        </li>
      ))}
    </ul>
  )
}

/** Hypotheses the validation removed for a confidence below 0.20. */
function Dropped({ dropped }) {
  if (!dropped?.length) return null
  return (
    <p className="step__references">
      <span className="muted">Removed below 0.20: </span>
      {dropped.map((d) => `${d.title} (${d.verdict}, ${percent(d.confidence)})`).join('; ')}
    </p>
  )
}

/** The places in the manuals a decision relied on. */
function References({ decision }) {
  const labels = referenceLabels(decision)
  if (!labels.length) return null
  return (
    <p className="step__references">
      <span className="muted">Based on the documents (RAG): </span>{labels.join('; ')}
    </p>
  )
}

/** The active alerts an observe step found, each opening the alert. */
function ObservedAlerts({ alerts }) {
  if (!alerts?.length) return null
  return (
    <ul className="plain-list step__alerts" aria-label="Active alerts">
      {alerts.map((a) => (
        <li key={a.id ?? `${a.resource}-${a.event}`}>
          <StatusBadge kind="severity" value={a.severity} />{' '}
          {a.id ? <Link to={paths.alert(a.id)}>{a.event}</Link> : a.event}
          {' '}<span className="mono">{a.resource}</span>: {a.text}
        </li>
      ))}
    </ul>
  )
}

/** Extra lists of a step (documents, passages, alerts, removed hypotheses, references), shown with its details. */
function StepExtras({ step }) {
  return (
    <>
      {step.node === 'policy_check' && <PolicyCheck output={step.output} />}
      {step.node === 'observe' && <ObservedAlerts alerts={step.output?.alerts} />}
      {step.node === 'retrieve_manuals' && <ChosenDocuments selection={step.output?.selection} />}
      {step.node.startsWith('retrieve_') && <FoundPassages passages={step.output?.passages} />}
      {step.node === 'validate' && <Dropped dropped={step.output?.dropped} />}
      {step.node === 'decide' && <References decision={step.output} />}
    </>
  )
}

/** One step of the feed: a badge with its kind and a one-line summary; details on request. */
export function StepItem({ step, showInput = false }) {
  const [open, setOpen] = useState(false)
  const detailsId = useId()
  const label = stepLabel(step.node)
  const summary = SUMMARIES[step.node]?.(step.output ?? {}) ?? genericSummary(step.output)
  const kind = SUMMARIES[step.node] ? step.node : 'generic'
  return (
    <li className={`step step--${kind}`} data-node={step.node}>
      <div className="step__line">
        <span className={`step-badge step-badge--${kind}`}>{label}</span>
        <span className="step__summary">{summary}</span>
        <time className="visually-hidden" dateTime={step.at}>{formatTime(step.at)}</time>
        <button type="button" className="step__toggle" aria-expanded={open} aria-controls={detailsId} onClick={() => setOpen((o) => !o)}>
          {open ? 'Hide details' : 'Show details'}<span className="visually-hidden"> of {label} step</span>
        </button>
      </div>
      {open && (
        <div id={detailsId} className="step__details">
          <StepExtras step={step} />
          {showInput && (
            <section aria-label={`Input of ${label} step`}>
              <h4 className="step__details-title">Input</h4>
              <StructuredFields value={step.input} />
            </section>
          )}
          <section aria-label={`Output of ${label} step`}>
            {showInput && <h4 className="step__details-title">Output</h4>}
            <StructuredFields value={step.output} />
          </section>
        </div>
      )}
    </li>
  )
}

/** Agent steps in the order they completed; new steps appear at the end. */
export default function StepFeed({ steps, running }) {
  const shown = feedSteps(steps)
  return (
    <section className="step-feed" aria-labelledby="step-feed-title">
      <h3 id="step-feed-title" className="visually-hidden">Agent steps</h3>
      {shown.length === 0 && (
        <p className="muted">{running ? 'Diagnostics in progress…' : 'No diagnostic steps recorded.'}</p>
      )}
      <ol className="step-feed__list">
        {shown.map((step, i) => <StepItem key={`${i}-${step.node}`} step={step} />)}
      </ol>
      {running && shown.length > 0 && (
        <p className="step-feed__progress" role="status">
          <span className="spinner" aria-hidden="true" /> The agent is working…
        </p>
      )}
    </section>
  )
}
