# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Application settings loaded from environment variables / .env.

All external dependencies (embedding service, VLM service, reranker service and
the pgvector database) are configured here so the tool stays deployment
agnostic. Defaults assume the sibling microservices are reachable by their
docker-compose service names on the shared network.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class VlmProviderConfig:
    """Resolved connection config for the active VLM provider."""

    provider: str         # technical slot: "local" | "cloud"
    provider_name: str    # human-readable label shown in health UI, e.g. "ollama"
    endpoint: str
    model_name: str
    api_key: Optional[str] = None

    def auth_headers(self) -> Dict[str, str]:
        """Return Authorization header when an API key is configured."""
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}


@dataclass(frozen=True)
class EmbeddingProviderConfig:
    """Resolved connection config for the active embedding provider."""

    provider: str         # technical slot: "local" | "cloud"
    provider_name: str    # human-readable label shown in health UI, e.g. "ollama"
    endpoint: str
    model_name: str
    api_key: Optional[str] = None
    supports_images: bool = True


@dataclass(frozen=True)
class RerankerProviderConfig:
    """Resolved connection config for the active reranker provider."""

    provider: str         # technical slot: "local" | "cloud"
    provider_name: str    # human-readable label shown in health UI, e.g. "ollama"
    endpoint: str
    model_name: str
    api_key: Optional[str] = None


