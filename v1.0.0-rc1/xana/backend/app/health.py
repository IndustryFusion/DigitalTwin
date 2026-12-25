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
"""Health of every connection the backend has. Each check says where it looked, and what to look at if it fails."""

from __future__ import annotations

import asyncio
import logging
import ssl
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

import aiomqtt
import httpx
import psycopg

from app.config import Settings
from app.dataspace.gateway import GatewayClient
from app.errors import Refused
from app.events.subscription import (
    ACTIVE,
    BROKER_UNREACHABLE,
    DELIVERY_FAILING,
    NO_SERVICE_CLIENT,
    NOT_CONFIGURED,
    TENANT_LIMIT,
    WAITING,
    MachineWatch,
)
from app.ifric import RegistryClient
from app.manuals import ManualsService
from app.memory.migrate import Migrator
from app.ngsi.live import MQTT_USER, NOT_AUTHORISED
from app.redact import mask_url

log = logging.getLogger(__name__)

# `not_configured`: the installation has no such service set up -- neutral, and never part of the overall health.
Status = Literal["ok", "degraded", "error", "unknown", "not_configured"]
Probe = Callable[[], Awaitable[tuple[Status, str]]]

UNCONFIRMED = "could not be confirmed, so it is assumed to be available"
NO_DATASPACE = "No dataspace is configured"
NO_REGISTRY = "No IFRIC registry is configured"
NO_EVENTS = (
    "Machine events aren't configured: CALLBACK_BASE_URL is not set. A subscription made earlier stays in the "
    "context broker, and goes on delivering, until it is deleted there"
)
ANY_TRIPLE = "ASK { { ?s ?p ?o } UNION { GRAPH ?g { ?s ?p ?o } } }"
NO_MODEL_LIST = (404, 405, 501)  # an OpenAI-compatible server need not offer a model list

LABELS = {
    "memory": "Memory database",
    "timeseries": "Time-series store",
    "broker": "Context broker",
    "llm": "Language model",
    "gateway": "Dataspace gateway",
    "alerta": "Alert manager",
    "mqtt": "Message broker",
    "pgrest": "History service",
    "fuseki": "Ontology",
    "dataspace_connector": "Dataspace connector",
    "ifric": "IFRIC registry",
    "machine_events": "Machine events",
    "manuals": "Documents (RAG)",
}
HINTS = {
    "memory": "Check POSTGRES_MEMORY_URL, and that the database is running. Runs can't be stored without it.",
    "timeseries": "Check TIMESCALE_DB_URL and TIMESCALE_TABLE. The agent reads signal history from it.",
    "broker": "Check NGSI_URL, and that the context broker is running and ready (it is asked without a token).",
    "llm": "Check LLM_PROVIDER and LLM_MODEL, and that the model has been downloaded or the key is valid.",
    "alerta": "Check ALERTA_URL, which ends in /api, and ALERTA_API_KEY. The Alerts screen and alert events use it.",
    "mqtt": "Check MQTT_BROKER_URL, and that the MQTT broker is running (only that it can be reached is checked).",
    "pgrest": "Check PGREST_URL, and that the operator's token carries the role claim. The explorer's history uses it.",
    "fuseki": "Check FUSEKI_URL and FUSEKI_DATASET, and that shapes and knowledge are loaded. Value hints use it.",
    "gateway": "Check GATEWAY_URL, and that the dataspace's gateway is running.",
    "dataspace_connector": "Connect on the Dataspace screen, and check this participant's adapter.",
    "ifric": "Check IFRIC_URL, with its port, and that it shares a realm with the dataspace.",
    "manuals": (
        "Check RAG_GATEWAY_URL (the RAG tool's MCP endpoint) and RAG_GATEWAY_API_KEY or RAG_GATEWAY_READ_KEY. "
        "The agent searches the documents (RAG), and the System screen's Documents (RAG) pane uses it."
    ),
    "machine_events": (
        "Check CALLBACK_BASE_URL, that the context broker can reach it, and that the service client "
        "(KEYCLOAK_SERVICE_CLIENT_ID) has Factory-Reader and Subscriber, or Factory-Admin, on the broker's client."
    ),
}


