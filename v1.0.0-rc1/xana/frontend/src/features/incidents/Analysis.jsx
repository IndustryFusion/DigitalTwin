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

import { percent } from '../../ui/format'
import { currentDecision, currentHypotheses, referenceLabels } from './runModel'

/** The colour of a confidence: green from 70 %, amber from 40 %, red below. */
export const confidenceColor = (value) => (value >= 0.7 ? 'high' : value >= 0.4 ? 'medium' : 'low')

function Confidence({ value }) {
  const level = confidenceColor(value)
  return (
    <>
      <span className={`hypothesis-card__pct confidence--${level}`}>{percent(value)}</span>
      <span className="confidence-bar" role="meter" aria-label="Confidence" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
        <span className={`confidence-bar__fill confidence--${level}`} style={{ width: `${Math.round(value * 100)}%` }} />
      </span>
    </>
  )
}

/** Hypotheses with confidence and evidence; validated ones replace the proposal. */
export function HypothesisList({ steps }) {
  const current = currentHypotheses(steps)
  if (!current) return null
  return (
    <section className="run-section" aria-labelledby="hypotheses-title">
      <h3 id="hypotheses-title" className="section-title">{current.validated ? 'Validated hypotheses' : 'Hypotheses'}</h3>
      <ol className="hypotheses">
        {current.hypotheses.map((h) => (
          <li key={h.id} className="hypothesis-card">
            <div className="hypothesis-card__head">
              <span className="hypothesis-card__title">{h.title}</span>
              <Confidence value={h.confidence} />
            </div>
            {h.evidence?.length > 0 && <p className="hypothesis-card__evidence">{h.evidence.join('; ')}</p>}
            {current.validated && h.validation && <p className="hypothesis-card__notes">{h.validation}</p>}
          </li>
        ))}
      </ol>
    </section>
  )
}

/** The agent's decision: root cause and recommended action (not while the run asks for more information). */
export function DecisionCard({ steps, status }) {
  const decision = currentDecision(steps)
  if (!decision || status === 'awaiting_input') return null
  const references = referenceLabels(decision)
  return (
    <section className="run-section" aria-labelledby="decision-title">
      <h3 id="decision-title" className="section-title">Decision</h3>
      <div className="decision-card">
        <div className="decision-card__row">
          <div className="decision-card__label">Root cause</div>
          <div className="decision-card__value">{decision.rootCause}</div>
        </div>
        <div className="decision-card__divider" />
        <div className="decision-card__row">
          <div className="decision-card__label">Recommended action</div>
          <div className="decision-card__value decision-card__value--action">{decision.recommendedAction}</div>
        </div>
        {references.length > 0 && (
          <>
            <div className="decision-card__divider" />
            <div className="decision-card__row">
              <div className="decision-card__label">From the documents (RAG)</div>
              <ul className="plain-list decision-card__value" aria-label="Documents the resolution relies on">{references.map((r) => <li key={r}>{r}</li>)}</ul>
            </div>
          </>
        )}
      </div>
    </section>
  )
}
