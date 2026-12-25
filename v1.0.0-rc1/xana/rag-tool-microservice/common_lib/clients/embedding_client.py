# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Client for the multimodal embedding service (multimodal-embedding-serving).

Exposes ``embed_documents`` / ``embed_query`` for the text side (used by
``common_lib.store.pgvector_store.PgVectorStore``),
while also exposing image embedding helpers so figures/tables can be
embedded natively in the same vector space (recommended: a Qwen3-VL
embedding model).

Two provider contracts are supported (selected via ``EMBEDDING_PROVIDER``):

* ``local`` -- a self-hosted multimodal embedding server.
  ``POST {model, input:{type:text|image_base64|image_url,...}}
  -> {embedding: [...] | [[...]]}``
* ``cloud`` -- hosted cloud LLM API ``/v1/embeddings`` (e.g. Qwen3-VL-Embedding).
  Text-only input uses the plain OpenAI shape:
  ``POST {model, input: str|[str,...]} -> {data:[{embedding,index}]}``.
  Image (and mixed text+image) input instead uses a chat-style ``messages``
  payload: ``POST {model, messages:[{role:"user", content:[
  {type:"image_url", image_url:{url:...}}, {type:"text", text:...}]}],
  encoding_format:"float"} -> {data:[{embedding,index}]}`` (same response
  shape either way).