# Scorpio's (Quarkus) readiness, which answers without a token.
BROKER_HEALTH = "/q/health/ready"
ACCESS_LABELS = {
    "broker_read": "Read the factory's data (context broker)",
    "broker_write": "Change the factory's data (context broker)",
    "mqtt_read": "Live updates (MQTT broker)",
}


def _entry(cid: str, status: str, detail: str) -> dict:
    return {"id": cid, "label": ACCESS_LABELS[cid], "status": status, "detail": detail}


def _down_checks(response: httpx.Response) -> str:
    """The health checks a not-ready broker names as down."""
    try:
        checks = response.json().get("checks") or []
        down = [str(c.get("name")) for c in checks if isinstance(c, dict) and c.get("status") != "UP"]
    except (ValueError, AttributeError):
        return ""
    return f"; down: {', '.join(down)}" if down else ""


@dataclass
class Check:
    id: str
    label: str
    status: Status
    latency_ms: int | None
    detail: str
    probe: str | None = None
    hint: str | None = None


def overall(statuses: list[Status]) -> Status:
    if all(s == "ok" for s in statuses):
        return "ok"
    if all(s == "error" for s in statuses):
        return "error"
    return "degraded"


class HealthService:
    """Runs the checks concurrently, each with a timeout, and caches the report briefly."""

    def __init__(
        self,
        settings: Settings,
        migrator: Migrator,
        probes: dict[str, Probe] | None = None,
        clock: Callable[[], float] = time.monotonic,
        transport: httpx.AsyncBaseTransport | None = None,
        token: Callable[[], str | None] | None = None,
        gateway: GatewayClient | None = None,
        registry: RegistryClient | None = None,
        machine_watch: MachineWatch | None = None,
        mqtt_client: Callable[..., aiomqtt.Client] = aiomqtt.Client,
        rights: Callable[[], dict | None] | None = None,
        manuals: ManualsService | None = None,
    ) -> None:
        self._manuals = manuals
        self._rag_models: list[dict[str, object]] = []
        self._rights = rights or (lambda: None)
        self._mqtt_client = mqtt_client
        self._machine_watch = machine_watch
        self._registry = registry
        self._token = token
        self._gateway = gateway
        self._s = settings
        self._transport = transport
        self._migrator = migrator
        self._redact = settings.redactor()
        self._probes = (
            probes
            if probes is not None
            else {
                "memory": self._memory,
                "timeseries": self._timeseries,
                "broker": self._broker,
                "llm": self._llm,
                "gateway": self._gateway_check,
                "alerta": self._alerta,
                "mqtt": self._mqtt,
                "pgrest": self._pgrest,
                "fuseki": self._fuseki,
                "dataspace_connector": self._connector_check,
                "ifric": self._ifric_check,
                "machine_events": self._machine_events_check,
                "manuals": self._manuals_check,
            }
        )
        self._clock = clock
        self._cached: tuple[float, dict, str | None] | None = None
        self._lock = asyncio.Lock()

    async def report(self, fresh: bool = False) -> dict:
        async with self._lock:
            now = self._clock()
            rights = self._rights()
            # Access belongs to the operator: another one is checked anew.
            who = repr(sorted(rights.items())) if rights else None
            if not fresh and self._cached and now - self._cached[0] < self._s.health_cache_s and self._cached[2] == who:
                return self._cached[1]
            checks, access = await asyncio.gather(
                asyncio.gather(*(self._run(cid, probe) for cid, probe in self._probes.items())),
                self._access(rights),
            )
            result = {
                # Only availability counts: what the operator may do never makes the platform degraded.
                "overall": overall(
                    [
                        c.status
                        for c in checks
                        if not (c.id == "machine_events" and self._events_off()) and c.status != "not_configured"
                    ]
                ),
                "checked_at": datetime.now(UTC).isoformat(),
                "checks": [asdict(c) for c in checks],
                "access": access,
                "models": self._models(checks),
            }
            self._cached = (now, result, who)
            return result

    async def model_problem(self) -> str | None:
        """Why the language model cannot be used right now, or None. Bounded by the check timeout."""
        probe = self._probes.get("llm")
        if probe is None:
            return None
        check = await self._run("llm", probe)
        return None if _usable(check) else f"The language model is not available: {check.detail}"

    def _models(self, checks: list[Check]) -> list[dict[str, object]]:
        s = self._s
        available = any(c.id == "llm" and _usable(c) for c in checks)
        name = "scripted" if s.llm_provider == "scripted" else s.llm_model
        agent = {"name": name, "role": "agent", "provider": s.llm_label, "available": available}
        # The RAG tool's models, configured apart from the agent's: read by the documents check.
        return [agent, *self._rag_models]

    async def _run(self, cid: str, probe: Probe) -> Check:
        start = time.perf_counter()
        timeout = self._s.health_timeout_s
        try:
            status, detail = await asyncio.wait_for(probe(), timeout)
        except TimeoutError:
            status, detail = "error", f"No answer within {timeout:g} s"
        except Exception as error:  # noqa: BLE001 - every failure is a reportable state
            status, detail = "error", _describe(error)
        detail = self._redact(detail)
        if status != "ok":
            log.warning("Health check %s: %s (%s)", cid, status, detail)
        latency = round((time.perf_counter() - start) * 1000)
        return Check(cid, LABELS.get(cid, cid), status, latency, detail, self._probe_address(cid), HINTS.get(cid))

    def _probe_address(self, cid: str) -> str | None:
        """Where a check looks, with any password masked."""
        s = self._s
        table = s.timescale_table.rsplit(".", 1)[-1]
        addresses = {
            "memory": s.postgres_memory_url.get_secret_value(),
            "timeseries": s.timescale_db_url.get_secret_value(),
            "broker": f"{s.ngsi_url.rstrip('/')}{BROKER_HEALTH}",
            "llm": self._llm_address(),
            "alerta": f"{s.alerta_url}/alerts/count",
            "mqtt": s.mqtt_broker_url,
            "pgrest": f"{s.pgrest_url.rstrip('/')}/{table}",
            "fuseki": f"{s.fuseki_url.rstrip('/')}/{s.fuseki_dataset}/sparql",
            "gateway": f"{s.gateway_url.rstrip('/')}/health" if s.gateway_url else None,
            "dataspace_connector": f"{s.gateway_url.rstrip('/')}/capabilities/requests" if s.gateway_url else None,
            "ifric": s.ifric_url,
            "machine_events": f"{s.callback_base_url.rstrip('/')}/events/ngsi" if s.callback_base_url else None,
            "manuals": s.rag_gateway_url,
        }
        address = addresses.get(cid)
        return mask_url(address) if address else None

    def _llm_address(self) -> str | None:
        s = self._s
        match s.llm_provider:
            case "ollama":
                return f"{s.ollama_url.rstrip('/')}/api/tags"
            case "anthropic":
                return "https://api.anthropic.com/v1/models"
            case "openai":
                return f"{(s.openai_base_url or 'https://api.openai.com/v1').rstrip('/')}/models"
        return None

    def _bearer(self) -> dict[str, str]:
        token = self._token() if self._token else None
        return {"Authorization": f"Bearer {token}"} if token else {}

    # Probes ------------------------------------------------------------------

    async def _memory(self) -> tuple[Status, str]:
        url = self._s.postgres_memory_url.get_secret_value()
        await _select_one(url, self._s.health_timeout_s)
        if not self._migrator.up_to_date:
            await self._migrator.try_apply()
        if self._migrator.error:
            return "error", self._migrator.error
        if not self._migrator.up_to_date:
            return "error", f"Reachable at {mask_url(url)}, but the schema could not be updated"
        migrations = _plural(len(self._migrator.applied), "migration")
        return "ok", f"Reachable at {mask_url(url)}; schema up to date ({migrations})"

    async def _timeseries(self) -> tuple[Status, str]:
        url = self._s.timescale_db_url.get_secret_value()
        table = self._s.timescale_table
        async with await _connect(url, self._s.health_timeout_s) as conn:
            cur = await conn.execute("SELECT to_regclass(%s)", (table,))
            exists = (await cur.fetchone())[0] is not None
        if not exists:
            return "degraded", f"Reachable at {mask_url(url)}, but table {table} does not exist"
        return "ok", f"Reachable at {mask_url(url)}; table {table} present"

    async def _broker(self) -> tuple[Status, str]:
        """Whether the context broker is available, asked without the operator: its health endpoint, or, where it
        has none, whether it answers at all -- a refusal of a request without a token is an answer."""
        base = self._s.ngsi_url.rstrip("/")
        async with httpx.AsyncClient(timeout=self._s.health_timeout_s, transport=self._transport) as client:
            response = await client.get(f"{base}{BROKER_HEALTH}")
            # Without a health endpoint, or with one a proxy guards: ask whether the broker answers at all.
            if response.status_code not in (401, 403, 404, 405) and not response.is_redirect:
                if response.status_code == 200:
                    return "ok", f"Ready at {mask_url(self._s.ngsi_url)}"
                down = _down_checks(response)
                return "error", f"{mask_url(base + BROKER_HEALTH)} is not ready (HTTP {response.status_code}){down}"
            response = await client.get(f"{base}/ngsi-ld/v1/types", headers=self._broker_headers(None))
        if response.status_code in (200, 401, 403):
            return "ok", f"Answers at {mask_url(self._s.ngsi_url)}"
        return "error", f"{mask_url(base)}/ngsi-ld/v1/types answered HTTP {response.status_code}"

    def _broker_headers(self, token: str | None) -> dict[str, str]:
        # As the platform's own clients ask: NGSI-LD answers its problem details in JSON-LD.
        headers = {"Accept": "application/ld+json"}
        if self._s.ngsi_tenant:
            headers["NGSILD-Tenant"] = self._s.ngsi_tenant
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    # Access ------------------------------------------------------------------

    async def _access(self, rights: dict | None) -> list[dict]:
        """What the requesting operator may do, from their roles, tried with their token only where a role allows.
        Never part of the platform's health. Machine events are not: the subscription never uses an operator's
        identity."""
        signin = bool(self._s.keycloak_url)
        if signin and rights is None:
            return [_entry(cid, "not_signed_in", "Nobody is signed in.") for cid in ACCESS_LABELS]
        token = self._token() if signin and self._token else None
        if signin and not rights["read"]:
            missing = f"No read access: that needs {rights['read_role']}. The broker was not asked."
            read = _entry("broker_read", "no_role", missing)
            mqtt = _entry("mqtt_read", "no_role", missing)
        else:
            read, mqtt = await asyncio.gather(self._read_access(token), self._mqtt_access(token))
        if not signin:
            write = _entry(
                "broker_write", read["status"], "Sign-in is off: the backend acts as itself, the broker decides."
            )
        elif rights["write"]:
            write = _entry("broker_write", "ok", f"The operator has {rights['write_role']}.")
        else:
            write = _entry("broker_write", "no_role", f"No write access: that needs {rights['write_role']}.")
        return [read, write, mqtt]

    def _events_off(self) -> bool:
        """Machine events aren't set up here, so they don't count towards the overall result."""
        return self._machine_watch is None or self._machine_watch.state == NOT_CONFIGURED

    async def _read_access(self, token: str | None) -> dict:
        address = f"{self._s.ngsi_url.rstrip('/')}/ngsi-ld/v1/types"
        try:
            async with httpx.AsyncClient(timeout=self._s.health_timeout_s, transport=self._transport) as client:
                response = await client.get(address, headers=self._broker_headers(token))
        except Exception as error:  # noqa: BLE001 - availability reports the broker's failure
            return _entry("broker_read", "unknown", f"Not checked: {self._redact(_describe(error))}")
        if response.status_code == 200:
            return _entry("broker_read", "ok", "The broker answers the operator's requests.")
        if response.status_code in (401, 403):
            sent = "the operator's token" if token else "no token"
            said = _broker_answer(response, token)
            detail = (
                f"The broker refused {sent} (HTTP {response.status_code}) although the role allows reading: likely a "
                f"misconfiguration. Check that KEYCLOAK_URL is the issuer the broker checks, Keycloak's external "
                f"address, and that NGSI_TENANT, if set, names a tenant that exists. The broker said: {said}"
            )
            return _entry("broker_read", "refused", self._redact(detail))
        return _entry("broker_read", "unknown", f"Not checked: the broker answered HTTP {response.status_code}.")

    async def _mqtt_access(self, token: str | None) -> dict:
        parts = urlsplit(self._s.mqtt_broker_url)
        secure = parts.scheme in ("mqtts", "ssl", "tls")
        try:
            async with self._mqtt_client(
                hostname=parts.hostname or "localhost",
                port=parts.port or (8883 if secure else 1883),
                username=MQTT_USER if token else None,
                password=token,
                identifier=f"xana-health-{uuid.uuid4().hex[:12]}",
                tls_context=ssl.create_default_context() if secure else None,
                timeout=self._s.health_timeout_s,
            ):
                pass
        except aiomqtt.MqttCodeError as error:
            if getattr(error.rc, "value", error.rc) in NOT_AUTHORISED:
                detail = (
                    "The MQTT broker refused the credentials although the role allows reading: likely a "
                    "misconfiguration."
                )
                return _entry("mqtt_read", "refused", detail)
            return _entry("mqtt_read", "unknown", f"Not checked: {self._redact(_describe(error))}")
        except Exception as error:  # noqa: BLE001 - availability reports the broker's failure
            return _entry("mqtt_read", "unknown", f"Not checked: {self._redact(_describe(error))}")
        return _entry("mqtt_read", "ok", "The MQTT broker accepts the operator for live updates.")

    async def _llm(self) -> tuple[Status, str]:
        s = self._s
        if s.llm_provider == "scripted":
            return "ok", "Scripted answers, no model"
        # Shorter than the check's own limit, so that a slow answer can be told from no answer.
        limit = httpx.Timeout(s.health_timeout_s * 0.8)
        async with httpx.AsyncClient(timeout=limit, transport=self._transport) as client:
            try:
                return await self._llm_state(client)
            except httpx.ReadTimeout:
                return "degraded", f"{self._label()} did not list its models in time; the model {UNCONFIRMED}"

    async def _alerta(self) -> tuple[Status, str]:
        s = self._s
        headers = {"Authorization": f"Key {s.alerta_api_key.get_secret_value()}"} if s.alerta_api_key else {}
        async with httpx.AsyncClient(timeout=s.health_timeout_s, transport=self._transport) as client:
            response = await client.get(f"{s.alerta_url}/alerts/count", params={"status": "open"}, headers=headers)
        if response.status_code in (401, 403):
            return "error", f"Alerta refused the key (HTTP {response.status_code})"
        if response.status_code != 200:
            return "error", f"Alerta answered HTTP {response.status_code}"
        return "ok", f"Reachable at {mask_url(s.alerta_url)}"

    async def _mqtt(self) -> tuple[Status, str]:
        """Whether the MQTT broker can be reached, without the operator: who it accepts is access."""
        parts = urlsplit(self._s.mqtt_broker_url)
        secure = parts.scheme in ("mqtts", "ssl", "tls")
        host, port = parts.hostname or "localhost", parts.port or (8883 if secure else 1883)
        _, writer = await asyncio.open_connection(host, port)
        writer.close()
        return "ok", f"Reachable at {host}:{port}"

    async def _pgrest(self) -> tuple[Status, str]:
        s = self._s
        table = s.timescale_table.rsplit(".", 1)[-1]
        url = f"{s.pgrest_url.rstrip('/')}/{table}"
        async with httpx.AsyncClient(timeout=s.health_timeout_s, transport=self._transport) as client:
            response = await client.get(url, params={"limit": 1}, headers=self._bearer())
        if response.status_code in (401, 403):
            return "error", f"PostgREST refused the token (HTTP {response.status_code})"
        if response.status_code != 200:
            return "error", f"PostgREST answered HTTP {response.status_code}"
        return "ok", f"Reachable at {mask_url(s.pgrest_url)}; table {table} can be read"

    async def _fuseki(self) -> tuple[Status, str]:
        s = self._s
        url = f"{s.fuseki_url.rstrip('/')}/{s.fuseki_dataset}/sparql"
        headers = {"Content-Type": "application/sparql-query", "Accept": "application/sparql-results+json"}
        async with httpx.AsyncClient(timeout=s.health_timeout_s, transport=self._transport) as client:
            response = await client.post(url, content=ANY_TRIPLE, headers=headers | self._bearer())
        if response.status_code in (401, 403):
            return "error", f"Fuseki refused the token (HTTP {response.status_code})"
        if response.status_code != 200:
            return "error", f"Fuseki answered HTTP {response.status_code} for dataset {s.fuseki_dataset}"
        try:
            holds_data = response.json()["boolean"] is True
        except (ValueError, KeyError, TypeError):
            return "error", "Fuseki sent an answer that can't be read"
        if not holds_data:
            return "degraded", f"Dataset {s.fuseki_dataset} is empty, so there are no value hints"
        return "ok", f"Dataset {s.fuseki_dataset} holds data"

    async def _dataspace_missing(self) -> str | None:
        """Why the dataspace isn't set up in this installation, or None: no gateway, no client, or no participant
        credential, neither in the deployment nor stored by an operator. Set up but unreachable is not this."""
        if self._gateway is None or not self._s.gateway_url:
            return NO_DATASPACE
        status = getattr(self._gateway.connection, "status", None)
        if status is None:
            return None
        state = await status()
        if state["state"] == "not_configured" and state.get("needs_sign_in"):
            return "The dataspace takes its client from an operator's sign-in: nobody has signed in yet"
        if state["state"] == "not_configured":
            return f"{NO_DATASPACE}: no client for the connection is set"
        if not state["credential_configured"]:
            return f"{NO_DATASPACE}: no participant credential is set, so it can't be connected"
        return None

    async def _gateway_check(self) -> tuple[Status, str]:
        if self._gateway is None or not self._s.gateway_url:
            return "not_configured", NO_DATASPACE
        await self._gateway.healthy()
        return "ok", f"Reachable at {mask_url(self._s.gateway_url)}"

    async def _manuals_check(self) -> tuple[Status, str]:
        if self._manuals is None:
            self._rag_models = []
            return "not_configured", "No document service (RAG) is configured (RAG_GATEWAY_URL)."
        result = await self._manuals.health()
        self._rag_models = list(self._manuals.last_models)
        return result

    async def _connector_check(self) -> tuple[Status, str]:
        if missing := await self._dataspace_missing():
            return "not_configured", missing
        if self._gateway.connection.token() is None:
            problem, retrying = self._gateway.connection.not_connected_reason()
            detail = "Not connected to the dataspace, so the path to the connector can't be checked"
            if problem:
                again = "It is tried again every minute." if retrying else "It is not tried again by itself."
                detail = f"{detail}. The last attempt failed: {problem} {again}"
            return "degraded", detail
        await self._gateway.request("GET", "/capabilities/requests", params={"status": "pending"})
        return "ok", "The participant's adapter answers; the connector behind it can't be checked from here"

    async def _ifric_check(self) -> tuple[Status, str]:
        if self._registry is None or not self._registry.configured:
            return "not_configured", NO_REGISTRY
        if self._gateway is not None and (missing := await self._dataspace_missing()):
            return "not_configured", f"{missing}, so the IFRIC registry can't be asked"
        participant = self._gateway.connection.participant_id if self._gateway else None
        return await self._registry.check(participant)

    async def _machine_events_check(self) -> tuple[Status, str]:
        watch = self._machine_watch
        if watch is None or watch.state == NOT_CONFIGURED:
            # Sign-in on without a service client says so; otherwise CALLBACK_BASE_URL isn't set.
            return "ok", watch.detail if watch is not None and watch.detail == NO_SERVICE_CLIENT else NO_EVENTS
        if watch.state == ACTIVE:
            return "ok", watch.detail
        return (
            "degraded" if watch.state in (WAITING, DELIVERY_FAILING, TENANT_LIMIT, BROKER_UNREACHABLE) else "error"
        ), watch.detail

    def _label(self) -> str:
        return (self._s.llm_provider_name or "Ollama") if self._s.llm_provider == "ollama" else self._s.llm_label

    async def _llm_state(self, client: httpx.AsyncClient) -> tuple[Status, str]:
        s = self._s
        model = s.llm_model
        label = self._label()
        if s.llm_provider == "ollama":
            response = await client.get(f"{s.ollama_url.rstrip('/')}/api/tags")
            response.raise_for_status()
            names = {m.get("name", "") for m in response.json().get("models", [])}
            if model in names or f"{model}:latest" in names:
                return "ok", f"{label} at {mask_url(s.ollama_url)}, model {model} available"
            return (
                "degraded",
                f"{label} at {mask_url(s.ollama_url)} is reachable, but model {model} is not downloaded yet",
            )
        if s.llm_provider == "anthropic":
            # The list is not searched for the model: it is paged, and aliases aren't listed.
            # A wrong model name shows when the first request fails.
            response = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": s.anthropic_api_key.get_secret_value(), "anthropic-version": "2023-06-01"},
            )
        else:
            base = (s.openai_base_url or "https://api.openai.com/v1").rstrip("/")
            key = s.openai_api_key
            headers = {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}
            response = await client.get(f"{base}/models", headers=headers)
            if response.status_code in NO_MODEL_LIST:
                return "degraded", f"{label} does not list its models; the model {UNCONFIRMED}"
            if response.status_code == 200 and not _lists_model(response, model):
                return "degraded", f"{label} is reachable, but does not list model {model}"
        if response.status_code in (401, 403):
            return "error", f"{label} rejected the API key"
        if response.status_code != 200:
            return "error", f"{label} answered HTTP {response.status_code}"
        return "ok", f"{label} reachable, model {model}"


