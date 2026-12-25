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
"""The incident agent's tools as the model sees them, and calling a model that has tool calls of its own."""

from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage

from xana_agent.steps import StepFailed

ENTITY = ("string", "ID of a machine or other entity; the incident's machine when left out")
TEXT = ("string", "The message to the machine builder, complete, in the operator's language, with the facts in it")
OUTCOMES = (
    "resolved (the issue is fixed), withdrawn (the operator gives up, no longer needs help, or it was a mistake or "
    "false alarm), rejected (the operator turns down a solution the machine builder proposed), failed (the machine "
    "builder says it can't fix or solve it), timed_out (the machine builder didn't answer in time), escalated (the "
    "case goes on elsewhere)"
)
ATTACH = (
    "array",
    "IDs of entities whose data (all values and active alerts) goes out with the message: the incident's machine and "
    "entities linked to it. An ID in the text sends no data",
)
PREPARES = "Prepares a message for the operator to review and send. "

# name: (description, {argument: (type, description)}, required arguments)
SPECS: dict[str, tuple[str, dict[str, tuple[str, str]], tuple[str, ...]]] = {
    "read_entity": ("The current values and links of a machine or other entity.", {"entity_id": ENTITY}, ()),
    "read_related": (
        "What is linked to a machine, in both directions, and how.",
        {"entity_id": ENTITY},
        (),
    ),
    "find_entities": (
        "Searches all entities of the factory. Not needed for an entity whose ID is known.",
        {
            "entity_type": ("string", "A type, such as laserCutter"),
            "text": ("string", "A text in the ID, the name or a value"),
        },
        (),
    ),
    "read_history": (
        "Values of the last 24 hours.",
        {"entity_id": ENTITY, "attribute": ("string", "One attribute; all numeric ones when left out")},
        (),
    ),
    "active_alerts": (
        "The active alerts of one machine, or of all.",
        {"entity_id": ENTITY, "all_machines": ("boolean", "true for the alerts of every machine")},
        (),
    ),
    "similar_incidents": ("Confirmed incidents like this one, with their root cause and solution.", {}, ()),
    "incident_history": (
        "The past incidents, newest first.",
        {"entity_id": ("string", "Only those of this machine; of all machines when left out")},
        (),
    ),
    "read_incident": (
        "One past incident with its decision, solution and messages.",
        {"number": ("string", "The number after #")},
        ("number",),
    ),
    "ontology_query": (
        "A read-only SPARQL query on the machine ontology, up to 4000 characters, without the word service.",
        {"sparql": ("string", "The query")},
        ("sparql",),
    ),
    "ontology_shapes": (
        "What the ontology allows for a type: its attributes, their values and limits.",
        {"entity_type": ("string", "The type")},
        ("entity_type",),
    ),
    "ontology_knowledge": (
        "What the ontology knows about a type: its classes and relations.",
        {"entity_type": ("string", "The type")},
        ("entity_type",),
    ),
    "read_inbox": ("What the machine builder sent in this conversation.", {}, ()),
    "read_outbox": (
        "What the operator sent in this conversation, with its delivery, and the data that went out (data_sent).",
        {},
        (),
    ),
    "send_inform": (
        PREPARES + "Tells the machine builder something. A question to it goes into a send_request.",
        {"text": TEXT, "attach_entities": ATTACH},
        ("text",),
    ),
    "send_request": (
        PREPARES + "Asks the machine builder a question, or to do or check something. Never for our own data.",
        {"text": TEXT, "attach_entities": ATTACH},
        ("text",),
    ),
    "send_escalate": (
        PREPARES + "Asks for direct contact: a call, a meeting or a visit. Only when the operator wants that.",
        {"text": TEXT},
        ("text",),
    ),
    "send_deescalate": (
        PREPARES + "Ends the operator's own escalation; the conversation goes on. Only when the operator wants that.",
        {"text": TEXT},
        (),
    ),
    "send_close": (
        PREPARES + "Closes the conversation or the case.",
        {"outcome": ("string", OUTCOMES), "text": TEXT},
        ("outcome",),
    ),
    "open_inbox": (
        "Shows the received messages on the operator's screen. Only when asked to show them.",
        {},
        (),
    ),
    "open_outbox": ("Shows the sent messages on the operator's screen. Only when asked to show them.", {}, ()),
    "set_response": ("Your answer to the operator. It ends your turn.", {"text": ("string", "The answer")}, ("text",)),
}


def listing() -> list[dict[str, Any]]:
    """The tools for a model without tool calls, which is told of them in the prompt."""
    return [
        {"tool": name, "does": does, "arguments": {key: text for key, (_, text) in arguments.items()}}
        for name, (does, arguments, _) in SPECS.items()
    ]


def functions(names: tuple[str, ...]) -> list[dict[str, Any]]:
    """The tools in the form chat models take them."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": SPECS[name][0],
                "parameters": {
                    "type": "object",
                    "properties": {
                        key: {"type": kind, "description": text}
                        | ({"items": {"type": "string"}} if kind == "array" else {})
                        for key, (kind, text) in SPECS[name][1].items()
                    },
                    "required": list(SPECS[name][2]),
                },
            },
        }
        for name in names
    ]


class NoToolCalls(Exception):
    """This model has no tool calls."""


def calls_tools(llm: BaseChatModel) -> bool:
    """Whether to use the model's own tool calls. An OpenAI-compatible server doesn't support them reliably."""
    kind = llm._llm_type
    if kind == "openai-chat":
        return not getattr(llm, "openai_api_base", None)
    return kind in ("chat-ollama", "anthropic-chat")


def steady(llm: BaseChatModel) -> BaseChatModel:
    """The model without chance in its answers, unless a temperature is set: choosing tools isn't creative work."""
    if llm._llm_type == "chat-ollama" and getattr(llm, "temperature", 0) is None:
        return llm.model_copy(update={"temperature": 0})
    return llm


async def call(llm: BaseChatModel, thread: list[BaseMessage], names: tuple[str, ...], timeout_s: float) -> AIMessage:
    """The model's next message: tool calls, or text."""
    try:
        return await asyncio.wait_for(llm.bind_tools(functions(names)).ainvoke(thread), timeout_s)
    except Exception as error:
        if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
            raise StepFailed("conversation", f"The language model did not answer within {timeout_s:g} s.") from None
        if "does not support tools" in str(error):
            raise NoToolCalls from None
        raise StepFailed("conversation", f"The language model call failed ({type(error).__name__}).") from None
