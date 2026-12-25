# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured ingestion pipeline (RECOMMENDED DEFAULT for image/table-heavy documents).

Parallel to :class:`~src.ingestion.pipeline.IngestionPipeline`, but:

* accepts **PDF, DOCX and Markdown** (via :func:`parse_document`),
* converts to structured markdown and chunks **by section / subsection**
  (heading-path aware) via :class:`StructuralChunker`,
* attaches ``heading_path`` / ``section`` metadata to every chunk, and
* writes into a **separate pgvector collection**
  (``settings.STRUCTURED_INDEX_NAME``) so it never mixes with the default
  pipeline's index and the two can be compared head to head.

Image handling (native multimodal embedding + optional German-aware VLM
caption + hybrid caption-text index) mirrors the default pipeline, so the only
deliberate differences are the parser and the chunking strategy.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from common_lib.clients.embedding_client import EmbeddingClient
from common_lib.clients.seaweedfs_client import SeaweedFSClient
from common_lib.clients.vlm_client import VLMClient
from common_lib.documents import Document
from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore, STATUS_PROCESSING
from common_lib.text_utils import heading_path_str
from .structural_chunker import ChunkedDocument, StructuralChunker
from .structured_parser import parse_document
from .uploads import (
    IngestInputError,
    check_size,
    decode_base64,
    public_error,
    remove_temp_upload,
    sanitize_filename,
    write_temp_upload,
)

logger = get_logger("rag.structured-ingestion")

# Formats accepted by the structured pipeline (superset of the default one).
SUPPORTED_SUFFIXES = {
    ".pdf",
    ".docx",
    ".pptx",
    ".html",
    ".htm",
    ".md",
    ".markdown",
    ".mdown",
    ".mkd",
}


def _check_suffix(filename: str) -> None:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise IngestInputError(
            f"Unsupported file type '{suffix}'. Supported: "
            f"{sorted(SUPPORTED_SUFFIXES)}"
        )


def _read_and_hash(path: Path) -> tuple[bytes, str]:
    """Read a file fully and SHA-256 hash it in one pass.

    The hash both detects duplicate ingests (see
    ``PgVectorStore.begin_ingestion``) and content-addresses the optional
    SeaweedFS upload, so identical bytes are only ever hashed/stored once.
    """
    check_size(path.stat().st_size)
    data = path.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def _duplicate_response(claim: Dict[str, Any], filename: str) -> Dict[str, Any]:
    """Build the short-circuit response for a document that is already being
    ingested (or already finished ingesting), instead of re-processing it."""
    existing_filename = claim.get("filename") or filename
    response: Dict[str, Any] = {"filename": existing_filename}
    if claim.get("storage_ref"):
        response["storage_ref"] = claim["storage_ref"]
    if claim.get("status") == STATUS_PROCESSING:
        response.update(
            {
                "status": "in_progress",
                "message": (
                    f"Ingestion for '{existing_filename}' is already in progress. "
                    "Please wait for it to complete before retrying."
                ),
            }
        )
    else:
        response.update(
            {
                "status": "already_ingested",
                "message": f"'{existing_filename}' has already been ingested.",
                "summary": claim.get("summary"),
            }
        )
    return response