async def _connect(url: str, connect_timeout_s: float) -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(url, connect_timeout=max(1, round(connect_timeout_s)), autocommit=True)


async def _select_one(url: str, connect_timeout_s: float) -> None:
    async with await _connect(url, connect_timeout_s) as conn:
        await conn.execute("SELECT 1")


def _broker_answer(response: httpx.Response, token: str | None) -> str:
    """The start of the broker's answer: NGSI-LD's problem details, else its first 300 characters."""
    text = ""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and (body.get("title") or body.get("detail")):
        text = ": ".join(str(body[k]) for k in ("title", "detail") if body.get(k))
    if not text:
        text = " ".join(response.text.split())
    text = text[:300] or "nothing"
    return text.replace(token, "***") if token else text


def _usable(check: Check) -> bool:
    """Whether a language model check allows work to start: a list that can't be read proves nothing."""
    return check.status == "ok" or (check.status == "degraded" and check.detail.endswith(UNCONFIRMED))


def _lists_model(response: httpx.Response, model: str) -> bool:
    """Whether an OpenAI-style model list holds `model`. A list without entries proves nothing."""
    try:
        listed = {str(item.get("id")) for item in response.json().get("data", [])}
    except (ValueError, AttributeError):
        return True
    return not listed or model in listed


def _describe(error: Exception) -> str:
    if isinstance(error, Refused):
        return error.message
    if isinstance(error, httpx.ConnectError | psycopg.OperationalError | OSError):
        return f"Not reachable: {str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__}"
    if isinstance(error, httpx.HTTPStatusError):
        return f"Answered HTTP {error.response.status_code}"
    return f"{type(error).__name__}: {error}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"
