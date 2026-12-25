# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured retrieval REST router (RECOMMENDED DEFAULT for image/table-heavy documents).

Mounted under ``/structured/*`` alongside the default retrieval endpoints.
Reads from the structured pgvector collection
(``settings.STRUCTURED_INDEX_NAME``) written by the ingestion-service's
structured pipeline.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from common_lib.api_utils import internal_error
from common_lib.logger import get_logger
from common_lib.realms import REALM_PATTERN, realm_collection
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore

from .retrieval.structured_pipeline import StructuredRetrievalPipeline

logger = get_logger("retrieval.structured-api")

router = APIRouter(prefix="/structured", tags=["Structured (recommended)"])

# One pipeline per collection: the index itself and each realm's collection
# (see common_lib.realms). Realm pipelines share the first one's model clients.
_retrievals: Dict[str, StructuredRetrievalPipeline] = {}


def get_retrieval(realm: Optional[str] = None) -> StructuredRetrievalPipeline:
    collection = realm_collection(settings.STRUCTURED_INDEX_NAME, realm)
    if collection not in _retrievals:
        first = next(iter(_retrievals.values()), None)
        if first is None:
            pipeline = StructuredRetrievalPipeline()
            if realm:
                pipeline.store = PgVectorStore(
                    embedding_client=pipeline.embedding, collection_name=collection
                )
        else:
            pipeline = StructuredRetrievalPipeline(
                store=PgVectorStore(embedding_client=first.embedding, collection_name=collection),
                embedding_client=first.embedding,
                reranker_client=first.reranker,
                vlm_client=first.vlm,
            )
        _retrievals[collection] = pipeline
    return _retrievals[collection]


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class StructuredRetrieveRequest(BaseModel):
    query: str = Field(..., max_length=settings.RETRIEVAL_MAX_QUERY_CHARS)
    top_k: Optional[int] = Field(None, ge=1, le=settings.RETRIEVAL_MAX_TOP_K)
    top_n: Optional[int] = Field(None, ge=1, le=settings.RETRIEVAL_MAX_TOP_K)
    filename: Optional[str] = Field(
        None, max_length=255, description="Restrict search to a single ingested document."
    )
    filenames: Optional[List[str]] = Field(
        None,
        max_length=1000,
        description="Restrict search to these documents (OR). Overrides filename.",
    )
    include_images: bool = Field(
        False, description="Include image_base64 in results (diagnostic/UI use only)."
    )
    realm: Optional[str] = Field(
        None,
        pattern=REALM_PATTERN,
        description="Search only this realm's collection; none: the shared index.",
    )


class StructuredAnswerResponse(BaseModel):
    answer: str
    sources: List[Dict[str, Any]]


def _build_where(req: StructuredRetrieveRequest) -> Optional[Dict]:
    if req.filenames:
        return {"filename": {"$in": req.filenames}}
    if req.filename:
        return {"filename": {"$eq": req.filename}}
    return None


# --------------------------------------------------------------------------- #
# Retrieval
# --------------------------------------------------------------------------- #
@router.post("/retrieve", summary="Retrieve reranked hits (structured)")
def retrieve(req: StructuredRetrieveRequest) -> List[Dict[str, Any]]:
    where = _build_where(req)
    try:
        results = get_retrieval(req.realm).retrieve(
            req.query, top_k=req.top_k, top_n=req.top_n, where=where
        )
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Structured retrieval failed", exc)
    if req.include_images:
        return results
    return [{k: v for k, v in r.items() if k != "image_base64"} for r in results]


@router.post(
    "/answer",
    summary="Full RAG answer (structured)",
    response_model=StructuredAnswerResponse,
)
def answer(req: StructuredRetrieveRequest) -> Dict[str, Any]:
    where = _build_where(req)
    try:
        return get_retrieval(req.realm).answer(
            req.query, top_k=req.top_k, top_n=req.top_n, where=where
        )
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Structured answer failed", exc)
