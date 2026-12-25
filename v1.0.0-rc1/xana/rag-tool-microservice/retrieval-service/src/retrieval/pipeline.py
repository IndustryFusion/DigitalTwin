# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Retrieval pipeline: embed query -> vector search -> rerank -> VLM answer.

The query is embedded once (multimodal space) and searched against the shared
collection so text chunks, table chunks, image captions and native image
vectors all compete. Candidates are deduplicated, reranked by the Qwen3-VL
reranker (using text / caption surrogates), and the top results — including the
actual figure images — are handed to the Qwen3-VL VLM for a grounded answer.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from common_lib.clients.embedding_client import EmbeddingClient
from common_lib.clients.reranker_client import RerankerClient
from common_lib.clients.vlm_client import VLMClient
from common_lib.logger import get_logger
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore

logger = get_logger("rag.retrieval")


class RetrievalPipeline:
    """Orchestrates multimodal retrieval, reranking and answer generation."""

    def __init__(
        self,
        store: PgVectorStore | None = None,
        embedding_client: EmbeddingClient | None = None,
        reranker_client: RerankerClient | None = None,
        vlm_client: VLMClient | None = None,
    ) -> None:
        self.embedding = embedding_client or EmbeddingClient()
        self.store = store or PgVectorStore(embedding_client=self.embedding)
        self.reranker = reranker_client or RerankerClient()
        self.vlm = vlm_client or VLMClient()

    # ------------------------------------------------------------------ #
    # Retrieve (+ rerank)
    # ------------------------------------------------------------------ #
    def retrieve(
        self,
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        top_k = top_k or settings.RETRIEVAL_TOP_K
        # When top_n is not explicitly set, return all top_k candidates so that
        # the caller's top_k controls output count (not the RERANK_TOP_N default).
        top_n = top_n if top_n is not None else top_k

        query_vector = self.embedding.embed_query(query)
        hits = self.store.search_by_vector(query_vector, k=top_k, where=where)
        candidates = self._to_records(hits)

        if not candidates:
            return []

        if settings.ENABLE_RERANKER:
            candidates = self._rerank(query, candidates, top_n=top_n)
            # top_n only applies after reranking — it selects the best N from
            # the full top_k candidate pool. Without a reranker the caller
            # already controls result count via top_k, so return all of them.
            return candidates[:top_n]

        return candidates

    def _to_records(self, hits) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for doc, distance in hits:
            meta = dict(doc.metadata or {})
            records.append(
                {
                    "text": doc.page_content,
                    "caption": meta.get("caption", ""),
                    "modality": meta.get("modality", "text"),
                    "content_type": meta.get("content_type", "text"),
                    "filename": meta.get("filename"),
                    "page": meta.get("page"),
                    "bbox": meta.get("bbox"),
                    "vector_score": float(1.0 - distance),
                    "image_base64": meta.get("image_base64"),
                    "image_mime": meta.get("image_mime", "image/png"),
                }
            )
        return records

    def _rerank(
        self, query: str, records: List[Dict[str, Any]], top_n: int | None = None
    ) -> List[Dict[str, Any]]:
        # Prefer the caption for image records; fall back to text surrogate.
        docs = [
            (r.get("caption") or r.get("text") or "").strip() or "[image]"
            for r in records
        ]
        ranking = self.reranker.rerank(query, docs, top_n=top_n)
        reordered: List[Dict[str, Any]] = []
        for idx, score in ranking:
            if 0 <= idx < len(records):
                rec = dict(records[idx])
                rec["rerank_score"] = float(score)
                reordered.append(rec)
        return reordered or records

    # ------------------------------------------------------------------ #
    # Full RAG answer
    # ------------------------------------------------------------------ #
    def answer(
        self,
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        where: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        results = self.retrieve(query, top_k=top_k, top_n=top_n, where=where)
        if not results:
            return {
                "answer": "Es wurden keine relevanten Inhalte gefunden. / No relevant content found.",
                "sources": [],
            }

        context_parts: List[str] = []
        images: List[str] = []
        for i, rec in enumerate(results, start=1):
            location = f"{rec.get('filename')} (Seite/Page {rec.get('page')})"
            body = rec.get("caption") or rec.get("text") or ""
            context_parts.append(f"[{i}] {location} [{rec.get('content_type')}]\n{body}")
            if (
                rec.get("image_base64")
                and len(images) < settings.ANSWER_MAX_IMAGES
            ):
                images.append(rec["image_base64"])

        context_text = "\n\n".join(context_parts)
        answer_text = self.vlm.answer(
            question=query,
            context_text=context_text,
            images_base64=images,
        )

        sources = [
            {
                "filename": r.get("filename"),
                "page": r.get("page"),
                "modality": r.get("modality"),
                "content_type": r.get("content_type"),
                "vector_score": r.get("vector_score"),
                "rerank_score": r.get("rerank_score"),
                "bbox": r.get("bbox"),
                "has_image": bool(r.get("image_base64")),
            }
            for r in results
        ]
        return {"answer": answer_text, "sources": sources}
