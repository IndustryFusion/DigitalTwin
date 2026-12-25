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
"""The explorer's calls to the context broker: `NGSI_URL`, with the requesting operator's token.

Every address comes from the configuration. Identifiers from a caller go into a path only
percent-encoded, and into a query only as parameters.

Several checks here make up for what the broker does not say. See `gh-22-data-explorer-backend`'s
design for what was measured: updating a missing attribute, and deleting one, answer 204, and
adding one that exists with `noOverwrite` answers 204 as well.
"""

from __future__ import annotations

import asyncio
import copy
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings
from app.errors import Refused, bad_gateway, conflict, invalid, not_found
from app.ngsi.bounded import gather_bounded
from app.ngsi.contexts import ContextAllowList, change_role, deployment_contexts, looks_external
from app.ngsi.failures import refusal, scrubbed, unreachable
from app.ngsi.query import broker_can_evaluate, compile_pattern, matches, parse
from app.ngsi.references import references
from xana_agent.literals import declared, is_value_object, literal
from xana_agent.sources.ngsi import context_link

SERVICE = "The context broker"
BASE = "/ngsi-ld/v1"
TIMEOUT_S = 15
MAX_LIMIT = 1000
# Single reads at once when a list is read one by one: few, as the broker serves everyone.
SINGLE_READS = 4
# IDs per id-list query: all of a page's IDs in one address can be too long for the broker (HTTP 414).
IDS_PER_QUERY = 100
BATCH = 100
MAX_SCANNED = 5000
# Looking for references reads every entity, one page at a time and keeping only what refers: further than a
# query, but not without end. Few such reads at once, as the broker serves everyone.
MAX_REFERENCE_SCAN = 20_000
MAX_REFERRERS = 1000
REFERENCE_SCANS = 2
# Without an order, the broker's pages can repeat some entities and leave out others (measured on
# Scorpio: 12 of 57 when paging by 7). It orders by ID when asked; a broker that doesn't know the
# parameter ignores it.
STABLE_ORDER = {"orderBy": "id"}
# How often an edit that writes an attribute back whole is planned again when the attribute changed between its
# read and its write, before it is refused (#103).
WRITE_BACK_ATTEMPTS = 3
CONCURRENT_COUNTS = 8
RESERVED = {"id", "type", "@context", "scope", "createdAt", "modifiedAt", "deletedAt"}
VALUE_MEMBERS = ("value", "object", "objectList", "json", "languageMap", "valueList", "vocab")
_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:\S+")
JSON_TYPE = "application/json"
LD_TYPE = "application/ld+json"


CONTEXT_INSIDE = (
    "This entity names a context inside an attribute, or a context that names another: the broker would "
    "fetch it from inside the platform, and such a context can't be allowed. Name the context at the "
    "entity's top level instead."
)


def context_not_allowed(role: str) -> str:
    """The reason for a context whose address looks internal, so it isn't repeated."""
    return (
        "This entity's @context names an address that isn't allowed here: the broker would fetch it from "
        f"inside the platform. Allowed contexts are listed in the System area, under Allowed contexts, where "
        f"an operator with {role} can allow one."
    )


def context_refused(url: str, role: str) -> str:
    return (
        f"This entity's @context names {url}, which isn't among the allowed contexts: the broker would fetch "
        f"it from inside the platform. An operator with {role} can allow it in the System area, under "
        "Allowed contexts."
    )


class Limited(list):
    """A list that stopped early. `limited` says how far it got, for the caller and the operator.

    `total` is the number of matches in all, when it is known.
    """

    limited: dict[str, int] | None = None
    total: int | None = None


def _checked_identifier(identifier: str) -> str:
    # Percent-encoding leaves dots alone, and `..` would address the path above.
    if identifier.strip() in ("", ".", ".."):
        raise invalid("That is not a valid identifier.")
    return identifier


def _refused_ids(refused: Refused) -> bool:
    """Whether the broker refused the IDs it was asked for, as invalid or as too long an address, rather
    than failing: reading them one by one then leaves out only those it refuses."""
    return refused.kind == "invalid" or getattr(refused, "upstream_status", None) == 414


def _segment(identifier: str) -> str:
    return quote(_checked_identifier(identifier), safe=":")


def _attribute_segment(name: str) -> str:
    return quote(_checked_identifier(name), safe="")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


MAX_DEPTH = 64


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _checked_limit(limit: int) -> int:
    if not 1 <= limit <= MAX_LIMIT:
        raise invalid(f"The limit must be a whole number from 1 to {MAX_LIMIT}.")
    return limit


def _checked_offset(offset: int) -> int:
    if offset < 0:
        raise invalid("The offset must be a whole number from 0.")
    return offset


def _names(text: str | None) -> list[str]:
    """Attribute names from a comma-separated list, each checked as an identifier."""
    names = [name.strip() for name in (text or "").split(",") if name.strip()]
    for name in names:
        _checked_identifier(name)
    return list(dict.fromkeys(names))


def _projected(entity: dict[str, Any], names: list[str]) -> dict[str, Any] | None:
    """The entity with only the named attributes, as the broker's `attrs` gives it: None without any of them."""
    kept = {key: value for key, value in entity.items() if key in names}
    if not kept:
        return None
    return {key: value for key, value in entity.items() if key in ("id", "type", "@context")} | kept


def _problem(item: Any) -> str:
    error = item.get("error") if isinstance(item, dict) else None
    if isinstance(error, dict):
        return scrubbed(str(error.get("detail") or error.get("title") or "The broker rejected this entity."))
    return "The broker rejected this entity."


# How a request names an attribute's default instance, the one without a dataset (as NGSI-LD does).
DEFAULT_INSTANCE = "@none"


