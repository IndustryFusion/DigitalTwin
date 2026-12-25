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
"""The agent that helps an operator answer a machine builder.

Apart from the diagnostic workflow. It reads what the operator can read (the entities, their history, the alerts,
the ontology, the incident history and the messages of its conversation) and it answers. It holds no way of
reaching the dataspace, and its protocol tools only prepare a message for the operator, who sends it. It keeps
nothing between turns: each starts from what the caller stored, so a restart loses nothing.
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from difflib import SequenceMatcher
from functools import cache
from typing import Any, Literal, TypedDict, get_args

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from xana_agent import prompts
from xana_agent.conversation.tools import NoToolCalls, call, calls_tools, listing, steady
from xana_agent.sources.base import (
    AlertSource,
    AllAlertsSource,
    ContextSource,
    EntitySearch,
    HistorySource,
    IncidentHistorySource,
    IncidentMemory,
)
from xana_agent.sources.ngsi import compact, local_name, relationship_objects
from xana_agent.steps import Deps, StepFailed, ask, source_error
from xana_agent.structured import THINKING

log = logging.getLogger(__name__)

MAX_TOOL_CALLS = 8  # with a result of their own
MAX_STEPS = 14  # of the model, repeated calls and the answer included
MAX_RESULT = 6000
MAX_FOUND = 20
MIN_COMPARED = 40  # characters; shorter messages are alike by chance
MAX_REMINDERS = 2  # of a wanted message, before the answer goes without it
HISTORY_WINDOW = timedelta(hours=24)
BUCKET = timedelta(hours=1)

DATA_TOOLS = (
    "read_entity",
    "read_related",
    "find_entities",
    "read_history",
    "active_alerts",
    "similar_incidents",
    "incident_history",
    "read_incident",
)
MESSAGE_TOOLS = ("read_inbox", "read_outbox")
ONTOLOGY_TOOLS = ("ontology_query", "ontology_shapes", "ontology_knowledge")
PROTOCOL_TOOLS = {
    "send_inform": "inform",
    "send_request": "request",
    "send_escalate": "escalate",
    "send_deescalate": "deescalate",
    "send_close": "close",
}
# The dataspace protocol's state rules for the operator's acts (protocol.md "State rules"): an open conversation is
# the normal exchange; escalating it (direct contact) is an act of its own, after which only the side that escalated
# may de-escalate or close it.
ALLOWED_ACTS = {
    "open": {"inform", "request", "escalate", "close"},
    "direct_contact_operator": {"inform", "request", "deescalate", "close"},
    "direct_contact_machine_builder": {"inform", "request"},
    "closed": set(),
}
CLOSE_OUTCOMES = ("resolved", "withdrawn", "rejected", "failed", "timed_out", "escalated")
UI_TOOLS = ("open_inbox", "open_outbox", "set_response")
ToolName = Literal[
    "read_entity",
    "read_related",
    "find_entities",
    "read_history",
    "active_alerts",
    "similar_incidents",
    "incident_history",
    "read_incident",
    "ontology_query",
    "ontology_shapes",
    "ontology_knowledge",
    "read_inbox",
    "read_outbox",
    "send_inform",
    "send_request",
    "send_escalate",
    "send_deescalate",
    "send_close",
    "open_inbox",
    "open_outbox",
    "set_response",
]


TOOLS: tuple[str, ...] = get_args(ToolName)


class MessagePlan(BaseModel):
    """The messages to the machine builder the operator asks for with one question; none for most. One field per
    kind, since a small model decides better kind by kind than when it writes a list."""

    # All required: a field with a default may be left out, and would count as "no".
    asks: str = Field(description="What the operator asks for, in a few words, every part of it")
    inform: bool
    request: bool
    escalate: bool
    deescalate: bool
    close: Literal["no", "resolved", "withdrawn", "rejected", "failed", "timed_out", "escalated"]

    data: bool = Field(description="Whether the data itself of machines or entities shall go to the machine builder")
    show: Literal["nothing", "inbox", "outbox"]

    def wanted(self) -> dict[str, str | None]:
        acts = {act: None for act in ("inform", "request", "escalate", "deescalate") if getattr(self, act)}
        if self.data and not acts:
            acts = {"inform": None}  # data goes with a message
        return acts | ({} if self.close == "no" else {"close": self.close})


class AgentAction(BaseModel):
    """One action of a turn: a tool with its arguments, or `set_response` with the reply."""

    tool: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)


@cache
def offering(tools: tuple[str, ...]) -> type[AgentAction]:
    """`AgentAction` whose JSON schema offers only `tools`. A model held to its schema can't choose another one."""

    def narrow(schema: dict[str, Any]) -> None:
        schema["properties"]["tool"]["enum"] = list(tools)

    return type("AgentAction", (AgentAction,), {"model_config": {"json_schema_extra": narrow}, "__module__": __name__})


