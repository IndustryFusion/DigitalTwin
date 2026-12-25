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
"""The machine manuals, through the RAG tool's gateway.

The gateway speaks MCP over streamable HTTP and runs stateless, so one
JSON-RPC `tools/call` request per call is enough: no session, no SDK. Its
answer comes as JSON or as one server-sent event.

Every call names the realm. The caller fixes it when it builds the source,
from its own configuration; nothing a user sends reaches it.
"""

from __future__ import annotations

import itertools
import json
import re
from typing import Any

import httpx

from xana_agent.sources.base import ManualDocument, ManualPassage, SourceUnavailable

PROTOCOL_VERSION = "2025-06-18"
COMPLETED = "completed"
_STATUS = re.compile(r"returned (\d{3})")


class GatewayError(Exception):
    """The gateway ran the tool, and the tool failed. `status` is the service's HTTP status, if it named one."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        match = _STATUS.search(message)
        self.status = int(match.group(1)) if match else None


class McpGateway:
    """Calls the tools of an MCP gateway with a bearer key."""

    def __init__(
        self, url: str, api_key: str | None = None, http: httpx.AsyncClient | None = None, timeout_s: float = 30
    ) -> None:
        self.url = url
        self._api_key = api_key
        self._http = http or httpx.AsyncClient()
        self._timeout_s = timeout_s
        self._ids = itertools.count(1)

    async def call(self, tool: str, arguments: dict[str, Any], timeout_s: float | None = None) -> Any:
        """The tool's result. Arguments that are None are left out, so the tool's defaults apply."""
        body = {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": "tools/call",
            "params": {"name": tool, "arguments": {k: v for k, v in arguments.items() if v is not None}},
        }
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": PROTOCOL_VERSION}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = await self._http.post(self.url, json=body, headers=headers, timeout=timeout_s or self._timeout_s)
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"The document service (RAG) is not reachable ({type(exc).__name__}).") from None
        if response.status_code in (401, 403):
            raise SourceUnavailable("The document service (RAG) refused XANA's key.")
        if response.status_code == 413:
            # The request itself is too large: the caller's to say, as for a tool's own 413.
            raise GatewayError("The document service (RAG) returned 413: the request is too large.")
        if response.is_error:
            raise SourceUnavailable(f"The document service (RAG) answered with HTTP {response.status_code}.")
        message = _message(response)
        if "error" in message:
            raise GatewayError(str(message["error"].get("message") or "The document service (RAG) refused the call."))
        return _result(message.get("result") or {})


def _message(response: httpx.Response) -> dict[str, Any]:
    """The JSON-RPC message of a JSON answer or of the last data event of an event stream."""
    try:
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            events = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
            message = json.loads(events[-1])
        else:
            message = response.json()
    except (ValueError, IndexError):
        raise SourceUnavailable("The document service (RAG) sent an answer XANA cannot read.") from None
    if not isinstance(message, dict):
        raise SourceUnavailable("The document service (RAG) sent an answer XANA cannot read.")
    return message


def _result(result: dict[str, Any]) -> Any:
    texts = [c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text"]
    if result.get("isError"):
        raise GatewayError(" ".join(texts) or "The document service (RAG) failed.")
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        # A list or another non-object result comes wrapped as {"result": ...}.
        return structured["result"] if set(structured) == {"result"} else structured
    if not texts:
        return None
    try:
        return json.loads(texts[0])
    except ValueError:
        return texts[0]


def location(hit: dict[str, Any]) -> str:
    """Page and section of a search hit, as far as known."""
    parts = []
    if hit.get("page") is not None:
        parts.append(f"p. {hit['page']}")
    section = hit.get("breadcrumb") or hit.get("section")
    if section:
        parts.append(str(section))
    return ", ".join(parts)


class GatewayManualSource:
    """The manuals of one realm, read through the gateway (the structured pipeline)."""

    def __init__(self, gateway: McpGateway, realm: str) -> None:
        self._gateway = gateway
        self.realm = realm

    async def documents(self) -> list[ManualDocument]:
        listed = await self._gateway.call("list_docs_structured", {"realm": self.realm}) or []
        return [
            ManualDocument(name=d["filename"], description=d.get("description") or "")
            for d in listed
            if d.get("status") == COMPLETED and d.get("filename")
        ]

    async def search(self, query: str, limit: int, documents: list[str] | None = None) -> list[ManualPassage]:
        arguments = {"query": query, "top_k": limit, "top_n": limit, "filenames": documents, "realm": self.realm}
        hits = await self._gateway.call("search_doc_structured", arguments) or []
        passages = []
        for hit in hits:
            text = (hit.get("text") or hit.get("caption") or "").strip()
            if not text or not hit.get("filename"):
                continue
            score = hit.get("rerank_score", hit.get("vector_score"))
            passages.append(ManualPassage(document=hit["filename"], location=location(hit), text=text, score=score))
        return passages