def check_document(document: Any) -> None:
    """Refuses a document too deeply nested to handle, or holding text JSON can't carry to the broker.

    Walks it without recursion, and needs no parser's limit to hold: what follows can recurse safely.
    """
    stack = [(document, 1)]
    while stack:
        value, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise invalid(f"The document is nested more than {MAX_DEPTH} levels deep.")
        if isinstance(value, dict):
            stack.extend((key, depth + 1) for key in value)
            stack.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            stack.extend((item, depth + 1) for item in value)
        elif isinstance(value, str) and not _encodable(value):
            raise invalid("The document holds text that isn't valid Unicode, such as a lone surrogate.")


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _inner_context(value: Any) -> bool:
    """Whether a value holds a context of its own anywhere, which the broker would act on."""
    if isinstance(value, dict):
        return any(key in ("@context", "@import") or _inner_context(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_inner_context(item) for item in value)
    return False


class ContextBroker:
    def __init__(
        self,
        settings: Settings,
        token: Callable[[], str | None],
        transport: httpx.AsyncBaseTransport | None = None,
        contexts: ContextAllowList | None = None,
    ) -> None:
        self._url = settings.ngsi_url.rstrip("/")
        self._tenant = settings.ngsi_tenant
        self._context = settings.ngsi_context_url
        self._client_id = settings.keycloak_client_id
        self.contexts = contexts or ContextAllowList(None, deployment_contexts(settings))
        self._token = token
        self._transport = transport
        self._entity_locks: dict[str, tuple[asyncio.Lock, int]] = {}
        self.on_write: Callable[[], None] | None = None

    @asynccontextmanager
    async def _editing(self, entity_id: str) -> AsyncIterator[None]:
        """One read-then-write at a time per entity, as the broker can't say that a write came too late.

        This covers this process, which is the only one in a deployment while sessions live in its memory.
        Another writer can still change an attribute between the read and the write.
        """
        lock, users = self._entity_locks.get(entity_id, (asyncio.Lock(), 0))
        self._entity_locks[entity_id] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            lock, users = self._entity_locks[entity_id]
            if users == 1:
                del self._entity_locks[entity_id]
            else:
                self._entity_locks[entity_id] = (lock, users - 1)

    def _refused_context(self, context: Any) -> str | None:
        """The first part of a context that isn't allowed: a URL, or `""` for an object that names one.
        The broker fetches a context from inside the platform, unchecked, so only allowed ones pass."""
        if isinstance(context, str):
            return None if self.contexts.allowed(context) else context
        if isinstance(context, list):
            return next((found for item in context if (found := self._refused_context(item)) is not None), None)
        return None if isinstance(context, dict) and not _inner_context(context) else ""

    def _context_problem(self, entity: dict[str, Any]) -> str | None:
        rest = {key: value for key, value in entity.items() if key != "@context"}
        if _inner_context(rest):
            return CONTEXT_INSIDE
        refused = self._refused_context(entity["@context"]) if "@context" in entity else None
        if refused is None:
            return None
        if not refused:
            return CONTEXT_INSIDE
        role = change_role(self._client_id)
        return context_refused(refused, role) if looks_external(refused) else context_not_allowed(role)

    def headers(self, content_type: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._tenant:
            headers["NGSILD-Tenant"] = self._tenant
        if token := self._token():
            headers["Authorization"] = f"Bearer {token}"
        # A body with its own context must not be sent with another one.
        if self._context and content_type != LD_TYPE:
            headers["Link"] = context_link(self._context)
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    async def send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        content_type: str = JSON_TYPE,
    ) -> httpx.Response:
        """One request. A failed answer raises the matching refusal."""
        headers = self.headers(content_type if body is not None else None)
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=self._transport) as client:
                response = await client.request(
                    method, f"{self._url}{BASE}{path}", params=params, json=body, headers=headers
                )
        except httpx.HTTPError as error:
            raise unreachable(SERVICE, error) from None
        if response.status_code >= 400:
            raise refusal(SERVICE, response)
        # The broker notifies changes, but not deletions.
        if self.on_write and method in ("PATCH", "POST") and _changes_entities(path) and _something_changed(response):
            self.on_write()
        return response

    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.send(method, path, **kwargs)
        try:
            return response.json()
        except ValueError:
            raise bad_gateway(f"{SERVICE} sent an answer that isn't JSON.") from None

    # Query and browse --------------------------------------------------------

    async def types(self) -> list[str]:
        answer = await self._json("GET", "/types")
        listed = answer.get("typeList") if isinstance(answer, dict) else None
        return sorted(_listed(listed))

    async def attributes(self) -> list[str]:
        answer = await self._json("GET", "/attributes")
        listed = answer.get("attributeList") if isinstance(answer, dict) else None
        return sorted(_listed(listed))

    async def _count(self, entity_type: str) -> int:
        # `limit=0` reports 0, whatever the count is.
        response = await self.send("GET", "/entities", params={"type": entity_type, "count": "true", "limit": 1})
        try:
            return int(response.headers.get("NGSILD-Results-Count", "0"))
        except ValueError:
            return 0

    async def stats(self) -> dict[str, Any]:
        names = await self.types()
        slots = asyncio.Semaphore(CONCURRENT_COUNTS)

        async def counted(name: str) -> dict[str, Any]:
            async with slots:
                return {"type": name, "count": await self._count(name)}

        by_type = await asyncio.gather(*(counted(name) for name in names))
        by_type = sorted(by_type, key=lambda item: (-item["count"], item["type"]))
        return {"entity_count": sum(item["count"] for item in by_type), "type_count": len(names), "by_type": by_type}

    async def query(
        self,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        id_pattern: str | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        attrs: str | None = None,
        has_attr: str | None = None,
    ) -> list[dict[str, Any]]:
        """Matching entities, from `offset` on. `attrs` keeps only those attributes, as the broker does;
        `has_attr` keeps entities that have that attribute, each whole unless `attrs` is given."""
        _checked_limit(limit)
        _checked_offset(offset)
        selected = _names(attrs)
        having = _names(has_attr)
        if len(having) > 1:
            raise invalid("Name one attribute for the has-attribute filter.")
        tree = parse(q)
        if id_pattern:
            compile_pattern(id_pattern, "The ID pattern")
        if not any((entity_type, entity_id, id_pattern, q and q.strip())):
            raise invalid("Name a type, an ID, an ID pattern or a query expression.")
        params: dict[str, Any] = {}
        if entity_type:
            params["type"] = entity_type
        if entity_id:
            params["id"] = entity_id
        if id_pattern:
            params["idPattern"] = id_pattern
        if not entity_type and not entity_id:
            params["type"] = "*"  # the broker refuses an ID pattern or expression alone
        page = _Page(limit, offset, selected, having[0] if having else None)
        if not broker_can_evaluate(tree):
            return await self._filtered(params, tree, page)
        if tree is not None:
            params["q"] = q
        try:
            return await self._paged(params, page)
        except Refused as refused:
            if tree is None or refused.kind not in ("invalid", "unavailable"):
                raise
            # The syntax was checked here, so this is the broker failing on it. If the broker is
            # really down, reading the entities fails too, and that failure is the answer.
            params.pop("q")
            return await self._filtered(params, tree, page)

    async def _paged(self, params: dict[str, Any], page: _Page) -> Limited:
        """The broker evaluates the query, pages it and counts it."""
        attrs = page.having or (",".join(page.selected) if page.selected else None)
        asked = {**params, "limit": page.limit, "offset": page.offset, "count": "true", **STABLE_ORDER}
        if attrs:
            asked["attrs"] = attrs
        response = await self.send("GET", "/entities", params=asked)
        try:
            found = response.json()
        except ValueError:
            raise bad_gateway(f"{SERVICE} sent an answer that isn't JSON.") from None
        found = [entity for entity in found if isinstance(entity, dict)] if isinstance(found, list) else []
        if page.having:
            found = await self._whole(found, page.selected)
        answer = Limited(found)
        total = _count_of(response)
        # Past the last match the broker counts 0, which isn't the total.
        answer.total = None if total == 0 and page.offset and not found else total
        return answer

    async def _whole(self, found: list[dict[str, Any]], selected: list[str]) -> list[dict[str, Any]]:
        """The entities found by their attribute, read again by ID: whole, or with the selected attributes."""
        ids = [entity["id"] for entity in found if isinstance(entity.get("id"), str)]
        if not ids:
            return []
        by_id = await self._by_ids(ids, {"type": "*", "attrs": ",".join(selected)} if selected else {"type": "*"})
        return [by_id[entity_id] for entity_id in ids if entity_id in by_id]

    async def _filtered(self, params: dict[str, Any], tree: Any, page: _Page) -> Limited:
        """Evaluates the expression here, over the first `MAX_SCANNED` entities, and says if there were more.

        Matching is on whole entities; the offset skips matches, and selected attributes are kept afterwards.
        The total is known when every entity was read.
        """
        wanted = page.offset + page.limit
        matched: list[dict[str, Any]] = []
        total = None
        complete = False
        for start in range(0, MAX_SCANNED, MAX_LIMIT):
            response = await self.send(
                "GET",
                "/entities",
                params={**params, "limit": MAX_LIMIT, "offset": start, "count": "true", **STABLE_ORDER},
            )
            try:
                read = response.json()
            except ValueError:
                raise bad_gateway(f"{SERVICE} sent an answer that isn't JSON.") from None
            read = read if isinstance(read, list) else []
            total = _count_of(response)
            for entity in read:
                if not isinstance(entity, dict) or not matches(entity, tree):
                    continue
                if page.having and page.having not in entity:
                    continue
                if page.selected and _projected(entity, page.selected) is None:
                    continue
                matched.append(entity)
            if len(read) < MAX_LIMIT:
                complete = True
                break
            if len(matched) > wanted:
                break
        answer = Limited(
            entity if not page.selected else _projected(entity, page.selected)
            for entity in matched[page.offset : wanted]
        )
        if complete:
            answer.total = len(matched)
        elif len(matched) <= wanted and (total is None or total > MAX_SCANNED):
            answer.limited = {"scanned": MAX_SCANNED, **({"total": total} if total is not None else {})}
        return answer

    def _reference_scans(self) -> asyncio.Semaphore:
        """The bound on searches for references, shared by all requests of the app."""
        if getattr(self, "_reference_scans_gate", None) is None:
            self._reference_scans_gate = asyncio.Semaphore(REFERENCE_SCANS)
        return self._reference_scans_gate

    async def referrers(self, entity_id: str) -> Limited:
        """The entities that refer to `entity_id`, by ID: each with its `id`, `type` and `name`, and the places it
        refers from. The referred-to entity need not exist.

        NGSI-LD has no reverse lookup, and a `q` over the attribute names can't stand in for one: the broker finds
        nothing for an IRI with a dot, and lists no sub-attributes. So the entities are read and searched here, the
        first MAX_REFERENCE_SCAN of them and up to MAX_REFERRERS matches, saying so if there were more.
        """
        _checked_identifier(entity_id)
        answer = Limited()
        scanned = 0
        async with self._reference_scans():
            while True:
                response = await self.send(
                    "GET",
                    "/entities",
                    params={"type": "*", "limit": MAX_LIMIT, "offset": scanned, "count": "true", **STABLE_ORDER},
                )
                try:
                    read = response.json()
                except ValueError:
                    raise bad_gateway(f"{SERVICE} sent an answer that isn't JSON.") from None
                if not isinstance(read, list):
                    raise bad_gateway(f"{SERVICE} sent an unexpected answer.")
                for entity in read:
                    if isinstance(entity, dict) and (places := references(entity, entity_id)):
                        kept = {key: entity[key] for key in ("id", "type", "name") if key in entity}
                        answer.append({**kept, "references": places})
                scanned += len(read)
                total = _count_of(response)
                if len(read) < MAX_LIMIT or scanned == total:
                    break
                if scanned >= MAX_REFERENCE_SCAN or len(answer) >= MAX_REFERRERS:
                    answer.limited = {"scanned": scanned, **({"total": total} if total is not None else {})}
                    break
        return answer

    async def entity(self, entity_id: str) -> dict[str, Any]:
        found = await self._json("GET", f"/entities/{_segment(entity_id)}")
        if not isinstance(found, dict):
            raise bad_gateway(f"{SERVICE} sent an unexpected answer.")
        return found

    def _single_reads(self) -> asyncio.Semaphore:
        """The bound on single reads of a refused list, shared by all requests of the app."""
        if getattr(self, "_single_reads_gate", None) is None:
            self._single_reads_gate = asyncio.Semaphore(SINGLE_READS)
        return self._single_reads_gate

    async def entities_by_id(self, entity_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The entities of `entity_ids` that exist, by ID, as `_by_ids` reads them."""
        return await self._by_ids(entity_ids)

    async def _by_ids(
        self, entity_ids: list[str], params: dict[str, Any] | None = None, *, leave_out_refused: bool = True
    ) -> dict[str, dict[str, Any]]:
        """The entities of `entity_ids` that exist, by ID, from id-list queries of IDS_PER_QUERY IDs each, with
        `params` (such as `type` and `attrs`) added. An ID with a comma, which the broker's `id` list can't hold,
        is read on its own, and so are the IDs of a list too long for the broker's address; at most SINGLE_READS
        of those reads run at once. A failing broker fails the read, and so does an answer that is no entity.

        Without `params`, the IDs of a list the broker refuses as invalid are read one by one as well, so that one
        such ID leaves the others' entities, and an ID the broker refuses on its own is left out, unless
        `leave_out_refused` is off: then only an ID the broker doesn't know is left out, as a caller that writes
        must not take a refused ID for an absent one. With `params` a refusal can't be told from one of the
        parameters, so it reaches the caller as it is. A single read with selected attributes that holds none of
        them is left out, as the list query leaves it out."""
        params = params or {}
        lenient = not params
        wanted = list(dict.fromkeys(i for i in entity_ids if isinstance(i, str) and i))
        listed = [i for i in wanted if "," not in i]
        singles = [i for i in wanted if "," in i]
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(listed), IDS_PER_QUERY):
            chunk = listed[start : start + IDS_PER_QUERY]
            try:
                read = await self._json(
                    "GET", "/entities", params={**params, "id": ",".join(chunk), "limit": len(chunk)}
                )
            except Refused as refused:
                too_long = getattr(refused, "upstream_status", None) == 414
                if not (too_long or (lenient and _refused_ids(refused))):
                    raise
                singles.extend(chunk)
                continue
            if not isinstance(read, list):
                raise bad_gateway(f"{SERVICE} sent an unexpected answer.")
            for entity in read:
                if isinstance(entity, dict) and entity.get("id") in chunk:
                    found[entity["id"]] = entity
        # A single read has no type to give; the attributes stay as asked.
        single_params = {key: value for key, value in params.items() if key != "type"}
        selected = [name for name in single_params.get("attrs", "").split(",") if name]

        async def one(single: str) -> None:
            try:
                entity = await self._json("GET", f"/entities/{_segment(single)}", params=single_params)
            except Refused as refused:
                if refused.kind == "not_found" or (lenient and leave_out_refused and _refused_ids(refused)):
                    return
                raise
            if not isinstance(entity, dict):
                raise bad_gateway(f"{SERVICE} sent an unexpected answer.")
            if selected and not any(name in entity for name in selected):
                return
            found[single] = entity

        await gather_bounded(self._single_reads(), singles, one)
        return found

    async def _existing(self, entity_id: str) -> dict[str, Any]:
        try:
            return await self.entity(entity_id)
        except Refused as refused:
            if refused.kind == "not_found":
                raise not_found(f"There is no entity {entity_id}.") from None
            raise

    # Editing -----------------------------------------------------------------

    async def _write_back(
        self,
        entity_id: str,
        plan: Callable[[dict[str, Any]], tuple[Callable[[], Awaitable[None]], set[str]]],
    ) -> None:
        """Writes what `plan` makes of the entity as read, unless an attribute it writes back whole changed in the
        meantime (#103). `plan` gets a copy of the entity and returns the write and the names of the attributes
        that write replaces whole. The broker can't write on a condition, so the attributes are read again just
        before the write: when one changed, a device update would be overwritten, and the edit is planned again on
        what was read the second time. After WRITE_BACK_ATTEMPTS the edit is refused, and nothing is written.
        `_editing` keeps this process's own edits apart; this keeps the others' updates."""
        current = await self._existing(entity_id)
        for _ in range(WRITE_BACK_ATTEMPTS):
            write, whole = plan(copy.deepcopy(current))
            if not whole:
                await write()
                return
            again = await self._existing(entity_id)
            if all(again.get(name) == current.get(name) for name in whole):
                await write()
                return
            current = again
        names = ", ".join(sorted(whole))
        raise conflict(
            f"{names} of {entity_id} changed while it was being edited, {WRITE_BACK_ATTEMPTS} times in a row, "
            "as a device sending values does. Nothing was written: reload it and edit it again."
        )

    async def update_attributes(
        self, entity_id: str, attributes: dict[str, Any], force: bool = False, exact: bool = False
    ) -> None:
        """`force` writes a value the checks would refuse, such as text for a number: for tests on purpose.
        `exact` writes each value in the form given, as the datatype the operator chose: a stored datatype
        is not kept, and the attribute is written whole, as the broker's merge would keep it."""
        self._refuse_contexts(attributes)
        async with self._editing(entity_id):
            await self._update_attributes(entity_id, attributes, force, exact)

    async def _update_attributes(
        self, entity_id: str, attributes: dict[str, Any], force: bool = False, exact: bool = False
    ) -> None:
        await self._write_back(
            entity_id, lambda current: self._update_plan(entity_id, current, attributes, force, exact)
        )

    def _update_plan(
        self, entity_id: str, current: dict[str, Any], attributes: dict[str, Any], force: bool, exact: bool
    ) -> tuple[Callable[[], Awaitable[None]], set[str]]:
        merge: dict[str, Any] = {}
        overwrite: dict[str, Any] = {}
        rewrite: dict[str, Any] = {}
        for name, fragment in attributes.items():
            if name in RESERVED or name not in current:
                raise not_found(f"{entity_id} has no attribute {name}.")
            if not isinstance(fragment, dict):
                raise invalid(f"Attribute {name} needs a value.")
            existing = current[name]
            if _has_datasets(existing) or fragment.get("datasetId") is not None:
                # An instance with a dataset: the broker's merge and its attribute-level update both
                # lose or mix up instances, so the attribute is written whole, every instance kept.
                overwrite[name] = _with_instance_merged(name, existing, fragment, force, exact)
            elif exact or _clears(fragment):
                # A cleared member can't be taken away by a merge: the attribute is written whole.
                _check_value(name, existing, fragment, force)
                kept = fragment if exact else _keep_datatype(existing, fragment)
                overwrite[name] = _cleared({**existing, **_stamped(existing, kept)})
            elif is_value_object(_keep_datatype(existing, fragment).get("value")):
                # The broker's merge fails on a value object (Scorpio: "cannot get array length of a
                # scalar", 22023), so a declared value is written as the whole attribute (gh-84, D3).
                _check_value(name, existing, fragment, force)
                overwrite[name] = {**existing, **_stamped(existing, _keep_datatype(existing, fragment))}
            elif isinstance(existing, dict) and _new_sub_attributes(name, existing, fragment):
                # Some brokers' merge stores its own result object as a new sub-attribute (#95), so
                # an attribute that gains one is written back whole, as an edit at a path is.
                _check_value(name, existing, fragment, force)
                rewrite[name] = {**existing, **_stamped(existing, _keep_datatype(existing, fragment))}
            else:
                merge[name] = _merge_fragment(name, existing, fragment, force)

        async def write() -> None:
            if merge:
                await self.send("PATCH", f"/entities/{_segment(entity_id)}", body=merge)
            if overwrite:
                await self.send("POST", f"/entities/{_segment(entity_id)}/attrs", body=overwrite)
            for name, instance in rewrite.items():
                await self._write_attribute(entity_id, name, instance)

        # A merge sends only the members given, so it keeps what a device changed meanwhile; an attribute
        # written whole would not.
        return write, set(overwrite) | set(rewrite)

    def _refuse_contexts(self, attributes: dict[str, Any]) -> None:
        if _inner_context(attributes):
            raise invalid(CONTEXT_INSIDE)

    async def append_attributes(self, entity_id: str, attributes: dict[str, Any]) -> None:
        self._refuse_contexts(attributes)
        async with self._editing(entity_id):
            await self._append_attributes(entity_id, attributes)

    async def _append_attributes(self, entity_id: str, attributes: dict[str, Any]) -> None:
        current = await self._existing(entity_id)
        for name, attribute in attributes.items():
            if name in current:
                raise conflict(f"{entity_id} already has an attribute {name}.")
            # An attribute is one instance, or several in a list, one per dataset.
            instances = attribute if isinstance(attribute, list) else [attribute]
            typed = all(isinstance(i, dict) and isinstance(i.get("type"), str) for i in instances)
            if name in RESERVED or not instances or not typed:
                raise invalid(f"Attribute {name} needs a type and a value.")
        await self.send(
            "POST", f"/entities/{_segment(entity_id)}/attrs", params={"options": "noOverwrite"}, body=attributes
        )

    async def delete_attribute(self, entity_id: str, name: str, sub_attribute: str | None = None) -> None:
        async with self._editing(entity_id):
            await self._delete_attribute(entity_id, name, sub_attribute)

    async def _delete_attribute(self, entity_id: str, name: str, sub_attribute: str | None) -> None:
        current = await self._existing(entity_id)
        if name in RESERVED or name not in current:
            raise not_found(f"{entity_id} has no attribute {name}.")
        path = f"/entities/{_segment(entity_id)}/attrs"
        if not sub_attribute:
            # Without `deleteAll`, the broker can't find an attribute with several datasets.
            await self.send("DELETE", f"{path}/{_attribute_segment(name)}", params={"deleteAll": "true"})
            return
        # The broker has no route for this, so the attribute is written again without it.
        existing = current[name]
        instances = existing if isinstance(existing, list) else [existing]
        holders = [item for item in instances if isinstance(item, dict) and sub_attribute in item]
        # A member of the attribute itself (its value, dataset, times, unit…) is never a sub-attribute.
        if not holders or not _sub_attribute_name(sub_attribute):
            raise not_found(f"{name} has no sub-attribute {sub_attribute}.")
        # Every instance is written, so those without the sub-attribute are kept.
        changed = [
            {k: v for k, v in item.items() if k != sub_attribute} if isinstance(item, dict) else item
            for item in instances
        ]
        await self.send("POST", path, body={name: changed[0] if len(changed) == 1 else changed})

    # Sub-attributes at a path ---------------------------------------------------

    async def update_at_path(
        self,
        entity_id: str,
        name: str,
        path: list[str],
        fragment: Any,
        dataset_id: str | None = None,
        force: bool = False,
        exact: bool = False,
    ) -> None:
        """Merges the fragment into the sub-attribute at the path below the attribute; `exact` as for
        `update_attributes`."""
        if not isinstance(fragment, dict) or not fragment:
            raise invalid(f"Attribute {_level_name(name, path)} needs a value.")
        self._refuse_contexts(fragment)

        def change(level: dict[str, Any]) -> None:
            _check_value(path[-1], level, fragment, force)
            # A declared value keeps its datatype here too (gh-84, D3); the whole instance is written.
            level.update(_stamped(level, fragment if exact else _keep_datatype(level, fragment)))
            for member in CLEARABLE:
                if level.get(member, "") is None:
                    del level[member]

        await self._edit_at_path(entity_id, name, path, dataset_id, change)

    async def append_at_path(
        self, entity_id: str, name: str, path: list[str], fragment: Any, dataset_id: str | None = None
    ) -> None:
        """Adds the fragment's sub-attributes to the sub-attribute at the path below the attribute."""
        if not isinstance(fragment, dict) or not fragment:
            raise invalid("Name at least one sub-attribute.")
        self._refuse_contexts(fragment)
        for sub, attribute in fragment.items():
            if not _sub_attribute_name(sub):
                raise invalid(f"{sub} is a member of the attribute itself, not a name for a sub-attribute.")
            if not isinstance(attribute, dict) or not isinstance(attribute.get("type"), str):
                raise invalid(f"Sub-attribute {sub} needs a type and a value.")

        def add(level: dict[str, Any]) -> None:
            for sub in fragment:
                if sub in level:
                    raise conflict(f"{_level_name(name, path)} already has a sub-attribute {sub}.")
            level.update(fragment)

        await self._edit_at_path(entity_id, name, path, dataset_id, add)

    async def delete_instance(self, entity_id: str, name: str, dataset_id: str) -> None:
        """Deletes one instance of the attribute, `@none` its default one. The others are written back
        as the whole attribute, as the broker's own ways lose or mix up instances; the last one goes
        with the attribute."""

        def plan(current: dict[str, Any]) -> tuple[Callable[[], Awaitable[None]], set[str]]:
            every = _instances_of(current, entity_id, name, None)
            gone = _of_dataset(every, dataset_id)
            rest = [i for i in every if all(i is not g for g in gone)]
            if not gone:
                raise not_found(f"{name} has no instance with that dataset.")
            path = f"/entities/{_segment(entity_id)}/attrs"

            async def write() -> None:
                if rest:
                    await self.send("POST", path, body={name: rest})
                else:
                    await self.send("DELETE", f"{path}/{_attribute_segment(name)}", params={"deleteAll": "true"})

            return write, {name}

        async with self._editing(entity_id):
            await self._write_back(entity_id, plan)

    async def delete_at_path(self, entity_id: str, name: str, path: list[str], dataset_id: str | None = None) -> None:
        """Removes the sub-attribute at the path from each dataset that has it, or from the one named,
        `@none` the default instance."""
        if len(path) == 1 and dataset_id is None:
            await self.delete_attribute(entity_id, name, path[0])
            return

        def plan(current: dict[str, Any]) -> tuple[Callable[[], Awaitable[None]], set[str]]:
            every = _instances_of(current, entity_id, name, None)
            instances = _of_dataset(every, dataset_id)
            if not instances:
                raise not_found(f"{name} has no instance with that dataset.")
            holders = []
            reached = 0
            for instance in instances:
                found, depth = _walk(instance, path[:-1])
                if found is not None and _sub_attribute_name(path[-1]) and isinstance(found.get(path[-1]), dict):
                    holders.append((instance, found))
                else:
                    reached = max(reached, depth if found is None else len(path) - 1)
            if not holders:
                raise not_found(f"{_level_name(name, path[:reached])} has no sub-attribute {path[reached]}.")
            # The holders are instances of `every`, changed in place; every instance is written, so
            # the others are kept.
            for _, level in holders:
                del level[path[-1]]

            async def write() -> None:
                if len(path) == 1:
                    # The broker's attribute-level PATCH can't take a top-level member away.
                    await self.send(
                        "POST",
                        f"/entities/{_segment(entity_id)}/attrs",
                        body={name: every[0] if len(every) == 1 else every},
                    )
                    return
                await self._write_attribute(entity_id, name, every)

            return write, {name}

        async with self._editing(entity_id):
            await self._write_back(entity_id, plan)

    async def _edit_at_path(
        self,
        entity_id: str,
        name: str,
        path: list[str],
        dataset_id: str | None,
        apply: Callable[[dict[str, Any]], None],
    ) -> None:
        def plan(current: dict[str, Any]) -> tuple[Callable[[], Awaitable[None]], set[str]]:
            every = _instances_of(current, entity_id, name, None)
            instances = _of_dataset(every, dataset_id)
            if dataset_id is not None and not instances:
                raise not_found(f"{name} has no instance with that dataset.")
            if dataset_id is None and len(instances) > 1:
                instances = [i for i in instances if i.get("datasetId") is None]
            if len(instances) != 1:
                raise not_found(f"{name} has no instance with that dataset.")
            instance = instances[0]
            level, depth = _walk(instance, path)
            if level is None:
                raise not_found(f"{_level_name(name, path[:depth])} has no sub-attribute {path[depth]}.")
            apply(level)

            # `instance` is one of `every`, changed in place, so `every` carries the change.
            async def write() -> None:
                await self._write_attribute(entity_id, name, every)

            return write, {name}

        async with self._editing(entity_id):
            await self._write_back(entity_id, plan)

    async def _instances(self, entity_id: str, name: str, dataset_id: str | None) -> list[dict[str, Any]]:
        """The attribute's instances, every dataset, or the one named."""
        return _instances_of(await self._existing(entity_id), entity_id, name, dataset_id)

    async def _write_attribute(
        self, entity_id: str, name: str, instances: dict[str, Any] | list[dict[str, Any]]
    ) -> None:
        """The attribute written back. A lone default instance goes with an attribute-level PATCH. With a
        dataset, every instance goes as the whole attribute: the broker's attribute-level PATCH skips an
        instance with a dataset, and mixes them up beside the default one."""
        every = instances if isinstance(instances, list) else [instances]
        if len(every) == 1 and every[0].get("datasetId") is None:
            path = f"/entities/{_segment(entity_id)}/attrs/{_attribute_segment(name)}"
            await self.send("PATCH", path, body=every[0])
            return
        await self.send("POST", f"/entities/{_segment(entity_id)}/attrs", body={name: every})

    async def delete_entity(self, entity_id: str) -> None:
        try:
            await self.send("DELETE", f"/entities/{_segment(entity_id)}")
        except Refused as refused:
            if refused.kind == "not_found":
                raise not_found(f"There is no entity {entity_id}.") from None
            raise

    # Import and bulk delete --------------------------------------------------

    async def _types_of(self, ids: list[str]) -> dict[str, Any]:
        """The types of those IDs that exist."""
        found = await self._by_ids(ids, leave_out_refused=False)
        return {entity_id: entity.get("type") for entity_id, entity in found.items()}

    async def import_entities(self, entities: list[Any]) -> list[dict[str, Any]]:
        """Creates or replaces entities. The result has one line per entry, in order."""
        results: list[dict[str, Any]] = [{"id": None, "result": "failed", "reason": None} for _ in entities]
        await self.contexts.refresh()
        ready: list[int] = []
        for index, entity in enumerate(entities):
            problem = _import_problem(index, entity) or self._context_problem(entity)
            if isinstance(entity, dict) and isinstance(entity.get("id"), str):
                results[index]["id"] = entity["id"]
            if problem:
                results[index]["reason"] = problem
            else:
                ready.append(index)
        if not ready:
            return results
        # The broker's 207 doesn't tell created from updated, so that is read first.
        known = await self._types_of(list(dict.fromkeys(entities[i]["id"] for i in ready)))
        sendable = []
        for index in ready:
            entity = entities[index]
            if entity["id"] in known and not _same_type(known[entity["id"]], entity["type"]):
                results[index]["reason"] = f"An entity with this ID exists with the type {known[entity['id']]}."
            else:
                sendable.append(index)
        # The content type has to fit all of a request: a context in the body, or none.
        for with_context in (False, True):
            group = [i for i in sendable if ("@context" in entities[i]) == with_context]
            for start in range(0, len(group), BATCH):
                await self._upsert(entities, group[start : start + BATCH], with_context, known, results)
        return results

    async def _upsert(
        self,
        entities: list[Any],
        indexes: list[int],
        with_context: bool,
        known: dict[str, Any],
        results: list[dict[str, Any]],
    ) -> None:
        content_type = LD_TYPE if with_context else JSON_TYPE
        rejected: dict[str, str] = {}
        try:
            response = await self.send(
                "POST",
                "/entityOperations/upsert",  # without options: an existing entity is replaced
                body=[entities[i] for i in indexes],
                content_type=content_type,
            )
        except Refused as refused:
            # A later batch failing must not hide what earlier batches did.
            for i in indexes:
                results[i]["reason"] = scrubbed(refused.message)
            return
        if response.status_code == 207:
            try:
                answer = response.json()
            except ValueError:
                answer = {}
            for item in answer.get("errors", []) if isinstance(answer, dict) else []:
                if isinstance(item, dict):
                    rejected[str(item.get("entityId"))] = _problem(item)
        for i in indexes:
            entity_id = entities[i]["id"]
            if entity_id in rejected:
                results[i]["reason"] = rejected[entity_id]
            else:
                results[i].update(result="updated" if entity_id in known else "created", reason=None)

    async def count_types(self, types: list[str]) -> dict[str, Any]:
        """How many entities each type has, and the total: what a deletion of these types would delete.
        As for the deletion, only a listed type is asked for; any other counts 0."""
        listed = set(await self.types())
        slots = asyncio.Semaphore(CONCURRENT_COUNTS)

        async def counted(name: str) -> dict[str, Any]:
            if name not in listed:
                return {"type": name, "count": 0}
            async with slots:
                return {"type": name, "count": await self._count(name)}

        by_type = list(await asyncio.gather(*(counted(name) for name in dict.fromkeys(types))))
        return {"types": by_type, "total": sum(item["count"] for item in by_type)}

    async def delete_by_types(self, types: list[str], done: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Deletes every entity of the types; `done` gets each type's count as it is finished, so that a
        caller still knows them when a later type fails."""
        # The broker reads `*`, `,`, `;` and `|` in a type as a query. Only a listed type may be
        # used, so that a request for "*" can't delete everything.
        listed = set(await self.types())
        counts: list[dict[str, Any]] = done if done is not None else []
        for name in dict.fromkeys(types):
            before = sum(c["count"] for c in counts)
            entry = {"type": name, "count": 0}
            counts.append(entry)  # counted page by page, so that a failure part way keeps what went
            if name in listed:
                await self._delete_type(name, before, entry)
        return counts

    async def _delete_type(self, name: str, before: int, entry: dict[str, Any]) -> int:
        deleted = 0
        while True:
            try:
                page = await self._json("GET", "/entities", params={"type": name, "limit": MAX_LIMIT})
                ids = [e["id"] for e in page if isinstance(e, dict) and _same_type(e.get("type"), name) and e.get("id")]
                if not ids:
                    return deleted
                gone = await self._delete_batch(ids)
            except Refused as refused:
                total = before + deleted
                raise Refused(
                    refused.kind,
                    f"{refused.message} {total} {'entity was' if total == 1 else 'entities were'} deleted before this.",
                    status=refused.http_status,
                ) from None
            deleted += gone
            entry["count"] = deleted
            if not gone:
                raise bad_gateway(f"{SERVICE} deleted none of the {len(ids)} entities of type {name}.")

    async def _delete_batch(self, ids: list[str]) -> int:
        response = await self.send("POST", "/entityOperations/delete", body=ids)
        if response.status_code != 207:
            return len(ids)
        try:
            return len(response.json().get("success", []))
        except (ValueError, AttributeError):
            return 0


def _something_changed(response: httpx.Response) -> bool:
    """A 207 can say that nothing changed: an upsert with every entity rejected, so no notification follows."""
    if response.status_code != 207:
        return True
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and bool(body.get("success") or body.get("updated"))


def _changes_entities(path: str) -> bool:
    below = path.removeprefix("/entities/") if path.startswith("/entities/") else None
    return (
        path.endswith("/attrs")
        or path == "/entityOperations/upsert"
        or (below is not None and "/" not in below)
        # An attribute written back whole, by its name: `/entities/{id}/attrs/{name}`.
        or (below is not None and below.count("/") == 2 and below.split("/")[1] == "attrs")
    )


def _new_sub_attributes(name: str, existing: dict[str, Any], fragment: dict[str, Any]) -> list[str]:
    """The sub-attributes the fragment brings that the attribute doesn't have yet."""
    new = [k for k, v in fragment.items() if _sub_attribute_name(k) and k not in existing and isinstance(v, dict)]
    for sub in new:
        if not isinstance(fragment[sub].get("type"), str):
            raise invalid(f"Sub-attribute {sub} of {name} needs a type and a value.")
    return new


@dataclass(frozen=True)
class _Page:
    limit: int
    offset: int
    selected: list[str]
    having: str | None


def _count_of(response: httpx.Response) -> int | None:
    try:
        return int(response.headers["NGSILD-Results-Count"])
    except (KeyError, ValueError):
        return None


def _listed(value: Any) -> list[str]:
    """A list from the broker, which answers a single item without the list around it."""
    if value is None:
        return []
    return [item for item in (value if isinstance(value, list) else [value]) if isinstance(item, str)]


def _same_type(a: Any, b: Any) -> bool:
    return (b in a) if isinstance(a, list) else a == b


def _import_problem(index: int, entity: Any) -> str | None:
    if not isinstance(entity, dict):
        return f"Entry {index + 1} is not an entity."
    entity_id = entity.get("id")
    if not isinstance(entity_id, str) or not _URI.fullmatch(entity_id):
        return "The entity has no valid ID (URI)."
    if not isinstance(entity.get("type"), str) or not entity["type"]:
        return "The entity has no type."
    return None


def _check_value(name: str, existing: dict[str, Any], fragment: dict[str, Any], force: bool = False) -> None:
    """Refuses an empty value, or text for a number. `force` lets such a value through, on purpose."""
    if "value" not in fragment or force:
        return
    if fragment["value"] in ("", None):
        raise invalid(f"{name} cannot be empty.")
    # Plain values compared: a declared number -- {"type": "…#double", "@value": 42.5} -- is a number.
    if _is_number(literal(existing.get("value"))) and not _is_number(literal(fragment["value"])):
        raise invalid(f"{name} must be a number.")


def _keep_datatype(existing: dict[str, Any], fragment: dict[str, Any]) -> dict[str, Any]:
    """The fragment with a plain number declared like the stored value, when that was declared.

    Scorpio's merge happens to keep a stored type today, but a replacing update drops it,
    so the datatype is sent rather than left to the broker (gh-84, design D3)."""
    if "value" not in fragment:
        return fragment
    return {**fragment, "value": declared(fragment["value"], existing.get("value"))}


def _stamped(existing: dict[str, Any], fragment: dict[str, Any]) -> dict[str, Any]:
    """The fragment with the observation time, when it changes a value and doesn't state a time."""
    if "observedAt" not in fragment and any(member in fragment for member in VALUE_MEMBERS):
        return {**fragment, "observedAt": _now()}
    return fragment


def _merge_fragment(name: str, existing: Any, fragment: dict[str, Any], force: bool = False) -> dict[str, Any]:
    if not isinstance(existing, dict):
        raise invalid(f"{name} cannot be changed this way.")
    _check_value(name, existing, fragment, force)
    fragment = _keep_datatype(existing, fragment)
    # The broker's merge needs the type, and keeps the value only if it is there.
    kept = {m: existing[m] for m in VALUE_MEMBERS if m in existing and m not in fragment}
    return {"type": existing.get("type"), **kept, **_stamped(existing, fragment)}


# Members an attribute holds about itself (NGSI-LD core); they are never sub-attributes.
RESERVED_MEMBERS = (
    "type",
    "datasetId",
    "observedAt",
    "unitCode",
    "createdAt",
    "modifiedAt",
    "deletedAt",
    "instanceId",
    "lang",
    "objectType",
    "previousValue",
    "previousObject",
    "@context",
    "@id",
    "@type",
)


def _sub_attribute_name(name: str) -> bool:
    return name not in (*RESERVED_MEMBERS, *VALUE_MEMBERS)


def _walk(instance: dict[str, Any], path: list[str]) -> tuple[dict[str, Any] | None, int]:
    """The sub-attribute at the path, or None and the index of the first level that isn't there."""
    level = instance
    for depth, sub in enumerate(path):
        found = level.get(sub) if _sub_attribute_name(sub) else None
        if not isinstance(found, dict):
            return None, depth
        level = found
    return level, len(path)


def _level_name(name: str, path: list[str]) -> str:
    return ".".join([name, *path])


# Members a change may clear by giving them as `null`: an attribute's unit.
CLEARABLE = ("unitCode",)


def _clears(fragment: dict[str, Any]) -> bool:
    return any(member in fragment and fragment[member] is None for member in CLEARABLE)


def _cleared(attribute: dict[str, Any]) -> dict[str, Any]:
    """The attribute without the members given as `null` to clear them."""
    return {k: v for k, v in attribute.items() if not (k in CLEARABLE and v is None)}


def _instances_of(current: dict[str, Any], entity_id: str, name: str, dataset_id: str | None) -> list[dict[str, Any]]:
    """The attribute's instances in the entity as read, every dataset, or the one named."""
    if name in RESERVED or name not in current:
        raise not_found(f"{entity_id} has no attribute {name}.")
    existing = current[name]
    instances = [i for i in (existing if isinstance(existing, list) else [existing]) if isinstance(i, dict)]
    if dataset_id is not None:
        instances = [i for i in instances if i.get("datasetId") == dataset_id]
        if not instances:
            raise not_found(f"{name} has no instance with that dataset.")
    return instances


def _of_dataset(instances: list[dict[str, Any]], dataset_id: str | None) -> list[dict[str, Any]]:
    """The instances of the dataset named, `@none` the default one; every instance without a name."""
    if dataset_id is None:
        return instances
    wanted = None if dataset_id == DEFAULT_INSTANCE else dataset_id
    return [i for i in instances if i.get("datasetId") == wanted]


def _has_datasets(existing: Any) -> bool:
    """Whether the attribute has several instances, or one with a dataset."""
    return isinstance(existing, list) or (isinstance(existing, dict) and existing.get("datasetId") is not None)


def _with_instance_merged(
    name: str, existing: Any, fragment: dict[str, Any], force: bool, exact: bool = False
) -> list[dict[str, Any]]:
    """Every instance of the attribute, with the fragment merged into the one of its dataset."""
    instances = [i for i in (existing if isinstance(existing, list) else [existing]) if isinstance(i, dict)]
    wanted = fragment.get("datasetId")
    for index, instance in enumerate(instances):
        if instance.get("datasetId") == wanted:
            _check_value(name, instance, fragment, force)
            merged = _cleared(
                {**instance, **_stamped(instance, fragment if exact else _keep_datatype(instance, fragment))}
            )
            return [*instances[:index], merged, *instances[index + 1 :]]
    raise not_found(f"{name} has no instance with that dataset.")
