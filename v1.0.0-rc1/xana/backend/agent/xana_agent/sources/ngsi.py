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
"""Context source over the NGSI-LD API of a context broker. Only GET requests are sent."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import quote

import httpx

from xana_agent.sources.base import SourceUnavailable

ENTITIES = "/ngsi-ld/v1/entities"
DEFAULT_INVERSE_RELATIONSHIPS = ("partOf", "measures")
MAX_SCANNED = 20_000
SCAN_PAGE = 1000
_KINDS = {
    "Property": ("value",),
    "Relationship": ("object",),
    "GeoProperty": ("value",),
    "JsonProperty": ("json", "value"),
    "ListProperty": ("valueList", "value"),
    "LanguageProperty": ("languageMap",),
    "VocabProperty": ("vocab",),
}


class NgsiContextSource:
    """Reads entities from an NGSI-LD context broker.

    `inverse_relationships` names the relationships asked for first, through which other entities
    usually point to a machine (for example a component's `partOf`). NGSI-LD has no query for "any
    relationship pointing here", so for the others the entities are read and searched, up to
    MAX_SCANNED of them. `token` gives the current bearer token, if any.
    `context_url` names a JSON-LD context for short names: on data whose attributes are full
    IRIs, a short name without one silently matches nothing.
    """

    def __init__(
        self,
        url: str,
        tenant: str | None = None,
        timeout_s: float = 10,
        inverse_relationships: tuple[str, ...] = DEFAULT_INVERSE_RELATIONSHIPS,
        transport: httpx.AsyncBaseTransport | None = None,
        token: Callable[[], str | None] | None = None,
        context_url: str | None = None,
    ) -> None:
        headers = {"Accept": "application/json"}
        if tenant:
            headers["NGSILD-Tenant"] = tenant
        if context_url:
            headers["Link"] = context_link(context_url)
        self._client_args: dict[str, Any] = {
            "base_url": url.rstrip("/"),
            "headers": headers,
            "timeout": timeout_s,
            "transport": transport,
        }
        self.inverse_relationships = inverse_relationships
        self._token = token

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response | None:
        try:
            async with httpx.AsyncClient(**self._client_args) as client:
                token = self._token() if self._token else None
                headers = {"Authorization": f"Bearer {token}"} if token else None
                response = await client.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"Context broker not reachable ({type(exc).__name__}).") from None
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise SourceUnavailable(f"Context broker answered HTTP {response.status_code}.")
        return response

    async def get(self, entity_id: str) -> dict[str, Any] | None:
        response = await self._get(f"{ENTITIES}/{quote(entity_id, safe=':')}")
        return _json(response) if response is not None else None

    async def query(self, q: str, limit: int) -> list[dict[str, Any]]:
        response = await self._get(ENTITIES, {"q": q, "limit": limit})
        result = _json(response) if response is not None else []
        return result if isinstance(result, list) else []

    async def related(self, entity: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        own_id = entity["id"]
        found: dict[str, dict[str, Any]] = {}
        for target in relationship_objects(entity):
            if len(found) >= limit:
                break
            if target != own_id and target not in found and (other := await self.get(target)) is not None:
                found[target] = other
        for name in self.inverse_relationships:
            if len(found) >= limit:
                break
            for other in await self.query(f"{name}=={json.dumps(own_id)}", limit):
                if other.get("id") not in (own_id, None):
                    found.setdefault(other["id"], other)
        if len(found) < limit:
            async for other in self._all():
                if other.get("id") not in (own_id, None) and own_id in relationship_objects(other):
                    found.setdefault(other["id"], other)
                    if len(found) >= limit:
                        break
        return list(found.values())[:limit]

    async def find(self, entity_type: str | None, text: str | None, limit: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        async for entity in self._all():
            types = entity.get("type")
            types = types if isinstance(types, list) else [types]
            if entity_type and not any(is_type(str(name), entity_type) for name in types):
                continue
            if text and not mentions(entity, text):
                continue
            found.append(entity)
            if len(found) >= limit:
                break
        return found

    async def _all(self) -> AsyncIterator[dict[str, Any]]:
        """Every entity, page by page, up to MAX_SCANNED."""
        for offset in range(0, MAX_SCANNED, SCAN_PAGE):
            response = await self._get(ENTITIES, {"type": "*", "limit": SCAN_PAGE, "offset": offset, "orderBy": "id"})
            page = _json(response) if response is not None else []
            if not isinstance(page, list):
                raise SourceUnavailable("Context broker sent an unexpected answer.")
            for entity in page:
                if isinstance(entity, dict):
                    yield entity
            if len(page) < SCAN_PAGE:
                return


def context_link(url: str) -> str:
    """The `Link` header value naming a JSON-LD context."""
    return f'<{url}>; rel="http://www.w3.org/ns/json-ld#context"; type="application/ld+json"'


def local_name(name: str) -> str:
    """The last part of an IRI or URN; a short name as it is."""
    return re.split(r"[/#]", name.rstrip("/#"))[-1]


def _plain(text: str) -> str:
    return re.sub(r"[\W_]", "", text).casefold()


def is_type(name: str, wanted: str) -> bool:
    """Whether a type is the one meant: by local name, in any case, also written as words or in the plural."""
    name = _plain(local_name(name))
    return _plain(local_name(wanted)) in (name, name + "s", name + "es")


def mentions(entity: dict[str, Any], text: str) -> bool:
    """Whether the ID, a type or a value holds `text`, whatever its case, spaces and punctuation; a plural also
    finds the singular."""
    types = entity.get("type")
    held = [str(entity.get("id")), *map(str, types if isinstance(types, list) else [types]), *_values(entity)]
    wanted = _plain(text)
    forms = {wanted, wanted.removesuffix("s")} - {""}
    return any(form in _plain(value) for form in forms for value in held)


def _values(entity: dict[str, Any]) -> list[str]:
    """The entity's Property values that are text or numbers."""
    return [
        str(attribute["value"])
        for value in entity.values()
        for attribute in (value if isinstance(value, list) else [value])
        if isinstance(attribute, dict) and isinstance(attribute.get("value"), str | int | float)
    ]


def compact(entity: dict[str, Any]) -> dict[str, Any]:
    """The entity for a language model: attributes by local name, each with its value, unit and time only.

    Two attributes with the same local name keep their full names, and an attribute with several instances is a list.
    """
    names = [local_name(name) for name in entity]

    def instance(attribute: Any) -> Any:
        if not isinstance(attribute, dict) or attribute.get("type") not in _KINDS:
            return attribute
        value = next((attribute[key] for key in _KINDS[attribute["type"]] if key in attribute), None)
        if attribute["type"] == "Relationship":
            return {"refers_to": value}
        extra = {
            short: attribute[key] for key, short in (("unitCode", "unit"), ("observedAt", "at")) if key in attribute
        }
        return {"value": value, **extra} if extra else value

    out: dict[str, Any] = {}
    for name, value in entity.items():
        if name == "@context":
            continue
        short = local_name(name)
        if name == "type":
            types = [local_name(str(item)) for item in (value if isinstance(value, list) else [value])]
            out["type"] = types[0] if len(types) == 1 else types
        else:
            out[name if names.count(short) > 1 else short] = (
                [instance(item) for item in value] if isinstance(value, list) else instance(value)
            )
    return out


def relationship_objects(entity: dict[str, Any]) -> list[str]:
    """IDs that the entity's top-level Relationship attributes point to."""
    targets: list[str] = []
    for value in entity.values():
        for attribute in value if isinstance(value, list) else [value]:
            if isinstance(attribute, dict) and attribute.get("type") == "Relationship":
                objects = attribute.get("object")
                for target in objects if isinstance(objects, list) else [objects]:
                    if isinstance(target, str) and target not in targets:
                        targets.append(target)
    return targets


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        raise SourceUnavailable("Context broker answered with invalid JSON.") from None
