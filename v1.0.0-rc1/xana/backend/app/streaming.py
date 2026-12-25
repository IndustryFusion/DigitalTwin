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
"""Stream processing, read-only: the Flink cluster and its jobs, backpressure, and Kafka consumer lag.

Three sources, each failing on its own: Flink's REST API, the Kubernetes API of the platform's namespace (with
the backend's own service account) and Kafka's admin API. Nothing here changes anything in any of them.
"""

from __future__ import annotations

import asyncio
import re
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.config import Settings
from app.errors import Refused, invalid, not_found, unavailable
from app.redact import redact_text

SERVICE_ACCOUNT_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
IN_CLUSTER_API = "https://kubernetes.default.svc"
# Not finished: these keep a job listed. Anything else (FINISHED, CANCELED, FAILED, SUSPENDED) is done.
DONE_STATES = {"FINISHED", "CANCELED", "FAILED", "SUSPENDED"}
LEVELS = ["ok", "low", "high"]  # the order of how bad a backpressure level is; `unknown` is none of them
CONCURRENCY = 8  # requests to the JobManager at a time
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
# A job's exceptions, newest first: at most EXCEPTIONS_MAX at a time, each stack trace cut to TRACE_MAX characters.
EXCEPTIONS_LIMIT = 10
EXCEPTIONS_MAX = 50
TRACE_MAX = 8_000
MESSAGE_MAX = 500
SOURCE_OFFSET = re.compile(r"\.KafkaSourceReader\.topic\.(?P<topic>.+)\.partition\.(?P<partition>\d+)\.currentOffset$")