@dataclass(frozen=True)
class ConversationInput:
    machine_id: str
    issue: str
    question: str
    # In time order: messages of both sides, the operator's questions and the answers (`internal`), and what XANA
    # sent as files (`act` data_sent).
    messages: list[dict[str, Any]]
    tier: str | None = None
    builder: str | None = None
    machine_type: str | None = None
    # What XANA diagnosed in this run: root cause, confidence, top hypotheses, the machine's active alerts.
    diagnosis: dict[str, Any] | None = None
    # Whether an operator asks. They decide which messages are prepared; a review of what arrived may suggest any.
    asked: bool = True


@dataclass
class ConversationReply:
    reply: str
    suggestions: list[dict[str, Any]] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)


class _State(TypedDict, total=False):
    actions: list[dict[str, Any]]
    queue: list[dict[str, Any]]  # the calls the model just made
    thread: list[BaseMessage]  # the dialogue with a model that has tool calls
    repeated: list[str]  # the tools the last step called again with the same arguments
    steps: int
    wanted: dict[str, str | None] | None  # the acts to prepare, with a close's outcome; None: the model decides
    with_data: bool  # the operator wants the entities' data sent, not only a text about them
    refused_acts: list[str]  # wanted, but not possible in the conversation's state
    reply: str
    suggestions: list[dict[str, Any]]
    tools: list[str]


OntologyCall = Callable[[str], Awaitable[dict[str, Any]]]


def _bounded(value: Any) -> Any:
    """The result as it fits into the prompt: a list keeps its first items, and says how many are left out."""
    if len(str(value)) <= MAX_RESULT:
        return value
    if isinstance(value, list):
        kept, size = [], 0
        for item in value:
            size += len(str(item))
            if size > MAX_RESULT:
                break
            kept.append(item)
        if kept:
            return {"items": kept, "left_out": len(value) - len(kept)}
    if isinstance(value, dict) and isinstance(value.get("linked"), list):
        return {**value, "linked": _bounded(value["linked"])}
    return {"truncated": str(value)[:MAX_RESULT]}


def _links(one: dict[str, Any], other: dict[str, Any]) -> list[str]:
    """How two entities are linked, in words: `<id> hasFilter <id>`."""
    return [
        f"{source['id']} {local_name(name)} {target['id']}"
        for source, target in ((one, other), (other, one))
        for name, value in source.items()
        if target["id"] in relationship_objects({name: value})
    ]


