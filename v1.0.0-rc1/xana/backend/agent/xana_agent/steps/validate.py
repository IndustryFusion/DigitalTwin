#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""VALIDATE: critically check every hypothesis against the machine's data, as a judge with fixed scoring rules.

    1. baseline   the last 2 h, in 5-minute buckets, of the attributes that changed during observe
    2. plan       targeted checks per hypothesis, each with what would confirm and what would refute it
    3. execute    the planned history queries and entity reads, within fixed limits
    4. judge      verdict and confidence by mandatory scoring rules, on the collected evidence only

The limits of the semantic model (the SHACL shapes of the machine's types) and the manual excerpts calibrate the
judgment. The rules' caps are also applied to the answer, so that a model that ignores them cannot raise a
confidence above what its own verdict allows; a hypothesis below 0.20 is removed and listed as dropped.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from xana_agent.schemas import PlannedLookup, PlannedQuery, ValidatedHypothesisList, ValidationPlan
from xana_agent.state import AgentState
from xana_agent.steps import Deps, ask, facts, source_error, step
from xana_agent.steps.retrieve import for_prompt

MAX_QUERIES = 6
MAX_LOOKUPS = 3
QUERIES_PER_HYPOTHESIS = 2
LOOKUPS_PER_HYPOTHESIS = 1
MAX_WINDOW_H = 168
MAX_BUCKETS = 96
MANUAL_PASSAGES = 8
BASELINE_WINDOW = timedelta(hours=2)
BASELINE_BUCKET = timedelta(minutes=5)
MAX_BASELINE = 15
MAX_LIMITS = 12
LIMIT_TIMEOUT_S = 5
# The scoring rules' caps by verdict, and without any collected evidence.
CAPS = {"refuted": 0.10, "inconclusive": 0.50, "plausible": 0.75, "confirmed": 0.90}
NO_EVIDENCE_CAP = 0.30
DROP_BELOW = 0.20


def _rows(buckets: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "start": b.start.isoformat(),
            "min": round(b.minimum, 4),
            "max": round(b.maximum, 4),
            "avg": round(b.average, 4),
            "last": round(b.last, 4),
            "n": b.count,
        }
        for b in buckets
    ]


def trim(plan: ValidationPlan, observed: set[str]) -> tuple[list[PlannedQuery], list[PlannedLookup]]:
    """Keeps checks of observed entities only, without duplicates, within the limits per hypothesis and per round."""
    queries: dict[tuple[str, str], PlannedQuery] = {}
    per_hypothesis: dict[str, int] = {}
    for query in plan.queries:
        if query.entity_id not in observed or not query.attribute:
            continue
        if per_hypothesis.get(query.hypothesis_id, 0) >= QUERIES_PER_HYPOTHESIS:
            continue
        if (query.entity_id, query.attribute) not in queries:
            queries[(query.entity_id, query.attribute)] = query
            per_hypothesis[query.hypothesis_id] = per_hypothesis.get(query.hypothesis_id, 0) + 1
    lookups: dict[str, PlannedLookup] = {}
    looked: dict[str, int] = {}
    for lookup in plan.lookups:
        if lookup.entity_id not in observed or looked.get(lookup.hypothesis_id, 0) >= LOOKUPS_PER_HYPOTHESIS:
            continue
        if lookup.entity_id not in lookups:
            lookups[lookup.entity_id] = lookup
            looked[lookup.hypothesis_id] = looked.get(lookup.hypothesis_id, 0) + 1
    return list(queries.values())[:MAX_QUERIES], list(lookups.values())[:MAX_LOOKUPS]


def _window(query: PlannedQuery) -> tuple[timedelta, timedelta]:
    window_h = min(max(query.window_hours, 0.25), MAX_WINDOW_H)
    bucket_min = max(query.bucket_minutes, 1, window_h * 60 / MAX_BUCKETS)
    return timedelta(hours=window_h), timedelta(minutes=round(bucket_min))


async def _baseline(state: AgentState, deps: Deps, missing: list[str]) -> list[dict[str, Any]]:
    """Phase 1: the recent history of the attributes that changed, where it varies."""
    changed = [s for s in state["signals"] if s.get("changed")][:MAX_BASELINE]
    found = []
    for signal in changed:
        entity_id, attribute = signal["entity_id"], signal["attribute"]
        try:
            buckets = await deps.history.metrics(entity_id, attribute, BASELINE_WINDOW, BASELINE_BUCKET)
        except Exception as exc:
            if not state.get("history_missing"):
                missing.append(f"baseline of {entity_id} {attribute}: {source_error(exc, 'Time-series database')}")
            continue
        if len({b.last for b in buckets}) > 1:
            found.append({"entity_id": entity_id, "attribute": attribute, "buckets": _rows(buckets)})
    return found


async def _limits(state: AgentState, deps: Deps) -> list[dict[str, Any]]:
    """The semantic model's limits and allowed values of the observed numeric attributes, where it has any."""
    if deps.limits is None:
        return []
    entities = state["entities"]
    wanted = []
    for signal in state["signals"]:
        entity_type = (entities.get(signal["entity_id"]) or {}).get("type")
        if entity_type and (entity_type, signal["attribute"]) not in {(w[1], w[2]) for w in wanted}:
            wanted.append((signal, entity_type, signal["attribute"]))
    wanted = wanted[:MAX_LIMITS]

    async def one(entity_type: str, attribute: str) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(deps.limits.hints(entity_type, attribute), LIMIT_TIMEOUT_S)
        except Exception:
            return {"hint_type": "none"}

    hints = await asyncio.gather(*(one(t, a) for _, t, a in wanted))
    found = []
    for (signal, entity_type, attribute), hint in zip(wanted, hints, strict=True):
        if hint.get("hint_type") in (None, "none", "datatype"):
            continue
        entry: dict[str, Any] = {"entity_id": signal["entity_id"], "type": entity_type, "attribute": attribute}
        if hint.get("values"):
            entry["allowed"] = hint["values"][:20]
        for key in ("minimum", "maximum"):
            if hint.get(key) is not None:
                entry[key] = hint[key]
        if signal.get("value") is not None:
            entry["current"] = signal["value"]
        found.append(entry)
    return found