class Settings(BaseSettings):
    """Central configuration object for the multimodal RAG tool."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ------------------------------------------------------------------ #
    # REST server transport
    # ------------------------------------------------------------------ #
    # All interfaces is required inside a container; exposure is limited by
    # NetworkPolicies (k8s) or loopback-only port publishing (compose).
    HOST: str = "0.0.0.0"  # nosec B104
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    # ------------------------------------------------------------------ #
    # API authentication
    #
    # Every route except /health and /ready requires a key, sent as ``X-API-Key: <key>``
    # or ``Authorization: Bearer <key>``. API_KEY grants full access;
    # API_READ_KEY (optional) can query but not ingest, update or delete.
    # With no key configured all requests are rejected, unless AUTH_DISABLED
    # is set explicitly (network isolation is then the only guard).
    # ------------------------------------------------------------------ #
    API_KEY: Optional[str] = None
    API_READ_KEY: Optional[str] = None
    AUTH_DISABLED: bool = False
    # Serve /docs, /redoc and /openapi.json (unauthenticated). For local dev.
    ENABLE_API_DOCS: bool = False
    # POST/PATCH/DELETE requests per minute, per process. 0 disables the limit.
    RATE_LIMIT_PER_MINUTE: int = 120

    # ------------------------------------------------------------------ #
    # Server-side path ingestion (/ingest/path, /ingest/paths,
    # /ingest/folder, /structured/ingest/path)
    #
    # Only files that resolve (symlinks followed) inside this directory may
    # be ingested by path. Empty (the default) disables path ingestion
    # entirely; use the base64 upload endpoints instead.
    # ------------------------------------------------------------------ #
    INGEST_ALLOWED_DIR: str = ""

    # ------------------------------------------------------------------ #
    # Multimodal embedding endpoint (bring-your-own).
    #
    # Provider is selected with EMBEDDING_PROVIDER:
    #   * "local" (default) -> a self-hosted multimodal (text+image) embedding
    #     server. Contract: POST {model, input:{type:text|image_base64|
    #     image_url,...}} -> {embedding: [...] | [[...]]}
    #   * "cloud" -> hosted cloud LLM API /v1/embeddings (e.g. Qwen3-VL-
    #     Embedding-8B). Text-only input: POST {model, input: str|[str,...]}
    #     -> {data:[{embedding,index}]}. Image (or text+image) input uses a
    #     chat-style payload instead: POST {model, messages:[{role:"user",
    #     content:[{type:"image_url", image_url:{url:...}}, ...]}],
    #     encoding_format:"float"} -> same {data:[...]} response shape.
    # ------------------------------------------------------------------ #
    EMBEDDING_PROVIDER: str = "local"
    # Human-readable label for the health dashboard (e.g. "ollama", "ionos-cloud").
    # Defaults to EMBEDDING_PROVIDER if not set.
    EMBEDDING_PROVIDER_NAME: str = ""

    EMBEDDING_ENDPOINT: str = "https://your-embedding-host/embeddings"
    EMBEDDING_MODEL_NAME: str = "qwen3-vl-embedding"
    EMBEDDING_API_KEY: Optional[str] = None  # optional bearer for hosted

    CLOUD_EMBEDDING_ENDPOINT: str = "https://openai.inference.de-txl.ionos.com/v1/embeddings"
    CLOUD_EMBEDDING_MODEL_NAME: str = "Qwen/Qwen3-VL-Embedding-8B"
    CLOUD_EMBEDDING_API_KEY: Optional[str] = None

    # ------------------------------------------------------------------ #
    # VLM service (Qwen3-VL) - OpenAI compatible /v1/chat/completions
    # Used for German captioning during ingest and final answer generation.
    #
    # A provider is selected with VLM_PROVIDER and each provider keeps its own
    # env block so backends can be swapped without touching code:
    #   * "local" -> your own self-hosted VLM endpoint (bring-your-own)
    #   * "cloud" -> hosted cloud LLM API (OpenAI-compatible, API key)
    # ------------------------------------------------------------------ #
    VLM_PROVIDER: str = "local"
    # Human-readable label for the health dashboard (e.g. "ollama", "ionos-cloud").
    # Defaults to VLM_PROVIDER if not set.
    VLM_PROVIDER_NAME: str = ""
    VLM_MAX_TOKENS: int = 1024
    VLM_TEMPERATURE: float = 0.1
    # Sent as the OpenAI API's `reasoning_effort` when set. A reasoning ("thinking") model, such as gemma4 on
    # Ollama, otherwise spends the token budget on its reasoning and answers with empty text: no caption, no
    # document description. "none" turns the reasoning off on Ollama; empty sends nothing (other providers).
    VLM_REASONING_EFFORT: str = ""

    # Local / self-hosted VLM (bring-your-own)
    VLM_ENDPOINT: str = "https://your-vlm-host/v1/chat/completions"
    VLM_MODEL_NAME: str = "Qwen/Qwen3-VL"
    VLM_API_KEY: Optional[str] = None  # optional bearer for a secured self-host

    # Cloud LLM API VLM - separate, self-contained config block
    CLOUD_VLM_ENDPOINT: str = (
        "https://openai.inference.de-txl.ionos.com/v1/chat/completions"
    )
    CLOUD_VLM_MODEL_NAME: str = ""
    CLOUD_VLM_API_KEY: Optional[str] = None

    # ------------------------------------------------------------------ #
    # Reranker endpoint (bring-your-own: self-hosted or cloud). Optional
    # stage — disable with ENABLE_RERANKER=false.
    #
    # Provider is selected with RERANKER_PROVIDER:
    #   * "local" (default) -> self-hosted reranker server.
    #   * "cloud" -> hosted cloud LLM API /rerank endpoint.
    # Both speak the same request/response contract, already handled
    # generically by RerankerClient:
    #   POST {model, query, documents/texts, top_n?}
    #   -> {results:[{index, relevance_score}]} (TEI-style [{index,score}]
    #      also accepted).
    # ------------------------------------------------------------------ #
    RERANKER_PROVIDER: str = "local"
    # Human-readable label for the health dashboard (e.g. "ollama", "ionos-cloud").
    # Defaults to RERANKER_PROVIDER if not set.
    RERANKER_PROVIDER_NAME: str = ""
    ENABLE_RERANKER: bool = True

    RERANKER_ENDPOINT: str = "https://your-reranker-host/rerank"
    RERANKER_MODEL_NAME: str = "qwen3-vl-reranker"
    RERANKER_API_KEY: Optional[str] = None  # optional bearer for hosted

    CLOUD_RERANKER_ENDPOINT: str = "https://openai.inference.de-txl.ionos.com/v1/rerank"
    CLOUD_RERANKER_MODEL_NAME: str = "Qwen/Qwen3-VL-Reranker-8B"
    CLOUD_RERANKER_API_KEY: Optional[str] = None

    # ------------------------------------------------------------------ #
    # pgvector database
    # ------------------------------------------------------------------ #
    # postgresql://user:pass@host:5432/db[?sslmode=...&sslrootcert=...]
    # sslmode: require (default), verify-ca, verify-full or disable.
    PG_CONNECTION_STRING: str = ""
    # Connections kept per process; further callers wait up to the timeout.
    PG_POOL_SIZE: int = 10
    PG_POOL_TIMEOUT_SECONDS: float = 30.0
    # Create/upgrade tables on first use. Off for retrieval-service, so it can
    # run with a read-only database role.
    PG_MANAGE_SCHEMA: bool = True
    INDEX_NAME: str = "multimodal_rag"

    # ------------------------------------------------------------------ #
    # Ingestion behaviour
    # ------------------------------------------------------------------ #
    CHUNK_SIZE: int = 1024
    CHUNK_OVERLAP: int = 128
    BATCH_SIZE: int = 16
    # Render each PDF page to an image and embed it (captures diagrams,
    # arrows, boxes and spatial layout that text extraction misses). Off by
    # default: this renders and captions a screenshot of every single page
    # regardless of whether it actually contains a diagram/figure, inflating
    # storage and VLM-captioning time/cost. ENABLE_EMBEDDED_IMAGES (below)
    # already extracts real embedded figures individually — enable this only
    # if you specifically need whole-page context (e.g. dense schematics
    # where layout/whitespace itself is meaningful, not just discrete figures).
    ENABLE_PAGE_IMAGES: bool = False
    PAGE_IMAGE_DPI: int = 150
    # Extract embedded raster figures individually.
    ENABLE_EMBEDDED_IMAGES: bool = True
    MIN_IMAGE_WIDTH: int = 64
    MIN_IMAGE_HEIGHT: int = 64
    # Use the VLM to caption each figure/table (German-aware) and embed the
    # caption text alongside the native image embedding (hybrid retrieval).
    ENABLE_VLM_CAPTIONING: bool = True
    CAPTION_PROMPT: str = (
        "Beschreibe dieses technische Bild aus einer Industriemaschinen-"
        "Dokumentation (z. B. Plasmaschneider, Wasserstrahlschneider) "
        "detailliert auf Deutsch. Lies allen sichtbaren Text, Beschriftungen "
        "und Nummerierungen vor. Erkläre Pfeile, Kästen, Markierungen sowie die "
        "räumliche Anordnung und Beziehungen der Bauteile. Nenne sichtbare "
        "Maße, Warnhinweise und Bedienschritte."
    )
    # Limits on untrusted input. Files above these are rejected, not truncated.
    MAX_UPLOAD_BYTES: int = 100 * 1024 * 1024
    # Total uncompressed size of a DOCX/PPTX (zip bomb guard).
    MAX_UNPACKED_BYTES: int = 1024 * 1024 * 1024
    MAX_DOCUMENT_PAGES: int = 2000
    # Pillow raises above twice this size (decompression bomb guard).
    MAX_IMAGE_PIXELS: int = 89_478_485
    # Local working directory for temporary PDF / image artifacts. Each upload
    # gets its own mkdtemp (0700) dir below it, so the predictable base path is
    # not a symlink/race risk; in k8s /tmp is a pod-private emptyDir.
    LOCAL_STORE_PREFIX: str = "/tmp/multimodal-rag-tool"  # nosec B108

    # ------------------------------------------------------------------ #
    # Original-file storage (bring-your-own SeaweedFS, optional).
    #
    # When enabled, the original uploaded file bytes (PDF/DOCX/...) are
    # stored content-addressed (keyed by the same SHA-256 hash used for
    # duplicate-ingestion detection) in SeaweedFS via its Filer HTTP API, so
    # the source document can be re-downloaded, audited or reprocessed
    # later. The pgvector-side ``document_ingestions`` row keeps a
    # ``storage_ref`` pointer to it.
    #
    # Disabled by default: ingestion behaves exactly as before (base64
    # uploads are written to a local temp file, parsed, then deleted).
    # ------------------------------------------------------------------ #
    ENABLE_SEAWEEDFS: bool = False
    SEAWEEDFS_FILER_URL: str = "http://seaweedfs:8888"
    SEAWEEDFS_BASE_PATH: str = "/rag-ingestion"

    # ------------------------------------------------------------------ #
    # Structured ingestion (RECOMMENDED DEFAULT for image/table-heavy
    # documents such as operational manuals — kept side-by-side with the
    # original page-text pipeline, not a replacement for it). Converts
    # PDF / DOCX / Markdown to *structured markdown* (headings, tables and
    # images kept intact) and chunks by section / subsection (heading-path
    # aware) instead of by raw page text blocks. Prefer the
    # `/structured/ingest/*` + `/structured/answer`/`/structured/retrieve`
    # endpoints (or the `*_doc_structured` MCP tools) over the default
    # `/ingest/*` + `/answer`/`/retrieve` ones when accuracy on tables and
    # figures matters most — see "Smoke test: base vs structured pipeline"
    # in `rag-tool-microservice/docs/kubernetes.md` for measured results.
    #
    # It writes into its OWN pgvector collection (STRUCTURED_INDEX_NAME) so the
    # two indexes never mix and can be compared side by side. Everything here
    # can be removed by deleting the ``structured_*`` modules without
    # touching the default pipeline.
    # ------------------------------------------------------------------ #
    ENABLE_STRUCTURED_PIPELINE: bool = True
    # Separate collection so structured and default indexes stay isolated.
    STRUCTURED_INDEX_NAME: str = "multimodal_rag_structured"
    # Document -> structured-markdown converter for PDF/DOCX/PPTX/HTML:
    # IBM Docling (MIT licensed) — strong layout + table + image fidelity,
    # page numbers via provenance. It's a core (required) dependency, not an
    # optional install group. Markdown (.md/.markdown) input never needs a
    # converter (read directly).
    STRUCTURED_CONVERTER: str = "docling"
    # Section-aware chunking: a section's text is token-split only *within* the
    # section (overlap never crosses a heading boundary). Tables and images are
    # emitted as their own chunks carrying the current heading path.
    STRUCTURED_CHUNK_SIZE: int = 1024
    STRUCTURED_CHUNK_OVERLAP: int = 128
    # Treat lines like "4.3 Nozzle Replacement" / "4.3.1 ..." as headings even
    # when the converter did not tag them as such (numbering-based fallback).
    STRUCTURED_DETECT_NUMBERED_HEADINGS: bool = True
    # Extract and index figures/tables-as-images from structured docs too.
    STRUCTURED_ENABLE_IMAGES: bool = True
    # Run docling's built-in OCR pass over every page (rapidocr/easyocr).
    # Complementary to VLM captioning (ENABLE_VLM_CAPTIONING above), not a
    # substitute: VLM gives a semantic description of an image, OCR
    # transcribes exact embedded text (part numbers, dimensions, callout
    # labels) baked into scanned/rasterized diagrams and tables — text a
    # VLM can mis-transcribe. Enable if your PDFs contain such spatial
    # diagrams/annotated schematics/scanned tables; leave off (default) for
    # born-digital text-layer PDFs to save CPU per page. NOTE: RapidOCR
    # tries to write its detection model into the (read-only, non-root)
    # site-packages dir on first use — if you enable this, either run the
    # container as a user with write access there, or pre-bake/mount the
    # RapidOCR model cache, or it will fail with PermissionError.
    STRUCTURED_ENABLE_OCR: bool = False

    # ------------------------------------------------------------------ #
    # Retrieval behaviour
    # ------------------------------------------------------------------ #
    RETRIEVAL_TOP_K: int = 20
    RERANK_TOP_N: int = 5
    # Upper bound for caller-supplied top_k/top_n (requests above it get 422).
    RETRIEVAL_MAX_TOP_K: int = 200
    RETRIEVAL_MAX_QUERY_CHARS: int = 8000
    ANSWER_MAX_IMAGES: int = 4

    # ------------------------------------------------------------------ #
    # HTTP behaviour
    # ------------------------------------------------------------------ #
    REQUEST_TIMEOUT_SECONDS: float = 120.0
    http_proxy: str | None = None
    https_proxy: str | None = None
    no_proxy: str | None = None

    # ------------------------------------------------------------------ #
    # Provider resolution
    # ------------------------------------------------------------------ #
    def resolve_vlm(self) -> VlmProviderConfig:
        """Return the active VLM provider config based on ``VLM_PROVIDER``."""
        provider = (self.VLM_PROVIDER or "local").strip().lower()
        name = (self.VLM_PROVIDER_NAME or provider).strip()
        if provider == "cloud":
            return VlmProviderConfig(
                provider="cloud",
                provider_name=name,
                endpoint=self.CLOUD_VLM_ENDPOINT,
                model_name=self.CLOUD_VLM_MODEL_NAME,
                api_key=self.CLOUD_VLM_API_KEY,
            )
        return VlmProviderConfig(
            provider="local",
            provider_name=name,
            endpoint=self.VLM_ENDPOINT,
            model_name=self.VLM_MODEL_NAME,
            api_key=self.VLM_API_KEY,
        )

    def resolve_embedding(self) -> EmbeddingProviderConfig:
        """Return the active embedding provider config based on ``EMBEDDING_PROVIDER``."""
        provider = (self.EMBEDDING_PROVIDER or "local").strip().lower()
        name = (self.EMBEDDING_PROVIDER_NAME or provider).strip()
        if provider == "cloud":
            return EmbeddingProviderConfig(
                provider="cloud",
                provider_name=name,
                endpoint=self.CLOUD_EMBEDDING_ENDPOINT,
                model_name=self.CLOUD_EMBEDDING_MODEL_NAME,
                api_key=self.CLOUD_EMBEDDING_API_KEY,
                supports_images=True,
            )
        return EmbeddingProviderConfig(
            provider="local",
            provider_name=name,
            endpoint=self.EMBEDDING_ENDPOINT,
            model_name=self.EMBEDDING_MODEL_NAME,
            api_key=self.EMBEDDING_API_KEY,
            supports_images=True,
        )

    def resolve_reranker(self) -> RerankerProviderConfig:
        """Return the active reranker provider config based on ``RERANKER_PROVIDER``."""
        provider = (self.RERANKER_PROVIDER or "local").strip().lower()
        name = (self.RERANKER_PROVIDER_NAME or provider).strip()
        if provider == "cloud":
            return RerankerProviderConfig(
                provider="cloud",
                provider_name=name,
                endpoint=self.CLOUD_RERANKER_ENDPOINT,
                model_name=self.CLOUD_RERANKER_MODEL_NAME,
                api_key=self.CLOUD_RERANKER_API_KEY,
            )
        return RerankerProviderConfig(
            provider="local",
            provider_name=name,
            endpoint=self.RERANKER_ENDPOINT,
            model_name=self.RERANKER_MODEL_NAME,
            api_key=self.RERANKER_API_KEY,
        )


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()


settings = get_settings()
