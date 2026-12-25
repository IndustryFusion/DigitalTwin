# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Ingestion pipeline: PDF -> chunks + captioned/embedded images -> pgvector.

Pipeline stages:

1. Parse the PDF into text/table blocks and image blocks (page renders +
   embedded figures) with page/spatial metadata.
2. Chunk text (token-aware) and insert into pgvector (store-side embedding).
3. For each image: compute a native multimodal embedding, optionally generate a
   German-aware VLM caption, and store both (hybrid) in the same collection.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, List

from common_lib.clients.embedding_client import EmbeddingClient
from common_lib.clients.seaweedfs_client import SeaweedFSClient
from common_lib.clients.vlm_client import VLMClient
from common_lib.documents import Document
from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore, STATUS_PROCESSING
from common_lib.text_splitter import TokenTextSplitter
from .pdf_parser import ParsedDocument, parse_pdf
from .uploads import (
    IngestInputError,
    PathNotAllowedError,
    check_size,
    public_error,
    decode_base64,
    remove_temp_upload,
    resolve_ingest_path,
    sanitize_filename,
    write_temp_upload,
)

logger = get_logger("rag.ingestion")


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


class IngestionPipeline:
    """Orchestrates multimodal ingestion into pgvector."""

    def __init__(
        self,
        store: PgVectorStore | None = None,
        embedding_client: EmbeddingClient | None = None,
        vlm_client: VLMClient | None = None,
        storage_client: SeaweedFSClient | None = None,
    ) -> None:
        self.embedding = embedding_client or EmbeddingClient()
        self.store = store or PgVectorStore(embedding_client=self.embedding)
        self.vlm = vlm_client or VLMClient()
        # Optional: original-file storage (bring-your-own SeaweedFS). Only
        # constructed when explicitly enabled so ingestion keeps working
        # exactly as before (temp file, deleted after parsing) by default.
        self.storage = storage_client or (
            SeaweedFSClient() if settings.ENABLE_SEAWEEDFS else None
        )
        self.splitter = TokenTextSplitter(
            chunk_size=settings.CHUNK_SIZE,
            chunk_overlap=settings.CHUNK_OVERLAP,
            encoding_name="cl100k_base",
        )

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def ingest_pdf_path(self, pdf_path: str | Path) -> Dict[str, Any]:
        pdf_path = Path(pdf_path)
        raw_bytes, content_hash = _read_and_hash(pdf_path)

        storage_ref: str | None = None
        if self.storage is not None:
            try:
                storage_ref = self.storage.upload(content_hash, pdf_path.name, raw_bytes)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "SeaweedFS upload failed for %s, continuing without "
                    "storage_ref: %s",
                    log_safe(pdf_path.name),
                    exc,
                )

        claim = self.store.begin_ingestion(pdf_path.name, content_hash, storage_ref)
        if not claim["claimed"]:
            return _duplicate_response(claim, pdf_path.name)

        try:
            parsed = parse_pdf(pdf_path)
            summary = self._ingest_parsed(parsed, content_hash=content_hash)
        except Exception as exc:  # noqa: BLE001
            self.store.fail_ingestion(content_hash, public_error(exc))
            raise

        summary["status"] = "ingested"
        if storage_ref:
            summary["storage_ref"] = storage_ref
        self.store.complete_ingestion(content_hash, summary)
        return summary

    def ingest_pdf_base64(self, filename: str, pdf_base64: str) -> Dict[str, Any]:
        pdf_path = write_temp_upload(filename, decode_base64(pdf_base64))
        try:
            return self.ingest_pdf_path(pdf_path)
        finally:
            remove_temp_upload(pdf_path)

    # ------------------------------------------------------------------ #
    # Async-friendly: claim slot + return job_id immediately, process later
    # ------------------------------------------------------------------ #
    def begin_ingest_base64(self, filename: str, pdf_base64: str) -> Dict[str, Any]:
        """Validate, write temp file, claim the ingestion slot.

        Returns ``{"claimed": True, "job_id": content_hash, "doc_path": Path}``
        or ``{"claimed": False, "job_id": ..., "status": ..., ...}``.
        """
        filename = sanitize_filename(filename)
        raw_bytes = decode_base64(pdf_base64)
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
            self.embedding.warmup()
            if not self._docling_models_cached():
                self.store.update_progress(content_hash, {"stage": "downloading_models"})
            else:
                self.store.update_progress(content_hash, {"stage": "parsing"})
            parsed = parse_pdf(doc_path)

            n_text = sum(
                len(self.splitter.split_text(b.text))
                for b in parsed.text_blocks
            )
            n_images = len(parsed.image_blocks or [])
            self.store.update_progress(content_hash, {
                "stage": "embedding", "done": 0, "total": n_text + n_images,
            })

            summary = self._ingest_parsed(parsed, content_hash=content_hash, progress_total=n_text + n_images)
            summary["status"] = "ingested"
            self.store.complete_ingestion(content_hash, summary)
        except Exception as exc:  # noqa: BLE001
            self.store.fail_ingestion(content_hash, public_error(exc))
            logger.error("Background ingestion failed for %s: %s", doc_path.name, exc)
        finally:
            remove_temp_upload(doc_path)

    def ingest_pdf_paths(self, pdf_paths: List[str | Path]) -> Dict[str, Any]:
        """Ingest multiple PDFs by path in one call.

        Each file is ingested independently; a failure on one file (including
        a path outside INGEST_ALLOWED_DIR) does not stop the others. Returns a
        per-file breakdown plus an overall count.
        """
        results: List[Dict[str, Any]] = []
        for pdf_path in pdf_paths:
            try:
                summary = self.ingest_pdf_path(resolve_ingest_path(pdf_path))
                results.append(summary)
            except Exception as exc:  # noqa: BLE001
                logger.error("Ingestion failed for %s: %s", log_safe(pdf_path), exc)
                results.append(
                    {"status": "error", "filename": str(pdf_path), "error": public_error(exc)}
                )
        succeeded = sum(
            1 for r in results if r.get("status") in ("ingested", "already_ingested")
        )
        return {
            "total": len(results),
            "succeeded": succeeded,
            "failed": len(results) - succeeded,
            "results": results,
        }

    def ingest_pdf_folder(
        self, folder_path: str | Path, pattern: str = "*.pdf"
    ) -> Dict[str, Any]:
        """Ingest every PDF matching `pattern` inside `folder_path` (recursive).

        ``folder_path`` and every matched file must resolve inside
        INGEST_ALLOWED_DIR; files whose symlinks escape it are skipped.
        """
        folder = resolve_ingest_path(folder_path)
        if not folder.is_dir():
            raise IngestInputError("Not a directory")
        try:
            candidates = sorted(folder.rglob(pattern))
        except (ValueError, NotImplementedError) as exc:
            raise IngestInputError("Invalid glob pattern") from exc
        pdf_paths = []
        for candidate in candidates:
            try:
                pdf_paths.append(resolve_ingest_path(candidate))
            except PathNotAllowedError:
                logger.warning("Skipping %s: resolves outside the allowed directory", log_safe(candidate))
        if not pdf_paths:
            logger.warning("No files matching %s found in %s", log_safe(pattern), log_safe(folder))
        return self.ingest_pdf_paths(pdf_paths)

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #
    def _ingest_parsed(self, parsed: ParsedDocument, content_hash: str | None = None, progress_total: int = 0) -> Dict[str, Any]:
        text_ids = self._ingest_text(parsed, content_hash=content_hash, progress_total=progress_total)
        image_ids = self._ingest_images(parsed, content_hash=content_hash, progress_offset=len(text_ids), progress_total=progress_total)
        summary = {
            "filename": parsed.filename,
            "pages": parsed.num_pages,
            "text_chunks_ingested": len(text_ids),
            "image_records_ingested": len(image_ids),
            "captioning_enabled": settings.ENABLE_VLM_CAPTIONING,
        }
        logger.info("Ingestion complete: %s", summary)
        return summary

    def _report_progress(
        self, content_hash: str | None, done: int, total: int
    ) -> None:
        """Best-effort live progress update — never aborts the ingestion."""
        if not (content_hash and total):
            return
        try:
            self.store.update_progress(
                content_hash, {"stage": "embedding", "done": done, "total": total}
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Progress update failed for %s: %s", content_hash, exc)

    def _ingest_text(self, parsed: ParsedDocument, content_hash: str | None = None, progress_total: int = 0) -> List[str]:
        documents: List[Document] = []
        for block in parsed.text_blocks:
            for piece in self.splitter.split_text(block.text):
                if not piece.strip():
                    continue
                documents.append(
                    Document(
                        page_content=piece,
                        metadata={
                            "filename": parsed.filename,
                            "content_hash": content_hash,
                            "source": parsed.metadata.get("source"),
                            "page": block.page,
                            "modality": "text",
                            "content_type": block.kind,
                            "bbox": block.bbox,
                        },
                    )
                )

        def _on_progress(done: int) -> None:
            self._report_progress(content_hash, done, progress_total)

        return self.store.add_text_documents(documents, on_progress=_on_progress)

    def _ingest_images(
        self,
        parsed: ParsedDocument,
        content_hash: str | None = None,
        progress_offset: int = 0,
        progress_total: int = 0,
    ) -> List[str]:
        if not parsed.image_blocks:
            return []

        texts: List[str] = []
        embeddings: List[List[float]] = []
        metadatas: List[Dict[str, Any]] = []
        caption_only_ids: List[str] = []

        embed_images_supported = getattr(self.embedding, "supports_images", True)
        if not embed_images_supported:
            logger.info(
                "Embedding provider does not support image inputs "
                "(provider=%s); images will be indexed via VLM caption text "
                "only (no native image vector).",
                getattr(self.embedding, "provider", "?"),
            )

        for img_idx, block in enumerate(parsed.image_blocks):
            vector: List[float] | None = None
            if embed_images_supported:
                # 1) native multimodal image embedding
                try:
                    vector = self.embedding.embed_image_base64(
                        block.image_base64, mime=block.mime
                    )
                except Exception as exc:
                    logger.warning(
                        "Skipping native image embedding on page %d: %s",
                        block.page,
                        exc,
                    )
                    vector = None

            # 2) optional German-aware VLM caption (hybrid)
            caption = ""
            if settings.ENABLE_VLM_CAPTIONING:
                try:
                    caption = self.vlm.caption_image(block.image_base64, mime=block.mime)
                except Exception as exc:
                    logger.warning(
                        "Captioning failed on page %d: %s", block.page, exc
                    )

            base_metadata = {
                "filename": parsed.filename,
                "content_hash": content_hash,
                "source": parsed.metadata.get("source"),
                "page": block.page,
                "pages": block.pages,
                "content_type": block.kind,
                "bbox": block.bbox,
                "caption": caption,
            }

            if vector is not None:
                surrogate = caption or f"[{block.kind} on page {block.page}]"
                metadata = dict(
                    base_metadata,
                    modality="image",
                    # Payload kept so the retrieval stage can feed the actual
                    # image back into the VLM for grounded answering.
                    image_base64=block.image_base64,
                    image_mime=block.mime,
                )
                texts.append(surrogate)
                embeddings.append(vector)
                metadatas.append(metadata)
            elif not caption:
                # No native vector and no caption: nothing text-searchable to
                # index for this image; it is skipped rather than silently
                # stored as an unretrievable row.
                logger.warning(
                    "Dropping image on page %d: no embedding and no caption "
                    "available",
                    block.page,
                )
                continue

            # 3) if we have a caption, also index it as a text vector so pure
            #    text queries match the described content directly (hybrid),
            #    and so image-embedding-unsupported providers (e.g. IONOS)
            #    still get the image indexed via its caption alone.
            if settings.ENABLE_VLM_CAPTIONING and caption:
                caption_meta = dict(
                    base_metadata,
                    modality="image_caption",
                    image_mime=block.mime,
                    # Keep the image payload even on the caption-only path so
                    # grounded answering can still show the actual image when
                    # no native image vector exists.
                    image_base64=block.image_base64 if vector is None else None,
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