def capped(verdict: str, confidence: float, any_evidence: bool) -> float:
    """The confidence within the scoring rules: the cap of its verdict, and without any evidence at most 0.30."""
    cap = CAPS.get(verdict, 0.50)
    if not any_evidence:
        cap = min(cap, NO_EVIDENCE_CAP)
    return round(min(confidence, cap), 4)


async def validate(state: AgentState, deps: Deps) -> dict[str, Any]:
    run = state["input"]
    hypotheses = state["hypotheses"]
    entities = state["entities"]
    machine_id = state["machine"]["id"]
    observed = set(entities) or {machine_id}
    missing = [f"attribute history: {state['history_missing']}"] if state.get("history_missing") else []

    baseline, limits = await asyncio.gather(_baseline(state, deps, missing), _limits(state, deps))

    plan = await ask(
        deps,
        "validate",
        ValidationPlan,
        "validate_plan",
        machine=state["machine"],
        issue=run.issue,
        hypotheses=hypotheses,
        entities=[{"id": e["id"], "type": e["type"], "name": e["name"]} for e in entities.values()]
        or [{"id": machine_id}],
        signals=[{k: s[k] for k in ("entity_id", "attribute", "name")} for s in state["signals"]],
        collected=[f"{b['entity_id']} {b['attribute']}" for b in baseline],
        max_queries=MAX_QUERIES,
        max_lookups=MAX_LOOKUPS,
    )
    queries, lookups = trim(plan, observed)

    checks: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for query in queries:
        window, bucket = _window(query)
        check = {
            "hypothesis_id": query.hypothesis_id,
            "kind": "history",
            "entity_id": query.entity_id,
            "attribute": query.attribute,
            "window_hours": window.total_seconds() / 3600,
            "bucket_minutes": bucket.total_seconds() / 60,
            "rationale": query.rationale,
        }
        checks.append(check)
        try:
            rows = _rows(await deps.history.metrics(query.entity_id, query.attribute, window, bucket))
            results.append({**check, "buckets": rows} if rows else {**check, "error": "No data in the window."})
        except Exception as exc:
            error = source_error(exc, "Time-series database")
            results.append({**check, "error": error})
            if not state.get("history_missing"):
                missing.append(f"history of {query.entity_id} {query.attribute}: {error}")
    for lookup in lookups:
        check = {
            "hypothesis_id": lookup.hypothesis_id,
            "kind": "lookup",
            "entity_id": lookup.entity_id,
            "rationale": lookup.rationale,
        }
        checks.append(check)
        try:
            entity = await deps.context.get(lookup.entity_id)
            results.append({**check, "entity": facts(entity)} if entity else {**check, "error": "Entity not found."})
        except Exception as exc:
            error = source_error(exc, "Context broker")
            results.append({**check, "error": error})
            missing.append(f"current values of {lookup.entity_id}: {error}")

    answer = await ask(
        deps,
        "validate",
        ValidatedHypothesisList,
        "validate",
        machine=state["machine"],
        issue=run.issue,
        clarifications=run.clarifications,
        hypotheses=hypotheses,
        baseline=baseline,
        results=results,
        limits=limits,
        signals=state["signals"],
        missing=missing,
        manuals=for_prompt(state.get("evidence", []), MANUAL_PASSAGES),
    )
    any_evidence = bool(baseline or limits or state.get("evidence") or any("error" not in r for r in results))
    verdicts = {v.id: v for v in answer.hypotheses}
    suffix = f" Not available: {'; '.join(missing)}" if missing else ""
    validated, dropped = [], []
    for h in hypotheses:
        verdict = verdicts.get(h["id"])
        if verdict:
            confidence = capped(verdict.verdict, verdict.confidence, any_evidence)
            entry = {
                **h,
                "confidence": confidence,
                "verdict": verdict.verdict,
                "validation": verdict.validation,
                "evidence": verdict.evidence,
                "proposed_evidence": h["evidence"],
            }
            if confidence < verdict.confidence:
                entry["capped_from"] = verdict.confidence
        else:
            entry = {**h, "verdict": "inconclusive", "validation": "Not assessed by the validation.",
                     "confidence": capped("inconclusive", h["confidence"], any_evidence)}  # fmt: skip
        entry["validation"] += suffix
        (dropped if entry["confidence"] < DROP_BELOW else validated).append(entry)
    validated.sort(key=lambda h: h["confidence"], reverse=True)

    step_input = {
        "hypotheses": [h["id"] for h in hypotheses],
        "baseline": len(baseline),
        "limits": len(limits),
        "checks": checks,
    }
    output: dict[str, Any] = {"hypotheses": validated}
    if dropped:
        output["dropped"] = [
            {"id": d["id"], "title": d["title"], "confidence": d["confidence"], "verdict": d["verdict"]}
            for d in dropped
        ]
    return {"validated": validated, "step": step("validate", step_input, output)}
