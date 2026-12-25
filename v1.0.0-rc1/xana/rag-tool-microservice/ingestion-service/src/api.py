# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""FastAPI REST layer for the ingestion microservice.

Owns the write-side of the RAG tool: parses PDFs (and, via the structured
pipeline, DOCX/Markdown), chunks them, calls the embedding/VLM services and
writes vectors into pgvector. It never answers queries — that is the
``retrieval-service``'s job — so the two scale and fail independently.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Dict, List

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from common_lib.api_utils import (
    BodySizeLimitMiddleware,
    api_docs_kwargs,
    internal_error,
    log_auth_mode,
    rate_limit,
    require_api_key,
)
from common_lib.clients.seaweedfs_client import SeaweedFSClient
from common_lib.logger import get_logger
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore

from .api_helpers import client_error, delete_with_blobs
from .ingestion.pipeline import IngestionPipeline, _duplicate_response
from .ingestion.uploads import resolve_ingest_path

logger = get_logger("ingestion.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log_auth_mode(logger)
    # On startup: mark jobs stuck in 'processing' (no progress for 10 min)
    # as failed — orphaned by a previous pod restart. Fresh jobs are left
    # alone so a rolling deploy doesn't kill a sibling replica's work.
    try:
        store = PgVectorStore()
        n = store.fail_orphaned_jobs()
        if n:
            logger.warning("Marked %d orphaned job(s) as failed on startup", n)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Orphan recovery failed (non-fatal): %s", exc)
    if settings.ENABLE_STRUCTURED_PIPELINE:
        try:
            from common_lib.settings import settings as s
            from common_lib.store.pgvector_store import PgVectorStore as PV
            structured_store = PV(collection_name=s.STRUCTURED_INDEX_NAME)
            n2 = structured_store.fail_orphaned_jobs(include_realms=True)
            if n2:
                logger.warning("Marked %d orphaned structured job(s) as failed on startup", n2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Structured orphan recovery failed (non-fatal): %s", exc)
    yield


app = FastAPI(
    title="RAG Tool — Ingestion Service",
    description=(
        "Ingestion microservice: PDF/DOCX/Markdown parsing, chunking and "
        "vector writes for the multimodal RAG tool."
    ),
    version="0.1.0",
    lifespan=lifespan,
    dependencies=[Depends(require_api_key), Depends(rate_limit)],
    **api_docs_kwargs(),
)
# Base64 inflates uploads by 4/3; the slack covers the JSON around them.
app.add_middleware(
    BodySizeLimitMiddleware,
    max_bytes=settings.MAX_UPLOAD_BYTES * 4 // 3 + 64 * 1024,
)

# --------------------------------------------------------------------------- #
# Structured pipeline (RECOMMENDED DEFAULT for image/table-heavy documents) — mounted under /structured/*.
# Optional; lazy-guarded so a missing optional dependency (docling) never
# prevents the default ingestion service from booting.
# --------------------------------------------------------------------------- #
if settings.ENABLE_STRUCTURED_PIPELINE:
    try:
        from .structured_api import router as structured_router

        app.include_router(structured_router)
        logger.info("Structured pipeline enabled -> /structured/*")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Structured pipeline unavailable: %s", exc)


_ingestion: IngestionPipeline | None = None
_store: PgVectorStore | None = None
_storage: SeaweedFSClient | None = None


def get_ingestion() -> IngestionPipeline:
    global _ingestion
    if _ingestion is None:
        _ingestion = IngestionPipeline()
    return _ingestion


def get_store() -> PgVectorStore:
    global _store
    if _store is None:
        _store = PgVectorStore()
    return _store


def get_storage() -> SeaweedFSClient:
    global _storage
    if _storage is None:
        _storage = SeaweedFSClient()
    return _storage


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class IngestPathRequest(BaseModel):
    pdf_path: str = Field(..., description="Server-visible path to the PDF.")


class IngestBase64Request(BaseModel):
    filename: str = Field(..., max_length=255, description="Original file name.")
    pdf_base64: str = Field(..., description="Base64-encoded PDF bytes.")


class IngestPathsRequest(BaseModel):
    pdf_paths: List[str] = Field(
        ..., max_length=1000, description="Server-visible paths to the PDFs to ingest."
    )


class IngestFolderRequest(BaseModel):
    folder_path: str = Field(..., description="Server-visible folder path.")
    pattern: str = Field(
        "*.pdf", max_length=255, description="Glob pattern (recursive) for files to ingest."
    )


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #
def _pgvector_status() -> Dict[str, Any]:
    try:
        conn = PgVectorStore()._connect()
        try:
            conn.cursor().execute("SELECT 1")
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Health check: pgvector unreachable: %s", exc)
        return {"ok": False, "error": "unreachable (see service log)"}
    return {"ok": True}


@app.get("/health", tags=["Service"], summary="Liveness: the service runs")
def health() -> Dict[str, Any]:
    return {"status": "healthy", "pgvector": _pgvector_status()}


@app.get("/ready", tags=["Service"], summary="Readiness: 503 without the database")
def ready(response: Response) -> Dict[str, Any]:
    pgvector = _pgvector_status()
    if not pgvector["ok"]:
        response.status_code = 503
    return {"status": "ready" if pgvector["ok"] else "not ready", "pgvector": pgvector}


# --------------------------------------------------------------------------- #
# Ingestion
# --------------------------------------------------------------------------- #
def _respond(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Turn an ``in_progress`` duplicate result into a 409 Conflict; pass
    through everything else (``ingested`` / ``already_ingested``) as-is."""
    if summary.get("status") == "in_progress":
        raise HTTPException(status_code=409, detail=summary)
    return summary


@app.post("/ingest/path", tags=["Ingestion"], summary="Ingest a PDF by path")
def ingest_path(req: IngestPathRequest) -> Dict[str, Any]:
    try:
        return _respond(get_ingestion().ingest_pdf_path(resolve_ingest_path(req.pdf_path)))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise client_error(exc) or internal_error(logger, "Ingestion (path) failed", exc)


@app.post("/ingest/base64", tags=["Ingestion"], summary="Ingest a base64 PDF", status_code=202)
def ingest_base64(req: IngestBase64Request, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    try:
        result = get_ingestion().begin_ingest_base64(req.filename, req.pdf_base64)
    except Exception as exc:  # noqa: BLE001
        raise client_error(exc) or internal_error(logger, "Ingestion (base64) setup failed", exc)

    if not result["claimed"]:
        return _respond({"job_id": result["job_id"], **_duplicate_response(result, req.filename)})

    background_tasks.add_task(
        get_ingestion().run_ingestion, result["doc_path"], result["job_id"]
    )
    return {"job_id": result["job_id"], "filename": req.filename, "status": "queued"}


@app.get("/jobs/{job_id}", tags=["Ingestion"], summary="Poll ingestion job status")
def get_job(job_id: str) -> Dict[str, Any]:
    job = get_store().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job


@app.post(
    "/ingest/paths", tags=["Ingestion"], summary="Ingest multiple PDFs by path"
)
def ingest_paths(req: IngestPathsRequest) -> Dict[str, Any]:
    try:
        return get_ingestion().ingest_pdf_paths(req.pdf_paths)
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Ingestion (paths) failed", exc)


@app.post(
    "/ingest/folder",
    tags=["Ingestion"],
    summary="Ingest every PDF in a server-visible folder",
)
def ingest_folder(req: IngestFolderRequest) -> Dict[str, Any]:
    try:
        return get_ingestion().ingest_pdf_folder(req.folder_path, req.pattern)
    except Exception as exc:  # noqa: BLE001
        raise client_error(exc) or internal_error(logger, "Ingestion (folder) failed", exc)


# --------------------------------------------------------------------------- #
# Management (document lifecycle lives with ingestion — it owns the writes)
# --------------------------------------------------------------------------- #
@app.get("/documents", tags=["Management"], summary="List ingested documents")
def list_documents() -> List[Dict[str, Any]]:
    try:
        return get_store().list_documents()
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Listing documents failed", exc)


@app.delete(
    "/documents/{filename}", tags=["Management"], summary="Delete a document"
)
def delete_document(filename: str) -> Dict[str, Any]:
    try:
        deleted = delete_with_blobs(get_store(), get_storage, filename)
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Deleting document failed", exc)
    return {"filename": filename, "deleted_records": deleted}