def _linked(entity: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    short = compact(other)
    return {**{key: short[key] for key in ("id", "type", "name") if key in short}, "link": _links(entity, other)}


def inbox(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in messages if m.get("sender") == "machine_builder"]


def outbox(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in messages if m.get("sender") == "operator" and not m.get("internal")]


# A reply that says a message is ready or on its way. Only taken as a claim when none was prepared.
CLAIMS_PREPARED = re.compile(
    r"\b(i|we)( have| will|'ve|'ll| am|'m)?( now| already| going to)? (prepar\w*|draft\w*|clos\w*)\b"
    r"|\b(closing|prepared) the\b|\bvorbereitet\b|\bbereite\b",
    re.IGNORECASE,
)


RAW_CALL = re.compile(r"<\||^\s*(call:)?(" + "|".join(TOOLS) + r")\s*[{(]")
NOT_PREPARED = (
    "Your answer speaks of a message, but none is prepared. Prepare it with its send_ tool, or answer without."
)
LAST_STEP = "This is your last step. Answer the operator now from what you have read, and say what is missing."


def same_message(text: str, suggestions: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The prepared message that says nearly the same. One that adds a question of its own is another message."""
    for other in suggestions:
        if other["act"] not in ("inform", "request"):
            continue
        blocks = SequenceMatcher(None, text, other["text"], autojunk=False).get_matching_blocks()
        longer = max(len(text), len(other["text"]))
        if longer >= MIN_COMPARED and sum(b.size for b in blocks if b.size > 3) >= 0.8 * longer:
            return other
    return None


def _missing(state: _State) -> list[str]:
    """The acts the operator wants that are neither prepared nor refused by the protocol."""
    done = {s["act"] for s in state["suggestions"]} | set(state["refused_acts"])
    return [act for act in state["wanted"] or {} if act not in done]


def _tool_of(act: str) -> str:
    return next(tool for tool, of in PROTOCOL_TOOLS.items() if of == act)


def reminder(question: str, suggestions: list[dict[str, Any]], missing: Sequence[str] = ()) -> str:
    """What goes with every result in the dialogue."""
    text = f"The operator's question: {prompts.data(question)}\n"
    done = ", ".join(s["act"] for s in suggestions)
    if missing:
        return text + (
            f"{f'Prepared so far: {done}. ' if done else ''}Still to prepare, once you have read what it needs: "
            f"{', '.join(_tool_of(act) for act in missing)}, with what you read in its text. Then answer the operator."
        )
    if done:
        return text + (
            f"Prepared: {done}; it waits for the operator's review. Now answer: say that it is ready, "
            "and give what the question asks to know (names, IDs, values) in the answer too, not only in the message."
        )
    return text + "No message is asked for. Read what is missing, or answer the operator."


def next_step(suggestions: list[dict[str, Any]], repeated: Sequence[str] = (), last: bool = False) -> str:
    """What the turn holds so far, last in the prompt: a small model otherwise repeats a call or claims a message."""
    acts = [s["act"] for s in suggestions]
    text = f"Messages prepared in this turn: {', '.join(acts) or 'none'}."
    if last:
        return (
            text + " This is your last step: answer with set_response from what you have read, and say what is missing."
        )
    if acts:
        done = ", ".join(tool for tool, act in PROTOCOL_TOOLS.items() if act in acts)
        text += (
            f" Never call {done} again. Read the question once more: if it also asks for another message (a "
            "question or task for the machine builder: send_request; ending or closing: send_close), call that tool "
            "now. If not, answer with set_response."
        )
    if repeated:
        text += (
            f" The result of {', '.join(repeated)} is in earlier_actions already. Go on from it: prepare the "
            "message if one was asked for, or answer with set_response."
        )
    return text


def conversation_state(messages: list[dict[str, Any]]) -> str:
    """The conversation's state after its last message that names one; open before any."""
    for message in reversed(messages):
        if message.get("conv_state"):
            return str(message["conv_state"])
    return "open"


def prepared_reply(suggestions: list[dict[str, Any]]) -> str:
    """The answer when the calls ran out: what was prepared, if anything."""
    if not suggestions:
        return "I could not finish that within the calls I have. Please ask a narrower question."
    kinds = ", ".join(s["act"] for s in suggestions)
    count = f"{len(suggestions)} message{'' if len(suggestions) == 1 else 's'}"
    return f"I prepared {count} ({kinds}) for you to review and send."


def refusal(act: str, state: str) -> str:
    if state == "direct_contact_machine_builder":
        return (
            "The machine builder has escalated this conversation (direct contact), so only it can de-escalate or "
            "close it. The operator can still inform or request."
        )
    if state == "closed":
        return "The conversation is closed. The operator can reopen the run first."
    if act == "deescalate":
        return "The conversation is not escalated, so there is nothing to de-escalate."
    return "The operator has escalated already; end the direct contact first."


class ConversationAgent:
    def __init__(
        self,
        llm: BaseChatModel,
        context: ContextSource,
        history: HistorySource,
        memory: IncidentMemory,
        alerts: AlertSource | None = None,
        ontology: Any = None,
        llm_timeout_s: float = 120,
        callbacks: Sequence[Any] = (),
    ) -> None:
        llm = steady(llm)
        self._deps = Deps(llm, context, history, memory, llm_timeout_s, HISTORY_WINDOW, alerts)
        self._ontology = ontology
        self._callbacks = list(callbacks)
        self._native = calls_tools(llm)

    async def answer(self, turn: ConversationInput) -> ConversationReply:
        """One turn. `StepFailed` if the model can't be used. Sends nothing, and can't."""
        graph = self._graph(turn)
        state = await graph.ainvoke(
            {"actions": [], "queue": [], "thread": [], "repeated": [], "suggestions": [], "tools": [], "steps": 0}
            | {"wanted": None, "refused_acts": [], "with_data": False},
            {"callbacks": self._callbacks, "recursion_limit": 2 * MAX_STEPS + 6},
        )
        reply = state.get("reply") or prepared_reply(state.get("suggestions", []))
        return ConversationReply(reply, state.get("suggestions", []), state.get("tools", []))

    def _graph(self, turn: ConversationInput):
        """think -> tool -> think … until an answer. The model's own tool calls are used where it has them: it then
        sees its calls and their results as a dialogue. Another model picks one action at a time from a form."""
        graph = StateGraph(_State)

        async def plan(state: _State) -> dict[str, Any]:
            """Which messages the operator wants, decided once: in the dialogue, a small model changes its mind."""
            if not self._native or not turn.asked:
                return {}
            found = await ask(self._deps, "conversation", MessagePlan, "conversation_plan", question=turn.question)
            shown = [] if found.show == "nothing" else [f"open_{found.show}"]
            return {"wanted": found.wanted(), "tools": shown, "with_data": found.data}

        async def think(state: _State) -> dict[str, Any]:
            step = state["steps"] + 1
            if step > MAX_STEPS:
                return {"queue": []}
            last = len(state["actions"]) >= MAX_TOOL_CALLS or step == MAX_STEPS
            tools = ("set_response",) if last else self._offered(turn, state)
            if self._native:
                try:
                    return {"steps": step, **await self._next_calls(turn, state, tools, last)}
                except NoToolCalls:
                    self._native = False
            action = await ask(
                self._deps,
                "conversation",
                offering(tools),
                ("conversation", "conversation_step"),
                **self._sections(turn),
                tools=[item for item in listing() if item["tool"] in tools],
                earlier_actions=state["actions"],
                next_step=next_step(state["suggestions"], state["repeated"], last),
            )
            return {"steps": step, "queue": [action.model_dump()]}

        async def tool(state: _State) -> dict[str, Any]:
            now: _State = {**state, "repeated": [], "suggestions": list(state["suggestions"])}
            for action in sorted(state["queue"], key=lambda item: item["tool"] == "set_response"):
                await self._act(turn, now, action)
            changed = ("actions", "thread", "repeated", "suggestions", "tools", "reply", "refused_acts")
            return {key: now[key] for key in changed if key in now}

        def after_think(state: _State) -> str:
            return "tool" if state.get("queue") else END

        def after_tool(state: _State) -> str:
            return END if state.get("reply") else "think"

        graph.add_node("plan", plan)
        graph.add_node("think", think)
        graph.add_node("tool", tool)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "think")
        graph.add_conditional_edges("think", after_think)
        graph.add_conditional_edges("tool", after_tool)
        return graph.compile()

    @staticmethod
    def _sections(turn: ConversationInput) -> dict[str, Any]:
        return {
            "machine": {"machine_id": turn.machine_id, "machine_type": turn.machine_type, "issue": turn.issue},
            "builder": {"name": turn.builder, "sharing_tier": turn.tier},
            "diagnosis": turn.diagnosis or {"none": "This run has no diagnosis yet."},
            "conversation": turn.messages,
            "question": turn.question,
        }

    @staticmethod
    def _offered(turn: ConversationInput, state: _State) -> tuple[str, ...]:
        """The tools that make sense now: no message the protocol refuses or that is prepared already, and nothing
        that was just repeated. A small model otherwise goes round in circles."""
        allowed = ALLOWED_ACTS.get(conversation_state(turn.messages), set())
        prepared = {s["act"] for s in state["suggestions"]}
        if state["wanted"] is not None:
            missing = _missing(state)
            return tuple(
                name
                for name in TOOLS
                if name not in state["repeated"] and (name not in PROTOCOL_TOOLS or PROTOCOL_TOOLS[name] in missing)
            )
        closed = {tool for tool, act in PROTOCOL_TOOLS.items() if act in prepared}
        if state["actions"]:  # at first all are offered, so that a refusal tells the model, and it the operator, why
            closed |= {tool for tool, act in PROTOCOL_TOOLS.items() if act not in allowed}
        return tuple(name for name in TOOLS if name not in closed and name not in state["repeated"])

    async def _next_calls(
        self, turn: ConversationInput, state: _State, tools: tuple[str, ...], last: bool
    ) -> dict[str, Any]:
        thread = state["thread"] or prompts.messages(
            "conversation", system="conversation_system", **self._sections(turn)
        )
        if last:
            thread = [*thread, HumanMessage(LAST_STEP)]
        message = await call(self._deps.llm, thread, tools, self._deps.llm_timeout_s)
        queue = [
            {"tool": item["name"], "arguments": item.get("args") or {}, "id": item.get("id")}
            for item in message.tool_calls
        ]
        text = THINKING.sub("", message.content if isinstance(message.content, str) else message.text).strip()
        if not queue:
            queue = [{"tool": "set_response", "arguments": {"text": text}, "id": None}]
        return {"queue": queue, "thread": [*thread, message]}

    async def _act(self, turn: ConversationInput, now: _State, action: dict[str, Any]) -> None:
        """Runs one action, and puts its result where the model sees it."""
        name, arguments = action["tool"], action.get("arguments") or {}
        now["tools"] = [*now["tools"], name]
        if name == "set_response":
            text = str(arguments.get("text") or "").strip()
            told = sum(done["tool"] == name for done in now["actions"])
            missing = _missing(now)
            if RAW_CALL.search(text):  # a tool call that the model server didn't recognise as one
                text = ""
            if text and not missing and (now["suggestions"] or told or not CLAIMS_PREPARED.search(text)):
                now["reply"] = text
                return
            if text and missing and told >= MAX_REMINDERS:
                now["reply"] = f"{text}\n\nI could not prepare the message ({', '.join(missing)})."
                return
            note = (
                f"Call {', '.join(_tool_of(act) for act in missing)} first, then answer." if missing else NOT_PREPARED
            )
            result: Any = {"accepted": False, "note": note if text or missing else "Answer in words."}
        elif any(done["tool"] == name and self._same(turn, done["arguments"], arguments) for done in now["actions"]):
            now["repeated"] = [*now["repeated"], name]
            self._tell(turn, now, action, {"note": "You have this result already, above. Go on from it."})
            return
        else:
            act = PROTOCOL_TOOLS.get(name)
            if act and now["wanted"] is not None:
                if act not in now["wanted"]:
                    self._tell(
                        turn, now, action, {"prepared": False, "note": "The operator didn't ask for this message."}
                    )
                    return
                text = str(arguments.get("text") or "")
                if act in ("inform", "request") and (same := same_message(text, now["suggestions"])):
                    if "?" in text:  # it asks something, so it goes as the one message that expects an answer
                        same.update(act="request", text=text)
                    now["refused_acts"] = [*now["refused_acts"], "inform", "request"]
                    note = "The prepared message says that already."
                    self._tell(turn, now, action, {"prepared": False, "note": note})
                    return
                if act == "close" and now["wanted"][act]:
                    arguments = {**arguments, "outcome": now["wanted"][act]}
            if act in ("inform", "request"):
                arguments = {**arguments, "attach_entities": await self._attached(turn, arguments, now["with_data"])}
            result = await self._run_tool(turn, name, arguments, now["suggestions"])
            if act and "refused" in result:
                now["refused_acts"] = [*now["refused_acts"], act]
        now["actions"] = [*now["actions"], {"tool": name, "arguments": arguments, "result": _bounded(result)}]
        self._tell(turn, now, action, now["actions"][-1]["result"])

    @staticmethod
    def _tell(turn: ConversationInput, now: _State, action: dict[str, Any], result: Any) -> None:
        """The result, and what the question still needs: a small model otherwise forgets its second half."""
        if not now["thread"]:
            return
        text = f"{prompts.data(result)}\n\n{reminder(turn.question, now['suggestions'], _missing(now))}"
        called = action.get("id")
        told = ToolMessage(text, tool_call_id=called, name=action["tool"]) if called else HumanMessage(text)
        now["thread"] = [*now["thread"], told]

    @staticmethod
    def _same(turn: ConversationInput, one: dict[str, Any], other: dict[str, Any]) -> bool:
        """The same call, also when one names this run's machine and the other leaves it out."""

        def plain(arguments: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in arguments.items() if v not in (None, "", False, []) and v != turn.machine_id}

        return plain(one) == plain(other)

    async def _attached(self, turn: ConversationInput, arguments: dict[str, Any], wanted: bool) -> list[str]:
        """The entities whose data goes with a message, only when the operator wants data sent: those the model names
        that may go, else those its text names, else all that are linked. The operator sees the list, and can change
        it, before anything is sent."""
        if not wanted:
            return []
        try:
            machine = await self._deps.context.get(turn.machine_id)
            related = await self._deps.context.related(machine, MAX_FOUND) if machine else []
        except Exception:  # noqa: BLE001 - the message is prepared without data, and says so
            return []
        linked = [item["id"] for item in related]
        possible = [turn.machine_id, *linked]
        named = arguments.get("attach_entities")
        chosen = [i for i in (named if isinstance(named, list) else [named]) if i in possible]
        text = str(arguments.get("text") or "")
        return chosen or [i for i in linked if i in text] or linked

    async def _run_tool(
        self, turn: ConversationInput, name: str, arguments: dict[str, Any], suggestions: list[dict[str, Any]]
    ) -> Any:
        if name in PROTOCOL_TOOLS:
            act, state = PROTOCOL_TOOLS[name], conversation_state(turn.messages)
            if act not in ALLOWED_ACTS.get(state, set()):
                return {"prepared": False, "refused": refusal(act, state)}
            if any(s["act"] == act for s in suggestions):
                # One message of a kind per turn: a small model otherwise rewords the same message until its calls end.
                note = f"A {act} is prepared already. Answer the operator."
                return {"prepared": False, "note": note}
            suggestion: dict[str, Any] = {"act": act, "text": str(arguments.get("text") or "")}
            attached = [str(i) for i in arguments.get("attach_entities") or []] if act in ("inform", "request") else []
            if attached:
                suggestion["entities"] = attached
            if name == "send_close":
                outcome = str(arguments.get("outcome") or "resolved")
                if outcome not in CLOSE_OUTCOMES:
                    return {"prepared": False, "refused": f"The outcome is one of: {', '.join(CLOSE_OUTCOMES)}."}
                suggestion["outcome"] = outcome
            suggestions.append(suggestion)
            return {
                "prepared": True,
                "entity_data_attached": attached or "none: this message sends its text only",
                "note": "Prepared for the operator, who decides. Nothing was sent.",
            }
        if name in ("open_inbox", "open_outbox"):
            return {"shown": True, "note": "The operator's screen shows it now."}
        if name in MESSAGE_TOOLS:
            found = inbox(turn.messages) if name == "read_inbox" else outbox(turn.messages)
            return found or {"empty": True}
        try:
            return await self._read(turn, name, arguments)
        except StepFailed:
            raise
        except Exception as error:  # noqa: BLE001 - a source failing is an answer the model can work with
            return {"ok": False, "error": source_error(error, name)}

    async def _read(self, turn: ConversationInput, name: str, arguments: dict[str, Any]) -> Any:
        deps = self._deps
        if name in ONTOLOGY_TOOLS:
            return await self._read_ontology(name, arguments)
        if name == "similar_incidents":
            found = await deps.memory.similar(turn.machine_id, turn.machine_type, 3)
            return [item.model_dump(mode="json") for item in found]
        if name in ("incident_history", "read_incident"):
            return await self._read_incidents(name, arguments)
        if name == "find_entities":
            return await self._find(arguments)
        if name == "active_alerts" and arguments.get("all_machines"):
            if not isinstance(deps.alerts, AllAlertsSource):
                return {"ok": False, "error": "The alerts of all machines can't be read. Name one with entity_id."}
            return await deps.alerts.all_active(MAX_FOUND)
        entity_id = str(arguments.get("entity_id") or turn.machine_id).strip()
        if name == "active_alerts":
            return await deps.alerts.active(entity_id) if deps.alerts else []
        if name in ("read_entity", "read_related"):
            entity = await deps.context.get(entity_id)
            if entity is None:
                return {"ok": False, "error": f"There is no entity {entity_id}. find_entities searches for one."}
            if name == "read_entity":
                return compact(entity)
            related = await deps.context.related(entity, MAX_FOUND)
            own = compact(entity)
            if entity_id != turn.machine_id:  # the operator names it to learn about it, and what is linked to it
                return {"entity": own, "linked": [_linked(entity, item) for item in related]}
            return {
                "entity": {key: own[key] for key in ("id", "type", "name") if key in own},
                "linked": [{**_linked(entity, item), "values": compact(item)} for item in related],
            }
        if name == "read_history":
            return await self._read_history(entity_id, arguments.get("attribute"))
        return {"ok": False, "error": f"There is no tool {name}."}

    async def _find(self, arguments: dict[str, Any]) -> Any:
        if not isinstance(self._deps.context, EntitySearch):
            return {"ok": False, "error": "The entities can't be searched. Read one with read_entity."}
        entity_type, text = (str(arguments.get(key) or "").strip() or None for key in ("entity_type", "text"))
        found = await self._deps.context.find(entity_type, text, MAX_FOUND)
        return [compact(entity) for entity in found]

    async def _read_incidents(self, name: str, arguments: dict[str, Any]) -> Any:
        memory = self._deps.memory
        if not isinstance(memory, IncidentHistorySource):
            return {"ok": False, "error": "The incident history can't be read."}
        if name == "read_incident":
            number = str(arguments.get("number") or "")
            return await memory.past_incident(number) or {"ok": False, "error": f"There is no past incident {number}."}
        return await memory.past_incidents(str(arguments.get("entity_id") or "").strip() or None, MAX_FOUND)

    async def _read_history(self, entity_id: str, attribute: Any) -> Any:
        history = self._deps.history
        if attribute:
            buckets = await history.metrics(entity_id, str(attribute), HISTORY_WINDOW, BUCKET)
            return [bucket.model_dump(mode="json") for bucket in buckets]
        return [signal.model_dump(mode="json") for signal in await history.recent([entity_id], HISTORY_WINDOW)]

    async def _read_ontology(self, name: str, arguments: dict[str, Any]) -> Any:
        if self._ontology is None:
            return {"ok": False, "error": "No ontology is available."}
        if name == "ontology_query":
            return await self._call(self._ontology.query, str(arguments.get("sparql") or ""))
        function = self._ontology.shapes if name == "ontology_shapes" else self._ontology.knowledge
        return await self._call(function, str(arguments.get("entity_type") or ""))

    @staticmethod
    async def _call(function: Callable[[str], Any], value: str) -> Any:
        answer = function(value)
        return await answer if inspect.isawaitable(answer) else answer
