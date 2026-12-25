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
"""The machine manuals: documents the agent searches, kept by the RAG tool, one collection per realm.

XANA reaches the tool only through its gateway (RAG_GATEWAY_URL). Reads, the agent's included, use the read key;
uploads, descriptions and deletions the full key. Every call names this deployment's realm, KEYCLOAK_REALM: the
realm of the operators' tokens. Nothing in a request chooses it, so an operator sees, and the agent searches, the
documents of their realm only.
"""

from __future__ import annotations

import base64
from typing import Any

import httpx

from app.config import Settings
from app.errors import Refused, bad_gateway, conflict, invalid, not_found, unavailable
from app.kms import decode_data_url
from xana_agent.sources.base import SourceUnavailable
from xana_agent.sources.manuals import GatewayError, GatewayManualSource, McpGateway, location

NOT_CONFIGURED = "No document service (RAG) is configured (RAG_GATEWAY_URL)."
MAX_UPLOAD_BYTES = 45 * 1024 * 1024  # as base64 in JSON about 61 MB: within the 64 MB the Ingress and the UI take
UPLOAD_TIMEOUT_S = 120
SEARCH_RESULTS = 8
# The RAG tool's stages and the roles their models have in the health report.
MODEL_ROLES = (("embedding", "rag_embedding"), ("vlm", "rag_vlm"), ("reranker", "rag_reranker"))
ROLE_LABELS = {"rag_embedding": "embedding", "rag_vlm": "figures and descriptions", "rag_reranker": "reranker"}
# The tool's states, as the UI names them.
STATES = {"completed": "done", "processing": "processing", "failed": "failed", "queued": "queued"}


def _progress(progress: Any) -> float | None:
    """0–1 while embedding (done of total); 0 in the stages before."""
    if not isinstance(progress, dict):
        return None
    done, total = progress.get("done"), progress.get("total")
    if isinstance(done, int | float) and isinstance(total, int | float) and total > 0:
        return min(1.0, max(0.0, done / total))
    return 0.0


