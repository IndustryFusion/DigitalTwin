# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""FastAPI REST layer for the retrieval microservice.

Owns the read-side of the RAG tool: embeds the query, searches pgvector,
reranks, and (for `/answer`) calls the VLM to produce a grounded answer. It
never writes to the index — that is the ``ingestion-service``'s job — so the
two scale and fail independently (retrieval stays up while a large ingest is
running, and vice versa).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field

from common_lib.api_utils import (
    BodySizeLimitMiddleware,
    api_docs_kwargs,
    internal_error,
    is_authorized,
    log_auth_mode,
    rate_limit,
    require_read_access,
)
from common_lib.clients.model_list import model_listed
from common_lib.clients.reranker_client import RerankerClient, reranker_status
from common_lib.logger import get_logger
from common_lib.settings import settings

from .retrieval.pipeline import RetrievalPipeline

logger = get_logger("retrieval.api")

app = FastAPI(
    title="RAG Tool — Retrieval Service",
    description=(
        "Retrieval + answer-generation microservice for image/table-heavy "
        "PDFs (multimodal embeddings + reranker + VLM)."
    ),
    version="0.1.0",
    dependencies=[Depends(require_read_access), Depends(rate_limit)],
    **api_docs_kwargs(),
)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=1024 * 1024)
log_auth_mode(logger)

# --------------------------------------------------------------------------- #
# Structured pipeline (RECOMMENDED DEFAULT for image/table-heavy documents) — mounted under /structured/*.
# --------------------------------------------------------------------------- #
if settings.ENABLE_STRUCTURED_PIPELINE:
    try:
        from .structured_api import router as structured_router

        app.include_router(structured_router)
        logger.info("Structured pipeline enabled -> /structured/*")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Structured pipeline unavailable: %s", exc)


_retrieval: RetrievalPipeline | None = None


def get_retrieval() -> RetrievalPipeline:
    global _retrieval
    if _retrieval is None:
        _retrieval = RetrievalPipeline()
    return _retrieval


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class RetrieveRequest(BaseModel):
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


class AnswerResponse(BaseModel):
    answer: str
    sources: List[Dict[str, Any]]


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #
@app.get("/health", tags=["Service"], summary="Health check")
def health(request: Request, probe: bool = False, models: bool = False) -> Dict[str, Any]:
    """Public liveness answer. Callers with a key also get the configured
    backends, with ``?probe=true`` a live test call to the reranker, and with
    ``?models=true`` whether each model's endpoint lists it (``available``:
    true, false, or null when the endpoint offers no model list)."""
    if not is_authorized(request):
        return {"status": "healthy"}
    if probe and settings.ENABLE_RERANKER:
        RerankerClient().rerank("ping", ["ping"])
    emb = settings.resolve_embedding()
    vlm = settings.resolve_vlm()
    rnk = settings.resolve_reranker()
    rnk_placeholder = "your-reranker-host" in rnk.endpoint
    rnk_last = reranker_status()

    def listed(provider: Any) -> Dict[str, Any]:
        if not models:
            return {}
        return {"available": model_listed(provider.endpoint, provider.model_name, provider.api_key)}

    return {
        "status": "healthy",
        "embedding": {
            "provider": emb.provider_name,
            "model": emb.model_name,
            **listed(emb),
        },
        "vlm": {
            "provider": vlm.provider_name,
            "model": vlm.model_name,
            **listed(vlm),
        },
        "reranker": {
            "enabled": settings.ENABLE_RERANKER,
            "provider": rnk.provider_name,
            "model": rnk.model_name,
            "configured": settings.ENABLE_RERANKER and not rnk_placeholder,
            # null until the first rerank call; false = last call failed and
            # results fell back to plain vector-search order.
            "last_call_ok": rnk_last["ok"],
            "last_error": rnk_last["error"],
            **(listed(rnk) if settings.ENABLE_RERANKER and not rnk_placeholder else {}),
        },
    }


# --------------------------------------------------------------------------- #
# Retrieval
# --------------------------------------------------------------------------- #
def _build_where(req: RetrieveRequest) -> Optional[Dict]:
    if req.filenames:
        return {"filename": {"$in": req.filenames}}
    if req.filename:
        return {"filename": {"$eq": req.filename}}
    return None


@app.post("/retrieve", tags=["Retrieval"], summary="Retrieve reranked hits")
def retrieve(req: RetrieveRequest) -> List[Dict[str, Any]]:
    where = _build_where(req)
    try:
        results = get_retrieval().retrieve(
            req.query, top_k=req.top_k, top_n=req.top_n, where=where
        )
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Retrieval failed", exc)
    if req.include_images:
        return results
    return [{k: v for k, v in r.items() if k != "image_base64"} for r in results]


@app.post(
    "/answer",
    tags=["Retrieval"],
    summary="Full RAG answer",
    response_model=AnswerResponse,
)
def answer(req: RetrieveRequest) -> Dict[str, Any]:
    where = _build_where(req)
    try:
        return get_retrieval().answer(
            req.query, top_k=req.top_k, top_n=req.top_n, where=where
        )
    except Exception as exc:  # noqa: BLE001
        raise internal_error(logger, "Answer failed", exc)
