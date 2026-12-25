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
"""DECIDE: the confidence gate. Proposes a root cause, or asks the operator for what is missing."""

from __future__ import annotations

import re
from typing import Any

from xana_agent.schemas import Decision, Outcome
from xana_agent.state import AgentState
from xana_agent.steps import Deps, ask, normalised, source_error, step
from xana_agent.steps.retrieve import for_prompt

PAST_INCIDENTS = 3
MEMORY = "Incident memory"
MANUAL_PASSAGES = 5
# Without citations: a passage counts as a source when it shares this many words of five letters or more with the
# recommended action and the reasoning; the best two are named.
SHARED_WORDS = 3
MATCHED = 2


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-zäöüß]{5,}", text.casefold()))


def references(cited: list[str], passages: list[dict[str, Any]], answer: str = "") -> list[dict[str, str]]:
    """The documents and places of the passages a decision relied on, once each: those it cited, in citing order
    (unknown IDs are left out); if it cited none, those whose words its answer shares most."""
    by_id = {p["id"]: p for p in passages}
    chosen = [by_id[i.strip()] for i in cited if i.strip() in by_id]
    if not chosen and answer:
        words = _words(answer)
        shared = [(len(words & _words(p["text"])), n, p) for n, p in enumerate(passages)]
        chosen = [p for count, _, p in sorted(shared, key=lambda s: (-s[0], s[1])) if count >= SHARED_WORDS][:MATCHED]
    found: dict[tuple[str, str], dict[str, str]] = {}
    for p in chosen:
        found.setdefault((p["document"], p["location"]), {"document": p["document"], "location": p["location"]})
    return list(found.values())


def low_confidence_message(confidence: float) -> str:
    """What the run asks the operator when the diagnosis is not confident enough."""
    return (
        f"I cannot reach a confident conclusion (confidence: {confidence:.0%}). Please provide additional "
        "information (e.g. a picture, log file, or audio recording) or allow me to register a support request "
        "with the machine builder."
    )


def repeated_rejection(root_cause: str) -> str:
    """What the run asks when the diagnosis came back to a root cause the operator rejected."""
    return (
        f"My analysis came back to “{root_cause}”, which you rejected. Please provide additional information "
        "(e.g. a picture, log file, or audio recording) or allow me to register a support request with the "
        "machine builder."
    )


async def decide(state: AgentState, deps: Deps) -> dict[str, Any]:
    run = state["input"]
    threshold = state["threshold"]
    validated = state["validated"]

    try:
        past = await deps.memory.similar(run.machine_id, None, PAST_INCIDENTS)
        n = len(past)
        memory = {"source": MEMORY, "status": "ok", "detail": f"{n} past incident{'' if n == 1 else 's'} found."}
    except Exception as exc:
        past = []
        detail = f"{source_error(exc, MEMORY)} Decided without past incidents."
        memory = {"source": MEMORY, "status": "unavailable", "detail": detail}
    past_incidents = [
        {
            "incident_id": p.incident_id,
            "machine_id": p.machine_id,
            "issue": p.issue,
            "root_cause": p.root_cause,
            "resolution": p.resolution,
            "resolved_at": p.resolved_at.isoformat() if p.resolved_at else None,
        }
        for p in past[:PAST_INCIDENTS]
    ]

    # The top validated confidence is the run's confidence: shown in the hypotheses, and compared with the
    # threshold. The model picks root cause and action; it does not score again.
    confidence = max((h["confidence"] for h in validated), default=0.0)
    passages = for_prompt(state.get("evidence") or state.get("manuals") or [], MANUAL_PASSAGES)
    answer = await ask(
        deps,
        "decide",
        Decision,
        "decide",
        machine=state["machine"],
        issue=run.issue,
        hypotheses=validated,
        past_incidents=past_incidents,
        manuals=passages,
        rejected=[{"root_cause": r.root_cause, "reason": r.reason} for r in run.rejected],
    )
    chosen = next((h for h in validated if normalised(h["title"]) == normalised(answer.root_cause)), None)
    output: dict[str, Any] = {
        "root_cause": answer.root_cause,
        "recommended_action": answer.recommended_action,
        "reasoning": answer.reasoning,
        "confidence": confidence,
        "threshold": threshold,
        "question": None,
        "hypothesis_id": chosen["id"] if chosen else None,
        "machine_type": state.get("machine_type"),
        "past_incidents": past_incidents,
        "sources": [memory],
    }
    if deps.manuals is not None:
        output["references"] = references(answer.passages, passages, f"{answer.recommended_action} {answer.reasoning}")
    # The prompt tells the model not to repeat a rejected root cause; this makes sure: the operator was promised that
    # a root cause they rejected never becomes the decision. Matched as the operator saw it, whatever the case.
    repeated = next(
        (r.root_cause for r in run.rejected if normalised(r.root_cause) == normalised(answer.root_cause)), None
    )
    if repeated:
        output["rejected_again"] = repeated
        question = repeated_rejection(repeated)
        output["question"] = question
        outcome = Outcome("awaiting_input", confidence=confidence, threshold=threshold, question=question)
    elif confidence < threshold:
        question = low_confidence_message(confidence)
        output["question"] = question
        outcome = Outcome("awaiting_input", confidence=confidence, threshold=threshold, question=question)
    else:
        outcome = Outcome(
            "awaiting_confirmation",
            confidence=confidence,
            threshold=threshold,
            root_cause=answer.root_cause,
            recommended_action=answer.recommended_action,
            decision=output,
        )
    return {"decision": output, "outcome": outcome, "step": step("decide", {"threshold": threshold}, output)}