# A 45 MB file as a base64 data URL in the JSON body, with room for its name and the JSON around it
MAX_BODY_BYTES = 4 * -(-MAX_UPLOAD_BYTES // 3) + 64 * 1024


def body_too_large() -> Refused:
    return Refused(
        "invalid", f"The upload is too large: a document may have at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", 413
    )


def too_large(name: str) -> Refused:
    return invalid(f"{name} is too large: a document may have at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")


STAGES = ("queued", "downloading_models", "parsing", "chunking", "embedding", "describing")


def _stage(status: str | None, progress: Any) -> dict[str, Any]:
    """What a running ingestion is doing: its stage, since when, and for embedding how many of how many records.
    Nothing for a finished one."""
    if status != "processing":
        return {"stage": None, "stage_since": None, "processed": None, "total": None}
    progress = progress if isinstance(progress, dict) else {}
    stage = progress.get("stage") if progress.get("stage") in STAGES else "queued"

    def count(value: Any) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return {
        "stage": stage,
        "stage_since": progress.get("since"),
        "processed": count(progress.get("done")),
        "total": count(progress.get("total")),
    }


def _refusal(exc: Exception, doing: str) -> Refused:
    """The tool's or the gateway's failure as a refusal: no address, no key, the service's own reason."""
    if isinstance(exc, SourceUnavailable):
        return bad_gateway(f"{doing} failed: {exc}")
    if isinstance(exc, GatewayError):
        reason = str(exc).split(": ", 1)[-1] if exc.status else str(exc)
        if exc.status == 404:
            return not_found(f"{doing} failed: not found.")
        if exc.status == 409:
            return conflict(f"{doing} failed: {reason}")
        if exc.status == 413:
            return invalid(f"{doing} failed: the file is too large.")
        if exc.status in (400, 415, 422):
            return invalid(f"{doing} failed: {reason}")
        return bad_gateway(f"{doing} failed: the document service (RAG) answered {exc.status or 'with an error'}.")
    raise exc


class ManualsService:
    """The manuals of this deployment's realm, for the API, the agent and the health check."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.realm = settings.keycloak_realm
        url = settings.rag_gateway_url
        self.configured = bool(url)
        full = settings.rag_gateway_api_key and settings.rag_gateway_api_key.get_secret_value()
        read = (settings.rag_gateway_read_key and settings.rag_gateway_read_key.get_secret_value()) or full
        http = httpx.AsyncClient(transport=transport)
        timeout = settings.rag_gateway_timeout_s
        self._read = McpGateway(url or "", read, http=http, timeout_s=timeout)
        self._write = McpGateway(url or "", full, http=http, timeout_s=timeout)
        # The RAG tool's models as the last health check read them, for the health report.
        self.last_models: list[dict[str, Any]] = []
        # What the agent reads; None when there is no gateway, so rounds run without the manuals.
        self.source = GatewayManualSource(self._read, self.realm) if self.configured else None

    def _check(self) -> None:
        if not self.configured:
            raise unavailable(NOT_CONFIGURED)

    async def _call(self, gateway: McpGateway, doing: str, tool: str, timeout_s: float | None = None, **args) -> Any:
        self._check()
        try:
            return await gateway.call(tool, {**args, "realm": self.realm}, timeout_s=timeout_s)
        except (SourceUnavailable, GatewayError) as exc:
            raise _refusal(exc, doing) from None

    async def documents(self) -> list[dict[str, Any]]:
        """The realm's documents: ready ones with their chunk count, and those being ingested or failed."""
        listed = await self._call(self._read, "Listing the documents", "list_docs_structured") or []
        return [
            {
                "name": d["filename"],
                "status": STATES.get(d.get("status"), "processing"),
                "uploaded_at": d.get("created_at"),
                "chunks": d.get("chunks") or 0,
                "description": d.get("description") or "",
                "error": d.get("error"),
                "job_id": d.get("job_id"),
                "progress": _progress(d.get("progress")) if d.get("status") == "processing" else None,
                **_stage(d.get("status"), d.get("progress")),
            }
            for d in listed
            if d.get("filename")
        ]

    async def upload(self, name: str, data_url: str) -> dict[str, Any]:
        """Starts the ingestion of a document; answers its job. A document with the same content that is already in
        the realm is not ingested again."""
        data = decode_data_url(data_url, limit=False)  # the manuals' own limit, not a KMS package's
        if not data:
            raise invalid("The file is empty.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise too_large(name)
        try:
            answer = await self._call(
                self._write,
                "Uploading the document",
                "ingest_doc_structured_base64",
                timeout_s=UPLOAD_TIMEOUT_S,
                filename=name,
                file_base64=base64.b64encode(data).decode(),
            )
        except Refused as refused:
            # A hop behind the gateway with a smaller limit: still the operator's limit to name.
            if refused.kind == "invalid" and "too large" in refused.message:
                raise too_large(name) from None
            raise
        status = answer.get("status")
        if status == "in_progress":
            raise conflict(f"{answer.get('filename') or name} is being ingested already.")
        return {
            "job_id": answer["job_id"],
            "name": answer.get("filename") or name,
            "status": "done" if status == "already_ingested" else "queued",
        }

    async def job(self, job_id: str) -> dict[str, Any]:
        job = await self._call(self._read, "Reading the ingestion", "get_ingestion_job", job_id=job_id, structured=True)
        summary = job.get("summary") or {}
        return {
            "job_id": job_id,
            "name": job.get("filename") or "",
            "status": STATES.get(job.get("status"), "processing"),
            "progress": 1.0 if job.get("status") == "completed" else (_progress(job.get("progress")) or 0.0),
            "error": job.get("error"),
            "chunks": (summary.get("text_chunks_ingested") or 0) + (summary.get("image_records_ingested") or 0)
            if summary
            else None,
            **_stage(job.get("status"), job.get("progress")),
        }

    async def describe(self, name: str, description: str) -> None:
        await self._call(
            self._write, "Saving the description", "describe_doc_structured", filename=name, description=description
        )

    async def delete(self, name: str) -> None:
        await self._call(self._write, "Deleting the document", "delete_doc_structured", filename=name)

    async def search(self, text: str, limit: int = SEARCH_RESULTS) -> list[dict[str, Any]]:
        """The passages the agent would find for `text`, best first."""
        hits = await self._call(self._read, "Searching the documents", "search_doc_structured", query=text, top_k=limit)
        return [
            {
                "document": h["filename"],
                "location": location(h),
                "text": (h.get("text") or h.get("caption") or "").strip(),
                "score": h.get("rerank_score", h.get("vector_score")) or 0.0,
            }
            for h in hits or []
            if h.get("filename")
        ]

    async def models(self) -> list[dict[str, Any]]:
        """The RAG tool's models, per stage, as the health report lists them next to the agent's: name, role,
        provider and whether its endpoint lists it (None: it offers no list). Empty when they can't be read."""
        if not self.configured:
            return []
        try:
            stages = await self._read.call("describe_models", {}) or {}
        except (SourceUnavailable, GatewayError):
            return []
        found = []
        for stage, role in MODEL_ROLES:
            model = stages.get(stage) or {}
            if not model.get("model") or (stage == "reranker" and not model.get("enabled")):
                continue
            provider = model.get("provider") or ""
            found.append(
                {"name": model["model"], "role": role, "provider": provider, "available": model.get("available")}
            )
        return found

    async def health(self) -> tuple[str, str]:
        """For the health check: whether the realm's documents can be listed, how many are ready, and whether the
        models documents need (embedding, figures) are offered by their endpoints."""
        self.last_models = []
        if not self.configured:
            return "not_configured", NOT_CONFIGURED
        try:
            listed = await self._read.call("list_docs_structured", {"realm": self.realm}) or []
        except (SourceUnavailable, GatewayError) as exc:
            return "error", str(_refusal(exc, "Listing the documents"))
        ready = sum(1 for d in listed if d.get("status") == "completed")
        detail = f"{ready} document{'' if ready == 1 else 's'} ready in realm {self.realm}"
        self.last_models = await self.models()
        missing = [m for m in self.last_models if m["available"] is False and m["role"] != "rag_reranker"]
        if missing:
            names = ", ".join(f"{m['name']} ({ROLE_LABELS[m['role']]})" for m in missing)
            return (
                "degraded",
                f"{detail}; not offered by their endpoints: {names}. Pull them, or check the ragTool* models.",
            )
        return "ok", detail