# The resources read in the platform's namespace: (group or "" for the core API, version, plural).
RESOURCES = {
    "beamsqlstatementsets": ("industry-fusion.com", "v1alpha4"),
    "kafkatopics": ("kafka.strimzi.io", "v1beta2"),
    "flinkdeployments": ("flink.apache.org", "v1beta1"),
    "pods": ("", "v1"),
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def health_of(core: str | None, validation: str | None) -> dict[str, Any]:
    """Unhealthy without a running Core Services job, healthy with it and the SHACL validation, else degraded."""
    if core != "RUNNING":
        status, reason = "unhealthy", "Core Services is not running."
    elif validation != "RUNNING":
        status, reason = "degraded", "SHACL validation is not running."
    else:
        status, reason = "healthy", None
    return {"status": status, "reason": reason, "core": core, "validation": validation}


# Kubernetes


class KubeProblem(Exception):
    """A list that could not be read, said for an operator: what, and what to check."""


class KubeReader:
    """GETs namespaced lists from the API server with the Pod's service-account token. Nothing else."""

    def __init__(
        self,
        settings: Settings,
        api_url: str = IN_CLUSTER_API,
        token_dir: Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        verify: bool | None = None,
    ) -> None:
        self._s = settings
        self._api = api_url.rstrip("/")
        self._dir = Path(token_dir) if token_dir is not None else SERVICE_ACCOUNT_DIR
        self._transport = transport
        self._verify = verify

    @property
    def namespace(self) -> str:
        return self._s.platform_namespace

    def _token(self) -> str | None:
        try:
            # Read each time: the kubelet rotates the projected token.
            return (self._dir / "token").read_text().strip() or None
        except OSError:
            return None

    def _tls(self) -> bool | ssl.SSLContext:
        if self._verify is not None:
            return self._verify
        return ssl.create_default_context(cafile=str(self._dir / "ca.crt"))

    async def items(self, resource: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        token = self._token()
        if token is None:
            raise KubeProblem(f"{resource} can't be read outside a cluster: the backend has no service-account token.")
        group, version = RESOURCES[resource]
        prefix = f"/apis/{group}/{version}" if group else f"/api/{version}"
        url = f"{self._api}{prefix}/namespaces/{self.namespace}/{resource}"
        params = {"labelSelector": label_selector} if label_selector else None
        try:
            async with httpx.AsyncClient(
                timeout=self._s.health_timeout_s, transport=self._transport, verify=self._tls()
            ) as client:
                response = await client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        except (httpx.HTTPError, OSError) as exc:
            reason = type(exc).__name__
            raise KubeProblem(f"The Kubernetes API can't be reached to list {resource} ({reason}).") from exc
        if response.status_code in (401, 403):
            raise KubeProblem(
                f"The backend's service account may not list {resource} in namespace {self.namespace}: "
                "check the chart's platformReader Role."
            )
        if response.status_code == 404:
            raise KubeProblem(f"No {resource} resource type in the cluster: is its operator installed?")
        if response.status_code >= 400:
            raise KubeProblem(f"The Kubernetes API answered HTTP {response.status_code} to list {resource}.")
        items = response.json().get("items")
        return items if isinstance(items, list) else []

    async def request(
        self, method: str, path: str, *, json: Any = None, params: dict[str, str] | None = None
    ) -> httpx.Response:
        """One call to the API server at `path`; only a missing token or an unreachable server raise."""
        token = self._token()
        if token is None:
            raise KubeProblem(
                "The Kubernetes API can't be called outside a cluster: the backend has no service-account token."
            )
        try:
            async with httpx.AsyncClient(
                timeout=self._s.health_timeout_s, transport=self._transport, verify=self._tls()
            ) as client:
                return await client.request(
                    method,
                    f"{self._api}{path}",
                    json=json,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except (httpx.HTTPError, OSError) as exc:
            raise KubeProblem(f"The Kubernetes API can't be reached ({type(exc).__name__}).") from exc


# Kafka


@dataclass
class KafkaReading:
    """End offsets per topic and partition, and the committed offsets of each consumer group on those topics."""

    end: dict[str, dict[int, int]] = field(default_factory=dict)
    groups: dict[str, dict[str, dict[int, int]]] = field(default_factory=dict)


class KafkaSource(Protocol):
    async def read(self, topics: list[str]) -> KafkaReading: ...


class AdminKafka:
    """Kafka's admin API, through aiokafka: only metadata, end offsets and committed offsets are read."""

    def __init__(self, settings: Settings) -> None:
        self._s = settings

    async def read(self, topics: list[str]) -> KafkaReading:  # covered by test_streaming_real (a broker)
        from aiokafka import AIOKafkaConsumer, TopicPartition
        from aiokafka.admin import AIOKafkaAdminClient

        servers = self._s.kafka_bootstrap_servers
        timeout_ms = int(self._s.health_timeout_s * 1000)
        admin = AIOKafkaAdminClient(bootstrap_servers=servers, request_timeout_ms=timeout_ms, client_id="xana-pdt")
        consumer = AIOKafkaConsumer(
            bootstrap_servers=servers, request_timeout_ms=timeout_ms, enable_auto_commit=False, client_id="xana-pdt"
        )
        await admin.start()
        try:
            await consumer.start()
            try:
                partitions = []
                for topic in topics:
                    found = consumer.partitions_for_topic(topic)
                    if found is None:
                        await consumer._client.force_metadata_update()
                        found = consumer.partitions_for_topic(topic)
                    partitions += [TopicPartition(topic, p) for p in sorted(found or [])]
                ends = await consumer.end_offsets(partitions) if partitions else {}
            finally:
                await consumer.stop()
            reading = KafkaReading()
            for tp, offset in ends.items():
                reading.end.setdefault(tp.topic, {})[tp.partition] = offset
            wanted = set(topics)
            for group in await admin.list_consumer_groups():
                group_id = group[0]
                offsets = await admin.list_consumer_group_offsets(group_id)
                for tp, meta in offsets.items():
                    if tp.topic in wanted and meta.offset >= 0:
                        reading.groups.setdefault(group_id, {}).setdefault(tp.topic, {})[tp.partition] = meta.offset
            return reading
        finally:
            await admin.close()


# The grace rule


class LagJudge:
    """Says which consumers are behind, from the readings so far.

    The offsets a consumer is shown at are old when read: Flink's REST API caches its metrics (~10 s on the platform)
    and groups commit every few seconds. So a consumer that keeps up shows a small, steady lag on a busy topic. It is
    judged against the topic's end of `staleness_s` ago instead: behind when that lag is at least `min_records` in
    `samples` readings in a row. A reading with no end that old yet neither counts nor resets.
    """

    def __init__(self, min_records: int, samples: int, staleness_s: float) -> None:
        self.min_records, self.samples, self.staleness_s = min_records, samples, staleness_s
        self._ends: list[tuple[float, dict[str, dict[int, int]]]] = []
        self._streak: dict[tuple[str, str, str], int] = {}

    def record(self, at: float, ends: dict[str, dict[int, int]]) -> None:
        self._ends.append((at, {t: dict(p) for t, p in ends.items()}))
        # Keep what a later reading may still look back to, and one older than that.
        old = [i for i, (t, _) in enumerate(self._ends) if at - t >= self.staleness_s]
        if len(old) > 1:
            del self._ends[: old[-1]]

    def _end_before(self, at: float) -> dict[str, dict[int, int]] | None:
        found = None
        for t, ends in self._ends:
            if at - t >= self.staleness_s:
                found = ends
        return found

    def behind(self, at: float, topic: str, kind: str, name: str, read: dict[int, int]) -> bool:
        key = (topic, kind, name)
        then = self._end_before(at)
        if then is None or topic not in then:
            return self._streak.get(key, 0) >= self.samples
        if _lag(then[topic], read) >= self.min_records:
            self._streak[key] = self._streak.get(key, 0) + 1
        else:
            self._streak[key] = 0
        return self._streak[key] >= self.samples


# The service


class StreamingService:
    def __init__(
        self,
        settings: Settings,
        kube: KubeReader | None = None,
        kafka: KafkaSource | None = None,
        flink_transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._s = settings
        self._kube = kube or KubeReader(settings)
        self._kafka = kafka or AdminKafka(settings)
        self._transport = flink_transport
        self._clock = clock
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._judge = LagJudge(
            settings.kafka_lag_min_records, settings.kafka_lag_samples, settings.kafka_lag_staleness_s
        )

    async def _cached(self, key: str, fresh: bool, read: Callable[[], Awaitable[Any]]) -> Any:
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:  # two readers at once read the sources once
            hit = self._cache.get(key)
            now = self._clock()
            if not fresh and hit and now - hit[0] < self._s.health_cache_s:
                return hit[1]
            result = await read()
            self._cache[key] = (self._clock(), result)
            return result

    # Flink

    def _flink_url(self) -> str:
        url = self._s.flink_rest_url
        if not url:
            raise unavailable("Flink is not configured: set FLINK_REST_URL.", details={"hint": "FLINK_REST_URL"})
        return url.rstrip("/")

    def _flink_down(self, exc: Exception) -> Refused:
        return unavailable(
            f"Flink can't be reached ({type(exc).__name__}).",
            details={"probe": self._s.flink_rest_url, "hint": "Is the FlinkDeployment's JobManager running?"},
        )

    async def _flink(self, client: httpx.AsyncClient, path: str, params: dict[str, str] | None = None) -> Any:
        response = await client.get(f"{self._flink_url()}{path}", params=params)
        if response.status_code == 404:
            raise not_found("Flink doesn't know this job.")
        response.raise_for_status()
        return response.json()

    def _flink_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._s.health_timeout_s, transport=self._transport)

    async def _optional(self, problems: list[str], resource: str, **kw: Any) -> list[dict[str, Any]] | None:
        try:
            return await self._kube.items(resource, **kw)
        except KubeProblem as exc:
            problems.append(str(exc))
            return None

    async def overview(self, fresh: bool = False) -> dict[str, Any]:
        return await self._cached("overview", fresh, self._read_overview)

    async def _read_overview(self) -> dict[str, Any]:
        self._flink_url()
        problems: list[str] = []
        try:
            async with self._flink_client() as client:
                summary, tms, jobs = await asyncio.gather(
                    self._flink(client, "/overview"),
                    self._flink(client, "/taskmanagers"),
                    self._flink(client, "/jobs/overview"),
                )
        except Refused:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise self._flink_down(exc) from exc
        statement_sets, deployments = await asyncio.gather(
            self._optional(problems, "beamsqlstatementsets"), self._optional(problems, "flinkdeployments")
        )
        pods = None
        if deployments is not None:
            names = ",".join(d.get("metadata", {}).get("name", "") for d in deployments) or "none"
            pods = await self._optional(problems, "pods", label_selector=f"app in ({names})")

        all_jobs = [j for j in jobs.get("jobs", []) if isinstance(j, dict)]
        shown, finished = _shown_jobs(all_jobs)
        sets = _statement_sets(statement_sets)
        core_name = self._s.flink_core_job_name
        validation_ids, validation_name = self._validation_ids(sets)

        def role(j: dict[str, Any]) -> str | None:
            if j.get("name") == core_name:
                return "core"
            if j.get("jid") in validation_ids or j.get("name") == validation_name:
                return "validation"
            return None

        listed = [_job(j, role(j)) for j in shown]
        core = _state_of([j for j in listed if j["role"] == "core"])
        validation = _state_of([j for j in listed if j["role"] == "validation"])
        return {
            "checked_at": _now_iso(),
            "flink_url": self._s.flink_rest_url,
            "version": summary.get("flink-version"),
            "cluster": {
                "taskmanagers": summary.get("taskmanagers", 0),
                "slots_total": summary.get("slots-total", 0),
                "slots_free": summary.get("slots-available", 0),
                "taskmanager_list": [_taskmanager(t) for t in tms.get("taskmanagers", [])],
                "deployments": None if deployments is None else [_deployment(d) for d in deployments],
                "pods": None if pods is None else [_pod(p) for p in pods],
            },
            "health": health_of(core, validation),
            "jobs": listed,
            "finished_jobs": finished,
            "problems": problems,
        }

    def _validation_ids(self, sets: list[dict[str, Any]] | None) -> tuple[set[str], str]:
        name = self._s.flink_validation_statementset
        ids = {s["job_id"] for s in sets or [] if s["name"] == name and s["job_id"]}
        return ids, f"{self._s.platform_namespace}/{name}"

    async def backpressure(self, job_id: str, fresh: bool = False) -> dict[str, Any]:
        if not JOB_ID.match(job_id):
            raise not_found("Flink doesn't know this job.")
        return await self._cached(f"backpressure:{job_id}", fresh, lambda: self._read_backpressure(job_id))

    async def _read_backpressure(self, job_id: str) -> dict[str, Any]:
        gate = asyncio.Semaphore(CONCURRENCY)
        try:
            async with self._flink_client() as client:
                detail = await self._flink(client, f"/jobs/{job_id}")

                async def one(vertex: dict[str, Any]) -> dict[str, Any]:
                    async with gate:
                        sample = await self._flink(client, f"/jobs/{job_id}/vertices/{vertex['id']}/backpressure")
                    return _vertex_backpressure(vertex, sample)

                vertices = await asyncio.gather(*(one(v) for v in detail.get("vertices", [])))
        except Refused:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise self._flink_down(exc) from exc
        known = [v["level"] for v in vertices if v["level"] in LEVELS]
        order = {level: i for i, level in enumerate(["high", "low", "ok", "unknown"])}
        vertices.sort(key=lambda v: (order[v["level"]], -(v["ratio"] or 0)))
        return {
            "job_id": job_id,
            "level": max(known, key=LEVELS.index) if known else "unknown",
            "vertices": vertices,
            "checked_at": _now_iso(),
        }

    async def exceptions(self, job_id: str, limit: int = EXCEPTIONS_LIMIT, fresh: bool = False) -> dict[str, Any]:
        if not JOB_ID.match(job_id):
            raise not_found("Flink doesn't know this job.")
        if not 1 <= limit <= EXCEPTIONS_MAX:
            raise invalid(f"limit must be from 1 to {EXCEPTIONS_MAX}.")
        return await self._cached(f"exceptions:{job_id}:{limit}", fresh, lambda: self._read_exceptions(job_id, limit))

    async def _read_exceptions(self, job_id: str, limit: int) -> dict[str, Any]:
        """The job's exception history from Flink's REST interface (`/jobs/{id}/exceptions`) and its restarts (the
        job metric `numRestarts`); a restart count Flink does not give is named in `problems`."""
        problems: list[str] = []
        restarts: int | None = None
        try:
            async with self._flink_client() as client:
                detail = await self._flink(client, f"/jobs/{job_id}")
                found = await self._flink(client, f"/jobs/{job_id}/exceptions", {"maxExceptions": str(limit)})
                try:
                    metrics = await self._flink(client, f"/jobs/{job_id}/metrics", {"get": "numRestarts"})
                    restarts = _restarts(metrics)
                    if restarts is None:
                        problems.append("Flink reports no restart count (numRestarts) for this job.")
                except (Refused, httpx.HTTPError, ValueError) as exc:
                    problems.append(f"Flink's restart count of this job can't be read ({type(exc).__name__}).")
        except Refused:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise self._flink_down(exc) from exc
        entries, truncated = _exceptions(found if isinstance(found, dict) else {})
        return {
            "job_id": job_id,
            "name": detail.get("name"),
            "state": detail.get("state"),
            "restarts": restarts,
            "exceptions": entries[:limit],
            "truncated": truncated or len(entries) > limit,
            "checked_at": _now_iso(),
            "problems": problems,
        }

    # Kafka lag

    async def lag(self, fresh: bool = False) -> dict[str, Any]:
        return await self._cached("lag", fresh, self._read_lag)

    async def _read_lag(self) -> dict[str, Any]:
        servers = self._s.kafka_bootstrap_servers
        if not servers:
            raise unavailable("Kafka is not configured: set KAFKA_BOOTSTRAP_SERVERS.")
        try:
            declared = await self._kube.items("kafkatopics")
        except KubeProblem as exc:
            raise unavailable(f"The topics can't be listed. {exc}", details={"hint": "KafkaTopic resources"}) from exc
        names = {(t.get("spec") or {}).get("topicName") or t.get("metadata", {}).get("name") for t in declared}
        topics = sorted(n for n in names if n)
        problems: list[str] = []
        flink_offsets: dict[tuple[str, str], dict[int, int]] = {}
        try:
            reading, flink_offsets = await asyncio.gather(self._kafka.read(topics), self._flink_sources(problems))
        except Refused:
            raise
        except Exception as exc:  # noqa: BLE001 - any failure of the Kafka client means Kafka can't be read
            raise unavailable(
                f"Kafka can't be read ({type(exc).__name__}).",
                details={"probe": servers, "hint": "Is the Kafka cluster's bootstrap service reachable?"},
            ) from exc
        by_flink_name: dict[str, list[str]] = {}
        for topic in topics:
            by_flink_name.setdefault(topic.replace(".", "_"), []).append(topic)
        at = self._clock()
        judge = self._judge
        answer = []
        behind: list[dict[str, Any]] = []

        def consumer(topic: str, kind: str, name: str, read: dict[int, int]) -> dict[str, Any]:
            entry = {"kind": kind, "name": name, "lag": _lag(reading.end.get(topic, {}), read)}
            entry["behind"] = judge.behind(at, topic, kind, name, read)
            if entry["behind"]:
                behind.append({"topic": topic, "kind": kind, "name": name, "lag": entry["lag"]})
            return entry

        for topic in topics:
            end = reading.end.get(topic, {})
            consumers = []
            for group, offsets in reading.groups.items():
                if topic in offsets:
                    consumers.append(consumer(topic, "group", group, offsets[topic]))
            for (job_name, flink_topic), offsets in flink_offsets.items():
                matches = by_flink_name.get(flink_topic, [])
                if topic in matches:
                    entry = consumer(topic, "flink", job_name, offsets)
                    if len(matches) > 1:
                        entry["ambiguous"] = True
                    consumers.append(entry)
            consumers.sort(key=lambda c: (-c["lag"], c["kind"], c["name"]))
            answer.append(
                {
                    "topic": topic,
                    "partitions": len(end),
                    "end_offset": sum(end.values()),
                    "consumers": consumers,
                }
            )
        judge.record(at, reading.end)
        return {
            "checked_at": _now_iso(),
            "bootstrap": servers,
            "health": {"status": "degraded" if behind else "healthy", "behind": behind},
            "grace": {"min_records": judge.min_records, "samples": judge.samples, "staleness_s": judge.staleness_s},
            "topics": answer,
            "problems": problems,
        }

    async def _flink_sources(self, problems: list[str]) -> dict[tuple[str, str], dict[int, int]]:
        """What each running job's Kafka sources have read, per (job name, topic as Flink writes it)."""
        if not self._s.flink_rest_url:
            problems.append("Flink is not configured, so its jobs' lag isn't shown.")
            return {}
        found: dict[tuple[str, str], dict[int, int]] = {}
        gate = asyncio.Semaphore(CONCURRENCY)
        try:
            async with self._flink_client() as client:
                jobs = await self._flink(client, "/jobs/overview")
                running = [j for j in jobs.get("jobs", []) if j.get("state") == "RUNNING"]

                async def sources(j: dict[str, Any]) -> None:
                    async with gate:
                        detail = await self._flink(client, f"/jobs/{j['jid']}")
                    for vertex in detail.get("vertices", []):
                        if not str(vertex.get("name", "")).startswith("Source:"):
                            continue
                        base = f"/jobs/{j['jid']}/vertices/{vertex['id']}/subtasks/metrics"
                        async with gate:
                            ids = [m["id"] for m in await self._flink(client, base) if SOURCE_OFFSET.search(m["id"])]
                        if not ids:
                            continue
                        async with gate:
                            values = await self._flink(client, base, {"get": ",".join(ids), "agg": "max"})
                        for metric in values:
                            match = SOURCE_OFFSET.search(metric["id"])
                            offset = metric.get("max")
                            if match is None or offset is None or offset < 0:
                                continue
                            key = (j["name"], match["topic"])
                            # Flink reports the offset of the last record read; the next one to read is one further.
                            found.setdefault(key, {})[int(match["partition"])] = int(offset) + 1

                await asyncio.gather(*(sources(j) for j in running))
        except (httpx.HTTPError, ValueError, Refused) as exc:
            problems.append(f"Flink can't be read, so its jobs' lag isn't shown ({type(exc).__name__}).")
            return {}
        return found


def _restarts(metrics: Any) -> int | None:
    """The job metric numRestarts from `/jobs/{id}/metrics?get=numRestarts`: `[{"id": "numRestarts", "value": "2"}]`."""
    for metric in metrics if isinstance(metrics, list) else []:
        if isinstance(metric, dict) and metric.get("id") == "numRestarts":
            try:
                return int(float(metric.get("value")))
            except (TypeError, ValueError):
                return None
    return None


def _cut(text: Any, most: int) -> str | None:
    if not isinstance(text, str) or not text:
        return None
    return text if len(text) <= most else text[: most - 1] + "…"


def _exception(e: dict[str, Any], name_key: str, trace_key: str) -> dict[str, Any]:
    # Redacted before anything is cut, so no part of a secret is left at the cut.
    trace = redact_text(e[trace_key]) if isinstance(e.get(trace_key), str) else ""
    first = trace.strip().splitlines()[0] if trace.strip() else ""
    name = e.get(name_key) if name_key != trace_key else first.split(":", 1)[0]
    name = redact_text(name) if isinstance(name, str) else name
    message = first.split(":", 1)[1].strip() if ":" in first else None
    at = e.get("timestamp")
    concurrent = e.get("concurrentExceptions")
    return {
        "at": datetime.fromtimestamp(at / 1000, UTC).isoformat().replace("+00:00", "Z")
        if isinstance(at, int | float) and at > 0
        else None,
        "name": _cut(name, MESSAGE_MAX) or "Exception",
        "message": _cut(message, MESSAGE_MAX),
        "stacktrace": _cut(trace, TRACE_MAX),
        "task": e.get("taskName") or e.get("task"),
        "location": e.get("endpoint") or e.get("location"),
        "taskmanager": e.get("taskManagerId"),
        "concurrent": len(concurrent) if isinstance(concurrent, list) else 0,
    }


def _exceptions(found: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """The exceptions of `/jobs/{id}/exceptions`, newest first: the exception history (each entry one failure, which
    restarted or failed the job), or, from a Flink without it, the root exception and the task exceptions."""
    history = found.get("exceptionHistory")
    if isinstance(history, dict):
        entries = [e for e in history.get("entries") or [] if isinstance(e, dict)]
        listed = [_exception(e, "exceptionName", "stacktrace") for e in entries]
        return sorted(listed, key=lambda e: e["at"] or "", reverse=True), bool(history.get("truncated"))
    listed = [_exception(e, "exception", "exception") for e in found.get("all-exceptions") or [] if isinstance(e, dict)]
    root = found.get("root-exception")
    if not listed and isinstance(root, str) and root:
        listed = [_exception({"exception": root, "timestamp": found.get("timestamp")}, "exception", "exception")]
    return sorted(listed, key=lambda e: e["at"] or "", reverse=True), bool(found.get("truncated"))


def _lag(end: dict[int, int], read: dict[int, int]) -> int:
    """Σ over the partitions read of (end − read); a read offset past the end read counts as no lag."""
    return sum(max(0, end.get(p, 0) - offset) for p, offset in read.items())


def _shown_jobs(jobs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """The jobs not finished, and the latest of a name that has none active; and how many finished ones are hidden."""
    active = [j for j in jobs if j.get("state") not in DONE_STATES]
    active_names = {j.get("name") for j in active}
    latest: dict[str, dict[str, Any]] = {}
    for j in jobs:
        if j.get("state") in DONE_STATES and j.get("name") not in active_names:
            name = j.get("name")
            if name not in latest or j.get("start-time", 0) > latest[name].get("start-time", 0):
                latest[name] = j
    shown = sorted(active + list(latest.values()), key=lambda j: -j.get("start-time", 0))
    return shown, len(jobs) - len(shown)


def _job(j: dict[str, Any], role: str | None) -> dict[str, Any]:
    start = j.get("start-time")
    tasks = j.get("tasks") or {}
    return {
        "id": j.get("jid"),
        "name": j.get("name"),
        "state": j.get("state"),
        "start_time": datetime.fromtimestamp(start / 1000, UTC).isoformat().replace("+00:00", "Z")
        if isinstance(start, int | float) and start > 0
        else None,
        "duration_ms": j.get("duration"),
        "tasks_total": tasks.get("total"),
        "tasks_running": tasks.get("running"),
        "role": role,
    }


def _state_of(jobs: list[dict[str, Any]]) -> str | None:
    """RUNNING if any instance runs, else the newest one's state, else None."""
    if any(j["state"] == "RUNNING" for j in jobs):
        return "RUNNING"
    return jobs[0]["state"] if jobs else None


def _statement_sets(items: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if items is None:
        return None
    return sorted(
        (
            {
                "name": s.get("metadata", {}).get("name"),
                "state": (s.get("status") or {}).get("state"),
                "job_id": (s.get("status") or {}).get("job_id"),
            }
            for s in items
        ),
        key=lambda s: s["name"] or "",
    )


def _taskmanager(t: dict[str, Any]) -> dict[str, Any]:
    memory = t.get("memoryConfiguration") or {}
    hardware = t.get("hardware") or {}
    return {
        "id": t.get("id"),
        "slots": t.get("slotsNumber"),
        "free_slots": t.get("freeSlots"),
        "cpu_cores": hardware.get("cpuCores"),
        "memory": {
            "process_bytes": memory.get("totalProcessMemory"),
            "flink_bytes": memory.get("totalFlinkMemory"),
            "task_heap_bytes": memory.get("taskHeap"),
            "managed_bytes": memory.get("managedMemory"),
            "network_bytes": memory.get("networkMemory"),
        },
    }


def _deployment(d: dict[str, Any]) -> dict[str, Any]:
    status = d.get("status") or {}
    return {
        "name": d.get("metadata", {}).get("name"),
        "lifecycle": status.get("lifecycleState"),
        "job_manager": status.get("jobManagerDeploymentStatus"),
    }


def _pod(p: dict[str, Any]) -> dict[str, Any]:
    containers = (p.get("status") or {}).get("containerStatuses") or []
    return {
        "name": p.get("metadata", {}).get("name"),
        "component": (p.get("metadata", {}).get("labels") or {}).get("component"),
        "phase": (p.get("status") or {}).get("phase"),
        "ready": bool(containers) and all(c.get("ready") for c in containers),
        "restarts": sum(c.get("restartCount", 0) for c in containers),
    }


def _vertex_backpressure(vertex: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    subtasks = sample.get("subtasks") or []
    level = sample.get("backpressureLevel") or sample.get("backpressure-level")
    if sample.get("status") != "ok" or level not in LEVELS:
        level = "unknown"
    ratios = [s.get("ratio") for s in subtasks if isinstance(s.get("ratio"), int | float)]
    busy = [s.get("busyRatio") for s in subtasks if isinstance(s.get("busyRatio"), int | float)]
    return {
        "id": vertex.get("id"),
        "name": vertex.get("name"),
        "parallelism": vertex.get("parallelism"),
        "level": level,
        "ratio": max(ratios) if ratios and level != "unknown" else None,
        "busy_ratio": max(busy) if busy and level != "unknown" else None,
    }