"""

from __future__ import annotations

import threading
import time
from typing import List

import requests

from common_lib.logger import get_logger
from common_lib.settings import settings

logger = get_logger("rag.embedding-client")

_RETRY_ON_500_DELAYS = [5, 15, 30]  # seconds between retries


def _is_nan_error(exc: requests.HTTPError) -> bool:
    """Return True when Ollama's Go JSON encoder rejected a NaN float in the embedding.

    This error is deterministic — retrying the same input will always reproduce it.
    The root cause is a chunk whose text triggers numerical instability in the model;
    the correct response is to skip that chunk, not to wait and retry.
    """
    return (
        exc.response is not None
        and exc.response.status_code == 500
        and "NaN" in exc.response.text
    )


class EmbeddingClient:
    """Delegates vector generation to the remote multimodal embedding API."""

    def __init__(
        self,
        endpoint: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
        provider: str | None = None,
    ) -> None:
        resolved = settings.resolve_embedding()
        self.provider = (provider or resolved.provider).strip().lower()
        self.endpoint = (endpoint or resolved.endpoint).rstrip("/")
        self.model_name = model_name or resolved.model_name
        self._api_key = api_key if api_key is not None else resolved.api_key
        # Both providers support image embedding; only the request shape differs.
        self.supports_images = True
        self._dim: int | None = None
        self._dim_lock = threading.Lock()
        logger.info(
            "Embedding client using provider=%s endpoint=%s model=%s "
            "supports_images=%s (auth=%s)",
            self.provider,
            self.endpoint,
            self.model_name,
            self.supports_images,
            "yes" if self._api_key else "no",
        )

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def warmup(self) -> None:
        """Load the model and pin it in memory (keep_alive=-1 = never evict).

        Called before a long docling parse so the model stays resident even
        if docling takes longer than Ollama's default keep-alive window (5 min).
        """
        try:
            if self.provider == "cloud":
                # /api/generate with keep_alive=-1 pins the model; works for
                # Ollama 0.x regardless of whether it's an embedding model.
                base_url = self.endpoint.rsplit("/v1/", 1)[0] if "/v1/" in self.endpoint else self.endpoint.rstrip("/").rsplit("/embeddings", 1)[0]
                requests.post(
                    f"{base_url}/api/generate",
                    json={"model": self.model_name, "keep_alive": -1, "prompt": ""},
                    headers=self._headers(),
                    timeout=30,
                )
            # Also do a real embedding call to confirm the model is ready.
            self._post_once(
                {"model": self.model_name, "input": ["warmup"]}
                if self.provider == "cloud"
                else {
                    "model": self.model_name,
                    "input": {"type": "text", "text": ["warmup"]},
                    "encoding_format": "float",
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Embedding warmup failed (non-fatal): %s", exc)

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #
    def _post_once(self, payload: dict):
        resp = requests.post(
            self.endpoint,
            json=payload,
            headers=self._headers(),
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            logger.error(
                "Embedding service returned %d: %s",
                resp.status_code,
                resp.text[:400],
            )
        resp.raise_for_status()
        return resp

    def _post(self, payload: dict) -> List[List[float]]:
        # Retry on 500 to handle the case where the model was evicted from
        # memory (e.g. after a long docling parse) and Ollama is reloading it.
        last_exc: Exception | None = None
        for attempt, delay in enumerate([0] + _RETRY_ON_500_DELAYS):
            if delay:
                logger.warning(
                    "Embedding 500 — retrying in %ds (attempt %d/%d)",
                    delay, attempt, len(_RETRY_ON_500_DELAYS) + 1,
                )
                time.sleep(delay)
            try:
                resp = self._post_once(payload)
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 500:
                    if _is_nan_error(exc):
                        # NaN is deterministic — retrying will not help
                        raise
                    last_exc = exc
                    continue
                logger.error("Embedding service call failed: %s", exc)
                raise
            except requests.RequestException as exc:
                logger.error("Embedding service call failed: %s", exc)
                raise
            break
        else:
            logger.error("Embedding service call failed after retries: %s", last_exc)
            raise last_exc

        body = resp.json()

        if self.provider == "cloud":
            # OpenAI-shape: {"data": [{"embedding": [...], "index": 0}, ...]}
            data = body.get("data")
            if not isinstance(data, list) or not data:
                raise ValueError("Cloud embedding response missing 'data'")
            ordered = sorted(data, key=lambda item: item.get("index", 0))
            return [item["embedding"] for item in ordered]

        embeddings = body.get("embedding")
        if not isinstance(embeddings, list):
            raise ValueError("Embedding service returned an unexpected payload")
        # Normalise a single vector into a list-of-vectors.
        if embeddings and isinstance(embeddings[0], (int, float)):
            embeddings = [embeddings]
        return embeddings

    # ------------------------------------------------------------------ #
    # Text embeddings
    # ------------------------------------------------------------------ #
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        # Empty/whitespace text is a common cause of NaN in Ollama embedding models.
        # Filter them out before the batch call; re-insert [] sentinels afterwards.
        non_empty_mask = [bool(t and t.strip()) for t in texts]
        filtered = [t for t, ok in zip(texts, non_empty_mask) if ok]
        if not filtered:
            return [[] for _ in texts]

        if self.provider == "cloud":
            payload = {"model": self.model_name, "input": filtered}
        else:
            payload = {
                "model": self.model_name,
                "input": {"type": "text", "text": filtered},
                "encoding_format": "float",
            }

        try:
            vectors = self._post(payload)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 500:
                raise
            logger.warning(
                "Batch embedding failed with 500 (%s) — falling back to per-chunk embedding",
                exc.response.text[:120],
            )
            vectors = self._embed_one_by_one(filtered)

        # Restore empty slots for texts that were filtered out
        result: List[List[float]] = []
        vec_iter = iter(vectors)
        for ok in non_empty_mask:
            result.append(next(vec_iter) if ok else [])
        return result

    def _embed_one_by_one(self, texts: List[str]) -> List[List[float]]:
        """Embed one text at a time; return [] for any chunk that produces NaN.

        Only the deterministic NaN 500 is skipped. Any other 500 (OOM, model
        crash) has already been retried by ``_post`` and is re-raised so the
        ingestion fails loudly instead of silently dropping chunks.
        """
        results: List[List[float]] = []
        for text in texts:
            if self.provider == "cloud":
                payload = {"model": self.model_name, "input": text}
            else:
                payload = {
                    "model": self.model_name,
                    "input": {"type": "text", "text": text},
                    "encoding_format": "float",
                }
            try:
                vec = self._post(payload)
                results.append(vec[0] if vec else [])
            except requests.HTTPError as exc:
                if _is_nan_error(exc):
                    logger.warning(
                        "Skipping chunk — NaN embedding (%.80r…)", text[:80]
                    )
                    results.append([])
                else:
                    raise
        return results

    def embed_query(self, text: str) -> List[float]:
        if self.provider == "cloud":
            payload = {"model": self.model_name, "input": text}
        else:
            payload = {
                "model": self.model_name,
                "input": {"type": "text", "text": text},
                "encoding_format": "float",
            }
        return self._post(payload)[0]

    # ------------------------------------------------------------------ #
    # Image helpers (native multimodal embeddings)
    # ------------------------------------------------------------------ #
    def embed_image_base64(self, image_base64: str, mime: str = "image/png") -> List[float]:
        if self.provider == "cloud":
            data_uri = f"data:{mime};base64,{image_base64}"
            payload = {
                "model": self.model_name,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_uri}},
                        ],
                    }
                ],
                "encoding_format": "float",
            }
        else:
            payload = {
                "model": self.model_name,
                "input": {"type": "image_base64", "image_base64": image_base64},
                "encoding_format": "float",
            }
        return self._post(payload)[0]

    def embed_image_url(self, image_url: str) -> List[float]:
        if self.provider == "cloud":
            payload = {
                "model": self.model_name,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": image_url}},
                        ],
                    }
                ],
                "encoding_format": "float",
            }
        else:
            payload = {
                "model": self.model_name,
                "input": {"type": "image_url", "image_url": image_url},
                "encoding_format": "float",
            }
        return self._post(payload)[0]

    # ------------------------------------------------------------------ #
    # Utilities
    # ------------------------------------------------------------------ #
    def embedding_dim(self) -> int:
        """Probe and cache the embedding dimensionality."""
        with self._dim_lock:
            if self._dim is None:
                self._dim = len(self.embed_query("probe"))
            return self._dim
