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
"""OBSERVE: the machine, its related entities and their recent history. No model call."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from xana_agent.sources.base import ChangeHistorySource, SignalHistory
from xana_agent.sources.timescale import short_name
from xana_agent.state import AgentState
from xana_agent.steps import Deps, entity_name, facts, numeric_attributes, source_error, step

# Up to 12 entities (machine and related), signals whose value changed in the window
# (if none changed, the current value of each, so the model still sees the state), alerts of the first five.
MAX_ENTITIES = 12
MAX_SIGNALS = 30
BROKER = "Context broker"
TIMESERIES = "Time-series database"
CHANGES = "Change history"
ALERTS = "Alerta"
MAX_RELATED_FOR_ALERTS = 4
MAX_ALERTS = 20
ALERT_TIMEOUT_S = 5
# The weight of an alert by its age: how likely it relates to the issue (< 1 h, < 1 day, < 1 week, older).
AGE_WEIGHTS = ((1, 1.0), (24, 0.7), (24 * 7, 0.3))
OLDER_WEIGHT = 0.1


async def observe(state: AgentState, deps: Deps) -> dict[str, Any]:
    run = state["input"]
    sources: list[dict[str, Any]] = []
    partial = False
    machine: dict[str, Any] | None = None
    related: list[dict[str, Any]] = []

    try:
        machine = await deps.context.get(run.machine_id)
    except Exception as exc:
        sources.append({"source": BROKER, "status": "unavailable", "detail": source_error(exc, BROKER)})
        partial = True
    else:
        if machine is None:
            sources.append({"source": BROKER, "status": "ok", "detail": f"Machine {run.machine_id} not found."})
            partial = True
        else:
            try:
                related = await deps.context.related(machine, MAX_ENTITIES - 1)
                detail = f"Machine and {_count(len(related), 'related entity', 'related entities')} read."
                sources.append({"source": BROKER, "status": "ok", "detail": detail})
            except Exception as exc:
                detail = f"Machine read; related entities could not be read: {source_error(exc, BROKER)}"
                sources.append({"source": BROKER, "status": "unavailable", "detail": detail})
                partial = True

    entities = [machine, *related][:MAX_ENTITIES] if machine else []
    entity_ids = [e["id"] for e in entities] or [run.machine_id]

    window_h = deps.history_window.total_seconds() / 3600
    history: list[SignalHistory] = []
    history_missing = None
    try:
        history = await deps.history.recent(entity_ids, deps.history_window)
        detail = (
            f"{window_h:g} h of history read for {_count(len(history), 'signal', 'signals')}."
            if history
            else f"No history in the last {window_h:g} h."
        )
        sources.append({"source": TIMESERIES, "status": "ok", "detail": detail})
    except Exception as exc:
        history_missing = source_error(exc, TIMESERIES)
        sources.append({"source": TIMESERIES, "status": "unavailable", "detail": history_missing})
        partial = True

    changes, lifecycle = await _changes(deps, entity_ids, sources)
    alerts, alerts_failed = await _alerts(deps, run.machine_id, entities, sources)
    partial = partial or alerts_failed
    signals = _signals(entities, history)
    machine_type = _machine_type(machine)
    output = {
        "summary": _summary(run.machine_id, machine, related, signals, history, history_missing, sources, window_h)
        + _alert_summary(alerts),
        "signals": signals,
        "alerts": alerts,
        "changes": changes,
        "lifecycle": lifecycle,
        "sources": sources,
        "partial_data": partial,
        "entities": [e["id"] for e in entities],
        "machine_found": machine is not None,
        "machine_type": machine_type,
    }
    return {
        "machine": facts(machine) if machine else {"id": run.machine_id, "found": False},
        "machine_type": machine_type,
        "entities": {e["id"]: facts(e) for e in entities},
        "signals": signals,
        "alerts": alerts,
        "observation": output,
        "history_missing": history_missing,
        "step": step("observe", {"machine_id": run.machine_id, "issue": run.issue}, output),
    }


async def _alerts(
    deps: Deps, machine_id: str, entities: list[dict[str, Any]], sources: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], bool]:
    """Active alerts of the machine and up to 4 related entities, and whether all of the reads failed."""
    if deps.alerts is None:
        return [], False
    related = [e["id"] for e in entities if e["id"] != machine_id][:MAX_RELATED_FOR_ALERTS]
    asked = [machine_id, *related]

    async def read(entity_id: str) -> list[dict[str, Any]]:
        return await asyncio.wait_for(deps.alerts.active(entity_id), ALERT_TIMEOUT_S)

    answers = await asyncio.gather(*(read(entity_id) for entity_id in asked), return_exceptions=True)
    failures = [answer for answer in answers if isinstance(answer, BaseException)]
    now = datetime.now(UTC)
    unique: dict[str, dict[str, Any]] = {}
    for answer in answers:
        for alert in [] if isinstance(answer, BaseException) else answer:
            key = str(alert.get("id") or (alert.get("resource"), alert.get("event")))
            unique.setdefault(key, _weighed(alert, now))
    alerts = sorted(unique.values(), key=lambda a: a["weight"], reverse=True)[:MAX_ALERTS]
    if failures:
        first = failures[0]
        reason = source_error(first, ALERTS) if isinstance(first, Exception) else f"{ALERTS} failed."
        detail = (
            f"{len(failures)} of {len(asked)} reads failed: {reason} {_count(len(alerts), 'alert', 'alerts')} found."
        )
        sources.append({"source": ALERTS, "status": "unavailable", "detail": detail})
    else:
        detail = (
            f"{_count(len(alerts), 'active alert', 'active alerts')} on {_count(len(asked), 'entity', 'entities')}."
        )
        sources.append({"source": ALERTS, "status": "ok", "detail": detail})
    return alerts, len(failures) == len(asked)


def _weighed(alert: dict[str, Any], now: datetime) -> dict[str, Any]:
    severity = str(alert.get("severity") or "")
    received = alert.get("lastReceiveTime") or alert.get("createTime")
    age_h = _age_hours(received, now)
    weight = next((w for hours, w in AGE_WEIGHTS if age_h < hours), OLDER_WEIGHT)
    return {
        "id": alert.get("id"),
        "resource": alert.get("resource"),
        "event": alert.get("event"),
        "severity": severity,
        "status": alert.get("status"),
        "text": alert.get("text"),
        "value": alert.get("value"),
        "service": alert.get("service"),
        "environment": alert.get("environment"),
        "last_received": received,
        "age_hours": round(age_h, 2),
        "weight": round(weight, 4),
    }


def _age_hours(when: Any, now: datetime) -> float:
    try:
        at = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        return 24 * 7.0  # unknown age counts as old
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return max(0.0, (now - at).total_seconds() / 3600)


def _alert_summary(alerts: list[dict[str, Any]]) -> str:
    return f" {_count(len(alerts), 'active alert', 'active alerts')}." if alerts else ""


async def _changes(
    deps: Deps, entity_ids: list[str], sources: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Relationship and text changes, and entity lifecycle. Neither is needed to go on."""
    if not isinstance(deps.history, ChangeHistorySource):
        return [], []
    found: dict[str, list[dict[str, Any]]] = {"changes": [], "lifecycle": []}
    problems = []
    for name, read in (("changes", deps.history.changes), ("lifecycle", deps.history.lifecycle)):
        try:
            found[name] = [item.model_dump(mode="json") for item in await read(entity_ids, deps.history_window)]
        except Exception as exc:
            problems.append(source_error(exc, CHANGES))
    if problems:
        sources.append({"source": CHANGES, "status": "unavailable", "detail": " ".join(dict.fromkeys(problems))})
    return found["changes"], found["lifecycle"]