class StructuredIngestionPipeline:
    """Section-aware multimodal ingestion into a dedicated pgvector collection."""

    # Docling-extracted captions shorter than this are considered labels, not
    # descriptions. The VLM is called to produce a richer caption instead.
    _MIN_CAPTION_CHARS: int = 40

    def __init__(
        self,
        store: PgVectorStore | None = None,
        embedding_client: EmbeddingClient | None = None,
        vlm_client: VLMClient | None = None,
        storage_client: SeaweedFSClient | None = None,
    ) -> None:
        self.embedding = embedding_client or EmbeddingClient()
        # Dedicated collection keeps structured vectors isolated from default.
        self.store = store or PgVectorStore(
            embedding_client=self.embedding,
            collection_name=settings.STRUCTURED_INDEX_NAME,
        )
        self.vlm = vlm_client or VLMClient()
        self.chunker = StructuralChunker()
        self._since: Dict[str, str] = {}  # when each running ingestion's stage began
        # Optional: original-file storage (bring-your-own SeaweedFS). Only
        # constructed when explicitly enabled so ingestion keeps working
        # exactly as before (temp file, deleted after parsing) by default.
        self.storage = storage_client or (
            SeaweedFSClient() if settings.ENABLE_SEAWEEDFS else None
        )

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def ingest_path(self, doc_path: str | Path) -> Dict[str, Any]:
        doc_path = Path(doc_path)
        raw_bytes, content_hash = _read_and_hash(doc_path)

        storage_ref: str | None = None
        if self.storage is not None:
            try:
                storage_ref = self.storage.upload(content_hash, doc_path.name, raw_bytes)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "SeaweedFS upload failed for %s, continuing without "
                    "storage_ref: %s",
                    log_safe(doc_path.name),
                    exc,
                )

        claim = self.store.begin_ingestion(doc_path.name, content_hash, storage_ref)
        if not claim["claimed"]:
            return _duplicate_response(claim, doc_path.name)

        try:
            parsed = parse_document(doc_path)
            chunked = self.chunker.chunk(parsed)
            summary = self._ingest_chunked(
                chunked,
                source=parsed.metadata.get("source"),
                converter=parsed.converter,
                content_hash=content_hash,
            )
        except Exception as exc:  # noqa: BLE001
            self.store.fail_ingestion(content_hash, public_error(exc))
            raise

        summary["status"] = "ingested"
        if storage_ref:
            summary["storage_ref"] = storage_ref
        self.store.complete_ingestion(content_hash, summary)
        return summary

    def ingest_base64(self, filename: str, file_base64: str) -> Dict[str, Any]:
        _check_suffix(filename)
        doc_path = write_temp_upload(filename, decode_base64(file_base64))
        try:
            return self.ingest_path(doc_path)
        finally:
            remove_temp_upload(doc_path)

    # ------------------------------------------------------------------ #
    # Async-friendly: claim slot + return job_id immediately, process later
    # ------------------------------------------------------------------ #
    def begin_ingest_base64(self, filename: str, file_base64: str) -> Dict[str, Any]:
        """Validate, write temp file, claim the ingestion slot.

        Returns ``{"claimed": True, "job_id": content_hash, "doc_path": Path}``
        so the caller can launch :meth:`run_ingestion` as a background task,
        or ``{"claimed": False, "job_id": ..., "status": ..., ...}`` when the
        document is already ingested / in progress.
        """
        filename = sanitize_filename(filename)
        _check_suffix(filename)
        raw_bytes = decode_base64(file_base64)
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        storage_ref: str | None = None
        if self.storage is not None:
            try:
                storage_ref = self.storage.upload(content_hash, filename, raw_bytes)
            except Exception as exc:  # noqa: BLE001
                logger.warning("SeaweedFS upload failed for %s: %s", log_safe(filename), exc)

        claim = self.store.begin_ingestion(filename, content_hash, storage_ref)
        if not claim["claimed"]:
            return {"claimed": False, "job_id": content_hash, **claim}

        doc_path = write_temp_upload(filename, raw_bytes)
        return {"claimed": True, "job_id": content_hash, "doc_path": doc_path}

    @staticmethod
    def _docling_models_cached() -> bool:
        hf_hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
        return (
            (hf_hub / "models--docling-project--docling-models").exists()
            and (hf_hub / "models--docling-project--docling-layout-heron").exists()
        )

    def run_ingestion(self, doc_path: Path, content_hash: str) -> None:
        """Process an already-claimed ingestion slot (intended for background tasks)."""
        try:
            # Keep the embedding model warm before the long docling parse so
            # Ollama doesn't evict it from memory (default keep-alive is 5 min).
            self.embedding.warmup()
            if not self._docling_models_cached():
                self._stage(content_hash, "downloading_models")
            else:
                self._stage(content_hash, "parsing")
            parsed = parse_document(doc_path)

            self._stage(content_hash, "chunking")
            chunked = self.chunker.chunk(parsed)

            n_text = len(chunked.text_chunks)
            n_images = len(chunked.images or [])
            self._stage(content_hash, "embedding", done=0, total=n_text + n_images)

            summary = self._ingest_chunked(
                chunked,
                source=parsed.metadata.get("source"),
                converter=parsed.converter,
                content_hash=content_hash,
                progress_total=n_text + n_images,
            )
            summary["status"] = "ingested"
            self.store.complete_ingestion(content_hash, summary)
        except Exception as exc:  # noqa: BLE001
            self.store.fail_ingestion(content_hash, public_error(exc))
            logger.error("Background ingestion failed for %s: %s", doc_path.name, exc)
        finally:
            self._since.pop(content_hash, None)
            remove_temp_upload(doc_path)

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #
    def _ingest_chunked(
        self,
        chunked: ChunkedDocument,
        source: str | None,
        converter: str,
        content_hash: str | None = None,
        progress_total: int = 0,
    ) -> Dict[str, Any]:
        text_ids = self._ingest_text(chunked, source, content_hash=content_hash, progress_total=progress_total)
        image_ids = self._ingest_images(chunked, source, content_hash=content_hash, progress_offset=len(text_ids), progress_total=progress_total)

        # Generate a short document description from the first text chunks so
        # the retrieval agent can select only relevant documents per machine.
        description: str = ""
        if chunked.text_chunks:
            self._stage(content_hash, "describing")
            seed_text = "\n\n".join(c.text for c in chunked.text_chunks[:5])
            try:
                description = self.vlm.summarize_document(seed_text)
            except Exception as exc:
                logger.warning("Document summarization failed: %s", exc)

        summary = {
            "filename": chunked.filename,
            "pages": chunked.num_pages,
            "converter": converter,
            "collection": self.store.collection_name,
            "text_chunks_ingested": len(text_ids),
            "image_records_ingested": len(image_ids),
            "sections": len(
                {tuple(c.heading_path) for c in chunked.text_chunks}
            ),
            "captioning_enabled": settings.ENABLE_VLM_CAPTIONING,
            "pipeline": "structured",
            "description": description,
        }
        logger.info("Structured ingestion complete: %s", summary)
        return summary

    def _report_progress(
        self, content_hash: str | None, done: int, total: int
    ) -> None:
        """Best-effort live progress update — never aborts the ingestion."""
        if not (content_hash and total):
            return
        try:
            self.store.update_progress(
                content_hash,
                {"stage": "embedding", "done": done, "total": total, "since": self._since.get(content_hash)},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Progress update failed for %s: %s", content_hash, exc)

    def _stage(self, content_hash: str | None, stage: str, **extra: Any) -> None:
        """Records the stage an ingestion is in, with when it began, so a client can show what is going on
        during the long steps that have no count (parsing a large PDF takes minutes). Best effort."""
        if not content_hash:
            return
        since = datetime.now(timezone.utc).isoformat()
        self._since[content_hash] = since
        try:
            self.store.update_progress(content_hash, {"stage": stage, "since": since, **extra})
        except Exception as exc:  # noqa: BLE001
            logger.debug("Progress update failed for %s: %s", content_hash, exc)

    def _ingest_text(
        self,
        chunked: ChunkedDocument,
        source: str | None,
        content_hash: str | None = None,
        progress_total: int = 0,
    ) -> List[str]:
        documents: List[Document] = []
        for chunk in chunked.text_chunks:
            documents.append(
                Document(
                    page_content=chunk.text,
                    metadata={
                        "filename": chunked.filename,
                        "content_hash": content_hash,
                        "source": source,
                        "page": chunk.page,
                        "modality": "text",
                        "content_type": chunk.content_type,
                        "heading_path": chunk.heading_path,
                        "section": chunk.section,
                        "breadcrumb": heading_path_str(chunk.heading_path),
                        "pipeline": "structured",
                    },
                )
            )

        def _on_progress(done: int) -> None:
            self._report_progress(content_hash, done, progress_total)

        return self.store.add_text_documents(documents, on_progress=_on_progress)

    def _ingest_images(
        self,
        chunked: ChunkedDocument,
        source: str | None,
        content_hash: str | None = None,
        progress_offset: int = 0,
        progress_total: int = 0,
    ) -> List[str]:
        if not chunked.images or not settings.STRUCTURED_ENABLE_IMAGES:
            return []

        texts: List[str] = []
        embeddings: List[List[float]] = []
        metadatas: List[Dict[str, Any]] = []
        caption_only_ids: List[str] = []

        embed_images_supported = getattr(self.embedding, "supports_images", True)

        for img_idx, img in enumerate(chunked.images):
            vector: List[float] | None = None
            if embed_images_supported:
                try:
                    vector = self.embedding.embed_image_base64(
                        img.image_base64, mime=img.mime
                    )
                except Exception as exc:
                    logger.warning("Skipping native image embedding: %s", exc)
                    vector = None

            caption = img.caption
            short_caption = caption and len(caption) < self._MIN_CAPTION_CHARS
            if settings.ENABLE_VLM_CAPTIONING and (not caption or short_caption):
                try:
                    vlm_caption = self.vlm.caption_image(img.image_base64, mime=img.mime)
                    if vlm_caption:
                        caption = vlm_caption
                except Exception as exc:
                    logger.warning("Captioning failed: %s", exc)
                    # keep the short Docling caption as fallback if VLM fails

            base_metadata = {
                "filename": chunked.filename,
                "content_hash": content_hash,
                "source": source,
                "page": img.page,
                "content_type": "figure",
                "heading_path": img.heading_path,
                "section": img.section,
                "breadcrumb": heading_path_str(img.heading_path),
                "caption": caption,
                "pipeline": "structured",
            }

            if vector is not None:
                surrogate = caption or f"[figure in {heading_path_str(img.heading_path)}]"
                texts.append(surrogate)
                embeddings.append(vector)
                metadatas.append(
                    dict(
                        base_metadata,
                        modality="image",
                        image_base64=img.image_base64,
                        image_mime=img.mime,
                    )
                )
            elif not caption:
                logger.warning("Dropping image (no embedding and no caption)")
                continue

            if settings.ENABLE_VLM_CAPTIONING and caption:
                caption_meta = dict(
                    base_metadata,
                    modality="image_caption",
                    image_mime=img.mime,
                    image_base64=img.image_base64 if vector is None else None,
                )
                try:
                    ids = self.store.add_text_documents(
                        [Document(page_content=caption, metadata=caption_meta)]
                    )
                    caption_only_ids.extend(ids)
                except Exception as exc:
                    logger.warning("Caption text index failed: %s", exc)

            self._report_progress(
                content_hash, progress_offset + img_idx + 1, progress_total
            )

        image_ids = self.store.add_image_records(texts, embeddings, metadatas)
        return image_ids + caption_only_ids
