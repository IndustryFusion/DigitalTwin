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
"""RETRIEVE: passages of the machine's manuals, before and after the hypotheses.

    retrieve_manuals   broad queries from the issue; the passages ground the hypotheses
    retrieve_evidence  one query per aspect of the hypotheses; the passages go to validate and decide

Both steps only add context. When the manuals cannot be read the round goes
on without them, and the step says why. The documents to search are chosen
once per round, by the model when there are several.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from xana_agent.schemas import DocumentSelection, ManualQueries
from xana_agent.sources.base import ManualPassage
from xana_agent.state import AgentState
from xana_agent.steps import Deps, StepFailed, ask, source_error, step

MANUALS = "Documents (RAG)"
SEARCH_TIMEOUT_S = 30
MAX_CONTEXT_QUERIES = 3
MAX_EVIDENCE_QUERIES = 4
CONTEXT_HITS = 4  # per query
EVIDENCE_HITS = 5  # per query
MAX_TEXT = 1200  # characters of a passage in a prompt
SHOWN_TEXT = 300  # characters of a passage in the step
_TAG = re.compile(r"</?[A-Za-z_]+>")


def plain(query: str) -> str:
    """A query without the section tags a model may copy from its prompt, and without extra spaces."""
    return " ".join(_TAG.sub(" ", query).split())


def _source(status: str, detail: str) -> dict[str, str]:
    return {"source": MANUALS, "status": status, "detail": detail}


async def _queries(deps: Deps, node: str, prompt: str, limit: int, fallback: list[str], **sections: Any) -> list[str]:
    """Search queries from the model; the fallback when it gives none it can use, so retrieval never fails a round."""
    try:
        answer = await ask(deps, node, ManualQueries, prompt, **sections)
        queries = list(dict.fromkeys(q for q in (plain(q) for q in answer.queries) if q))
    except StepFailed:
        queries = []
    return (queries or [q for q in fallback if q])[:limit]


ONLY_ONE = "The only document of the realm."
NONE_CHOSEN = "No document was chosen by its name or description, so all are searched."


async def _select(
    deps: Deps, state: AgentState, names: list[str], descriptions: dict[str, str]
) -> tuple[list[str] | None, list[dict[str, str]]]:
    """The documents to search (None: all of them), and for each why: the criterion it meets (machine or issue)
    and the words of its name or description that match."""
    if len(names) <= 1:
        return None, [{"name": n, "criterion": "only", "reason": ONLY_ONE} for n in names]
    try:
        answer = await ask(
            deps,
            "retrieve_manuals",
            DocumentSelection,
            "select_documents",
            machine=state["machine"],
            issue=state["input"].issue,
            documents=[{"name": n, "description": descriptions[n]} for n in names],
        )
    except StepFailed:
        return None, [
            {"name": n, "criterion": "all", "reason": "The model's choice failed, so all are searched."} for n in names
        ]
    why = {
        d.name: {"name": d.name, "criterion": d.criterion, "reason": d.reason.strip()}
        for d in answer.documents
        if d.name in names
    }
    chosen = [n for n in names if n in why]
    if not chosen:
        return None, [{"name": n, "criterion": "all", "reason": NONE_CHOSEN} for n in names]
    return chosen, [why[n] for n in chosen]


async def _search(
    deps: Deps, queries: list[str], limit: int, documents: list[str] | None, prefix: str
) -> tuple[list[dict[str, Any]], str | None]:
    """Unique passages of all queries, best first, with IDs; and why searching failed, if every query failed."""

    async def one(query: str) -> list[ManualPassage]:
        return await asyncio.wait_for(deps.manuals.search(query, limit, documents), SEARCH_TIMEOUT_S)

    results = await asyncio.gather(*(one(q) for q in queries), return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    seen: set[tuple[str, str, str]] = set()
    passages: list[dict[str, Any]] = []
    for query, result in zip(queries, results, strict=True):
        if isinstance(result, BaseException):
            continue
        for p in result:
            key = (p.document, p.location, p.text[:80])
            if key in seen:
                continue
            seen.add(key)
            passages.append({**p.model_dump(), "query": query})
    passages.sort(key=lambda p: p["score"] if p["score"] is not None else 0.0, reverse=True)
    for n, p in enumerate(passages, start=1):
        p["id"] = f"{prefix}{n}"
    error = None
    if failures and len(failures) == len(results):
        first = failures[0]
        error = "Search timed out." if isinstance(first, TimeoutError) else source_error(first, MANUALS)
    return passages, error


def for_prompt(passages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """The best passages as the prompts get them."""
    return [
        {"id": p["id"], "document": p["document"], "location": p["location"], "text": p["text"][:MAX_TEXT]}
        for p in passages[:limit]
    ]


def _shown(passages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "document": p["document"],
            "location": p["location"],
            "score": p["score"],
            "text": p["text"][:SHOWN_TEXT] + ("…" if len(p["text"]) > SHOWN_TEXT else ""),
        }
        for p in passages
    ]


def _found(passages: list[dict[str, Any]], error: str | None, searched: int) -> dict[str, str]:
    if error:
        return _source("unavailable", f"{error} Went on without the documents.")
    n = len(passages)
    return _source("ok", f"{n} passage{'' if n == 1 else 's'} from {searched} quer{'y' if searched == 1 else 'ies'}.")


async def retrieve_manuals(state: AgentState, deps: Deps) -> dict[str, Any]:
    run = state["input"]
    try:
        documents = await asyncio.wait_for(deps.manuals.documents(), SEARCH_TIMEOUT_S)
    except Exception as exc:
        error = "Listing the documents timed out." if isinstance(exc, TimeoutError) else source_error(exc, MANUALS)
        source = _source("unavailable", f"{error} Went on without the documents.")
        output = {"queries": [], "documents": [], "passages": [], "sources": [source]}
        return {"manuals": [], "manuals_ready": False, "step": step("retrieve_manuals", {}, output)}
    if not documents:
        source = _source("ok", "No documents (RAG) are uploaded for this realm.")
        output = {"queries": [], "documents": [], "passages": [], "sources": [source]}
        return {"manuals": [], "manuals_ready": False, "step": step("retrieve_manuals", {}, output)}

    names = [d.name for d in documents]
    selected, selection = await _select(deps, state, names, {d.name: d.description for d in documents})
    queries = await _queries(
        deps,
        "retrieve_manuals",
        "manual_queries",
        MAX_CONTEXT_QUERIES,
        [run.issue],
        machine=state["machine"],
        issue=run.issue,
    )
    passages, error = await _search(deps, queries, CONTEXT_HITS, selected, "m")
    output = {
        "queries": queries,
        "documents": selected or names,
        "selection": selection,
        "passages": _shown(passages),
        "sources": [_found(passages, error, len(queries))],
    }
    step_input = {"documents": len(names)}
    return {
        "manuals": passages,
        "manuals_ready": True,
        "manual_filter": selected,
        "step": step("retrieve_manuals", step_input, output),
    }


async def retrieve_evidence(state: AgentState, deps: Deps) -> dict[str, Any]:
    run = state["input"]
    hypotheses = state["hypotheses"]
    if not state.get("manuals_ready"):
        # Nothing to search: no documents, or they could not be listed (retrieve_manuals said why).
        return {"evidence": []}
    queries = await _queries(
        deps,
        "retrieve_evidence",
        "evidence_queries",
        MAX_EVIDENCE_QUERIES,
        [h["title"] for h in hypotheses],
        machine=state["machine"],
        issue=run.issue,
        hypotheses=[{"id": h["id"], "title": h["title"], "evidence": h["evidence"]} for h in hypotheses],
    )
    passages, error = await _search(deps, queries, EVIDENCE_HITS, state.get("manual_filter"), "e")
    output = {
        "queries": queries,
        "passages": _shown(passages),
        "sources": [_found(passages, error, len(queries))],
    }
    step_input = {"hypotheses": [h["id"] for h in hypotheses]}
    return {"evidence": passages, "step": step("retrieve_evidence", step_input, output)}