def _signals(entities: list[dict[str, Any]], history: list[SignalHistory]) -> list[dict[str, Any]]:
    by_key = {(h.entity_id, h.attribute): h for h in history}
    names = {e["id"]: entity_name(e) for e in entities}
    signals: list[dict[str, Any]] = []

    def add(entity_id: str, attribute: str, value: float, unit: str | None) -> None:
        # History holds short names; on platform data, the entity's attributes are full IRIs.
        attribute = short_name(attribute)
        past = by_key.pop((entity_id, attribute), None)
        name = names.get(entity_id, entity_id)
        signals.append(
            {
                "name": name if attribute == "value" else f"{name} {attribute}",
                "value": value,
                "unit": unit,
                "assessment": past.trend if past else "no history",
                "changed": bool(past and past.maximum != past.minimum),
                "entity_id": entity_id,
                "attribute": attribute,
            }
        )

    for entity in entities:
        for attribute, value, unit in numeric_attributes(entity):
            add(entity["id"], attribute, value, unit)
    for (entity_id, attribute), past in list(by_key.items()):
        add(entity_id, attribute, past.last, None)
    changed = [s for s in signals if s["changed"]]
    return (changed or signals)[:MAX_SIGNALS]


def _machine_type(machine: dict[str, Any] | None) -> str | None:
    if not machine:
        return None
    declared = machine.get("machineType")
    value = declared.get("value") if isinstance(declared, dict) else declared
    return value if isinstance(value, str) and value else machine.get("type")


def _summary(
    machine_id: str,
    machine: dict[str, Any] | None,
    related: list[dict[str, Any]],
    signals: list[dict[str, Any]],
    history: list[SignalHistory],
    history_missing: str | None,
    sources: list[dict[str, Any]],
    window_h: float,
) -> str:
    if machine:
        parts = [f"Read {entity_name(machine)} and {_count(len(related), 'related entity', 'related entities')}"]
    elif sources[0]["status"] == "ok":
        parts = [f"Machine {machine_id} not found in the context broker; continuing with the issue text"]
    else:
        parts = ["Context broker unavailable; continuing with the issue text"]
    if history_missing:
        parts.append("history unavailable, continuing with partial data")
    elif history:
        parts.append(f"{_count(len(signals), 'signal', 'signals')} with up to {window_h:g} h of history")
    else:
        parts.append(f"no history in the last {window_h:g} h")
    return "; ".join(parts) + "."


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"
