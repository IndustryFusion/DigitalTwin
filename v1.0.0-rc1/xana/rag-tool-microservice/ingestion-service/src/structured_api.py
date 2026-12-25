# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured ingestion REST router (RECOMMENDED DEFAULT for image/table-heavy documents).

Mounted under ``/structured/*`` alongside the default ingestion endpoints.
Targets its own pgvector collection (``settings.STRUCTURED_INDEX_NAME``) and
accepts PDF, DOCX and Markdown. Every route takes an optional ``realm``: a
separate collection per realm (see :mod:`common_lib.realms`).

Self-contained: deleting this module, the ``ingestion/structured_*`` modules
and the single ``include_router`` line in :mod:`src.api` fully removes the
feature without affecting the default pipeline.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.api_utils import internal_error
from common_lib.clients.seaweedfs_client import SeaweedFSClient
from common_lib.logger import get_logger
from common_lib.realms import REALM_PATTERN, realm_collection
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore

from .api_helpers import client_error, delete_with_blobs
from .ingestion.structured_pipeline import StructuredIngestionPipeline, _duplicate_response
from .ingestion.uploads import resolve_ingest_path

logger = get_logger("ingestion.structured-api")

router = APIRouter(prefix="/structured", tags=["Structured (recommended)"])

# One pipeline and store per collection: the index itself and each realm's
# collection (see common_lib.realms). Realm pipelines share the first one's
# model and storage clients.
_ingestions: Dict[str, StructuredIngestionPipeline] = {}
_stores: Dict[str, PgVectorStore] = {}
_storage: SeaweedFSClient | None = None


def _collection(realm: Optional[str]) -> str:
    return realm_collection(settings.STRUCTURED_INDEX_NAME, realm)


def get_ingestion(realm: Optional[str] = None) -> StructuredIngestionPipeline:
    collection = _collection(realm)
    if collection not in _ingestions:
        first = next(iter(_ingestions.values()), None)
        if first is None:
            pipeline = StructuredIngestionPipeline(
                store=PgVectorStore(collection_name=collection) if realm else None
            )
        else:
            pipeline = StructuredIngestionPipeline(
                store=PgVectorStore(embedding_client=first.embedding, collection_name=collection),
                embedding_client=first.embedding,
                vlm_client=first.vlm,
                storage_client=first.storage,
            )
        _ingestions[collection] = pipeline
    return _ingestions[collection]


def get_store(realm: Optional[str] = None) -> PgVectorStore:
    collection = _collection(realm)
    if collection not in _stores:
        _stores[collection] = PgVectorStore(collection_name=collection)
    return _stores[collection]


def get_storage() -> SeaweedFSClient:
    global _storage
    if _storage is None:
        _storage = SeaweedFSClient()
    return _storage


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
REALM_DOC = "The realm whose collection is meant; none: the shared index."
RealmQuery = Query(None, pattern=REALM_PATTERN, description=REALM_DOC)


class StructuredIngestPathRequest(BaseModel):
    file_path: str = Field(
        ..., description="Server-visible path to a PDF, DOCX or Markdown file."
    )
    realm: Optional[str] = Field(None, pattern=REALM_PATTERN, description=REALM_DOC)


class StructuredIngestBase64Request(BaseModel):
    filename: str = Field(
        ..., max_length=255, description="Original file name (extension selects the parser)."
    )
    file_base64: str = Field(..., description="Base64-encoded file bytes.")
    realm: Optional[str] = Field(None, pattern=REALM_PATTERN, description=REALM_DOC)


# --------------------------------------------------------------------------- #
# Ingestion
# --------------------------------------------------------------------------- #
def _respond(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Turn an ``in_progress`` duplicate result into a 409 Conflict; pass
    through everything else (``ingested`` / ``already_ingested``) as-is."""
    if summary.get("status") == "in_progress":
        raise HTTPException(status_code=409, detail=summary)
    return summary


@router.post("/ingest/path", summary="Ingest a PDF/DOCX/MD by path (structured)")
def ingest_path(req: StructuredIngestPathRequest) -> Dict[str, Any]:
    try:
        return _respond(get_ingestion(req.realm).ingest_path(resolve_ingest_path(req.file_path)))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise client_error(exc) or internal_error(logger, "Structured ingestion (path) failed", exc)


@router.post("/ingest/base64", summary="Ingest a base64 PDF/DOCX/MD (structured)", status_code=202)
def ingest_base64(req: StructuredIngestBase64Request, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    try:
        result = get_ingestion(req.realm).begin_ingest_base64(req.filename, req.file_base64)
    except Exception as exc:  # noqa: BLE001
        raise client_error(exc) or internal_error(
            logger, "Structured ingestion (base64) setup failed", exc
        )

    if not result["claimed"]:
        return _respond({"job_id": result["job_id"], **_duplicate_response(result, req.filename)})

    background_tasks.add_task(
        get_ingestion(req.realm).run_ingestion, result["doc_path"], result["job_id"]
    )
    return {"job_id": result["job_id"], "filename": req.filename, "status": "queued"}


# --------------------------------------------------------------------------- #
# Job status
# --------------------------------------------------------------------------- #
@router.get("/jobs/{job_id}", summary="Poll ingestion job status")
def get_job(job_id: str, realm: Optional[str] = RealmQuery) -> Dict[str, Any]:
    job = get_store(realm).get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job


# --------------------------------------------------------------------------- #
# Management
# --------------------------------------------------------------------------- #
@router.get("/documents", summary="List structured-ingested documents")
def list_documents(realm: Optional[str] = RealmQuery) -> List[Dict[str, Any]]:
    try:
        return get_store(realm).list_documents()
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Listing structured documents failed", exc)


class UpdateDocumentRequest(BaseModel):
    description: str = Field(..., max_length=4000)


@router.patch("/documents/{filename}", summary="Update description for a structured document")
def update_document(
    filename: str, body: UpdateDocumentRequest, realm: Optional[str] = RealmQuery
) -> Dict[str, Any]:
    try:
        updated = get_store(realm).update_document_description(filename, body.description)
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Updating document description failed", exc)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Document '{filename}' not found")
    return {"filename": filename, "description": body.description}


@router.delete("/documents/{filename}", summary="Delete a structured document")
def delete_document(filename: str, realm: Optional[str] = RealmQuery) -> Dict[str, Any]:
    try:
        deleted = delete_with_blobs(get_store(realm), get_storage, filename)
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Deleting structured document failed", exc)
    return {"filename": filename, "deleted_records": deleted}
