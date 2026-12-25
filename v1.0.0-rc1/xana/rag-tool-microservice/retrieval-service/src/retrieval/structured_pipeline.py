# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured retrieval pipeline (RECOMMENDED DEFAULT for image/table-heavy documents).

A thin subclass of :class:`~src.retrieval.pipeline.RetrievalPipeline` that:

* targets the **structured** pgvector collection
  (``settings.STRUCTURED_INDEX_NAME``) by default, and
* surfaces the extra section metadata (``heading_path`` / ``section`` /
  ``breadcrumb``) both in the retrieved records and in the ``sources`` of a
  grounded answer, and injects the section breadcrumb into the VLM context so
  citations read like ``manual.pdf, p.47, § 4.3 Nozzle Replacement``.

It reuses the parent's embedding / vector-search / rerank / VLM-answer logic
verbatim, so behaviour is comparable to the default retrieval — only the
collection and the citation richness differ.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from common_lib.clients.embedding_client import EmbeddingClient
from common_lib.clients.reranker_client import RerankerClient
from common_lib.clients.vlm_client import VLMClient
from common_lib.logger import get_logger
from common_lib.settings import settings
from common_lib.text_utils import heading_path_str
from .pipeline import RetrievalPipeline
from common_lib.store.pgvector_store import PgVectorStore

logger = get_logger("rag.structured-retrieval")


class StructuredRetrievalPipeline(RetrievalPipeline):
    """Retrieval over the structured collection, with section-aware citations."""

    def __init__(
        self,
        store: PgVectorStore | None = None,
        embedding_client: EmbeddingClient | None = None,
        reranker_client: RerankerClient | None = None,
        vlm_client: VLMClient | None = None,
    ) -> None:
        embedding = embedding_client or EmbeddingClient()
        store = store or PgVectorStore(
            embedding_client=embedding,
            collection_name=settings.STRUCTURED_INDEX_NAME,
        )
        super().__init__(
            store=store,
            embedding_client=embedding,
            reranker_client=reranker_client,
            vlm_client=vlm_client,
        )

    def _to_records(self, hits) -> List[Dict[str, Any]]:
        records = super()._to_records(hits)
        for rec, (doc, _distance) in zip(records, hits):
            meta = doc.metadata or {}
            heading_path = meta.get("heading_path") or []
            rec["heading_path"] = heading_path
            rec["section"] = meta.get("section")
            rec["breadcrumb"] = meta.get("breadcrumb") or heading_path_str(
                heading_path
            )
        return records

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
            breadcrumb = rec.get("breadcrumb")
            if breadcrumb:
                location = f"{location} § {breadcrumb}"
            body = rec.get("caption") or rec.get("text") or ""
            context_parts.append(
                f"[{i}] {location} [{rec.get('content_type')}]\n{body}"
            )
            if rec.get("image_base64") and len(images) < settings.ANSWER_MAX_IMAGES:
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
                "section": r.get("section"),
                "heading_path": r.get("heading_path"),
                "breadcrumb": r.get("breadcrumb"),
                "modality": r.get("modality"),
                "content_type": r.get("content_type"),
                "vector_score": r.get("vector_score"),
                "rerank_score": r.get("rerank_score"),
                "has_image": bool(r.get("image_base64")),
            }
            for r in results
        ]
        return {"answer": answer_text, "sources": sources}
