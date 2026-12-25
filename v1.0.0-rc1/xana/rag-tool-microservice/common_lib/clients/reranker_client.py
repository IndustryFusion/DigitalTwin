# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Client for the reranker service (e.g. Qwen3-VL-Reranker).

Posts a query plus candidate documents and receives relevance scores. The
request/response shape is normalised so it works with common reranker server
contracts (TEI-style ``/rerank`` and OpenAI/IONOS-style ``results`` payloads)
without any provider-specific branching -- switching between a self-hosted
reranker and IONOS Cloud AI Model Hub is a matter of ``RERANKER_PROVIDER``
(and its endpoint/model/key block) in settings.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Tuple

import requests

from common_lib.logger import get_logger
from common_lib.settings import settings

logger = get_logger("rag.reranker-client")

# Outcome of the most recent rerank call in this process, surfaced by the
# retrieval-service /health endpoint so a silently degraded reranker (identity
# order fallback) is visible without probing the — possibly paid — endpoint.
_last_status: Dict[str, Any] = {"ok": None, "error": None, "at": None}


def reranker_status() -> Dict[str, Any]:
    """``ok`` is None until the first call, then whether the last call worked."""
    return dict(_last_status)


def _record_status(ok: bool, error: str | None = None) -> None:
    _last_status.update(ok=ok, error=error, at=time.time())


class RerankerClient:
    """Reorders candidate documents by relevance to a query."""

    def __init__(
        self,
        endpoint: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
        provider: str | None = None,
    ) -> None:
        resolved = settings.resolve_reranker()
        self.provider = (provider or resolved.provider).strip().lower()
        self.endpoint = (endpoint or resolved.endpoint).rstrip("/")
        self.model_name = model_name or resolved.model_name
        self._api_key = api_key if api_key is not None else resolved.api_key
        logger.info(
            "Reranker client using provider=%s endpoint=%s model=%s (auth=%s)",
            self.provider,
            self.endpoint,
            self.model_name,
            "yes" if self._api_key else "no",
        )

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def rerank(
        self, query: str, documents: List[str], top_n: int | None = None
    ) -> List[Tuple[int, float]]:
        """Return ``(original_index, score)`` sorted by descending score.

        Falls back to the input order (identity ranking) if the reranker is
        unavailable, so retrieval degrades gracefully instead of failing.
        """
        if not documents:
            return []

        effective_top_n = top_n if top_n is not None else len(documents)
        payload = {
            "model": self.model_name,
            "query": query,
            "texts": documents,
            # Alternate key some servers expect.
            "documents": documents,
            "top_n": effective_top_n,
        }
        try:
            resp = requests.post(
                self.endpoint,
                json=payload,
                headers=self._headers(),
                timeout=settings.REQUEST_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            logger.error(
                "Reranker unavailable (%s); DEGRADED — falling back to retrieval order",
                exc,
            )
            _record_status(False, type(exc).__name__)
            return [(i, 0.0) for i in range(len(documents))]

        _record_status(True)
        ranked = self._parse(data, len(documents))
        ranked.sort(key=lambda x: x[1], reverse=True)
        return ranked

    @staticmethod
    def _parse(data, n: int) -> List[Tuple[int, float]]:
        # TEI style: [{"index": 0, "score": 0.9}, ...]
        if isinstance(data, list):
            return [
                (int(item["index"]), float(item.get("score", item.get("relevance_score", 0.0))))
                for item in data
                if isinstance(item, dict) and "index" in item
            ]
        if isinstance(data, dict):
            results = data.get("results") or data.get("data")
            if isinstance(results, list):
                out: List[Tuple[int, float]] = []
                for item in results:
                    idx = item.get("index", item.get("document_index"))
                    score = item.get(
                        "relevance_score", item.get("score", item.get("logit", 0.0))
                    )
                    if idx is not None:
                        out.append((int(idx), float(score)))
                if out:
                    return out
            scores = data.get("scores")
            if isinstance(scores, list):
                return [(i, float(s)) for i, s in enumerate(scores)]
        logger.warning("Unrecognised reranker payload; using identity order")
        return [(i, 0.0) for i in range(n)]
