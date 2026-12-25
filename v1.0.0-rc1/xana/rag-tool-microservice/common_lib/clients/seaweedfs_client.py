# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Client for SeaweedFS — bring-your-own object storage for original files.

Talks to a SeaweedFS Filer's plain HTTP API (multipart-form upload / GET /
DELETE) so ingested source documents (PDF/DOCX/Markdown/...) can be kept for
audit, re-download or reprocessing, instead of being discarded right after
parsing (the previous behaviour: a local temp file, deleted once the
pipeline finishes with it).

Storage is content-addressed: a file is written to
``{SEAWEEDFS_BASE_PATH}/{content_hash}{suffix}``, the same SHA-256 hash the
ingestion pipeline already computes for duplicate-ingestion detection
(see ``common_lib.store.pgvector_store.PgVectorStore.begin_ingestion``).
Re-uploading identical bytes is therefore an idempotent overwrite of the same
key rather than a new blob — SeaweedFS-side storage dedup falls out of this
for free.

This client is entirely optional: it is only constructed/used when
``settings.ENABLE_SEAWEEDFS`` is true. Ingestion pipelines work exactly as
before if it stays disabled.
"""

from __future__ import annotations

from typing import Optional

import requests

from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings

logger = get_logger("rag.seaweedfs-client")

# Extensions kept on stored blobs (the ingestible document types).
_KNOWN_EXTENSIONS = frozenset({"pdf", "docx", "pptx", "html", "md", "markdown", "mdown", "mkd"})


class SeaweedFSClient:
    """Thin wrapper around a SeaweedFS Filer's HTTP API."""

    def __init__(
        self,
        filer_url: Optional[str] = None,
        base_path: Optional[str] = None,
    ) -> None:
        self.filer_url = (filer_url or settings.SEAWEEDFS_FILER_URL).rstrip("/")
        self.base_path = "/" + (base_path or settings.SEAWEEDFS_BASE_PATH).strip("/")
        logger.info(
            "SeaweedFS client using filer=%s base_path=%s",
            self.filer_url,
            self.base_path,
        )

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #
    def _path_for(self, content_hash: str, filename: str) -> str:
        # Only a known extension is kept, so a crafted filename (e.g.
        # "x.pdf?op=append") can't add query/fragment parts to the URL.
        suffix = ""
        if "." in filename:
            ext = filename.rsplit(".", 1)[-1].lower()
            if ext in _KNOWN_EXTENSIONS:
                suffix = "." + ext
        return f"{self.base_path}/{content_hash}{suffix}"

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def upload(self, content_hash: str, filename: str, data: bytes) -> str:
        """Store ``data`` content-addressed by ``content_hash``.

        Returns the storage path (persisted as ``storage_ref`` alongside the
        ingestion tracking row) — NOT a full URL, so it stays portable across
        filer host/port changes.
        """
        path = self._path_for(content_hash, filename)
        url = f"{self.filer_url}{path}"
        resp = requests.post(
            url,
            files={"file": (filename, data)},
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        logger.info("Stored original file in SeaweedFS: %s (%d bytes)", log_safe(path), len(data))
        return path

    def download(self, storage_ref: str) -> bytes:
        """Fetch the raw bytes previously stored at ``storage_ref``."""
        url = f"{self.filer_url}{storage_ref}"
        resp = requests.get(url, timeout=settings.REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
        return resp.content

    def delete(self, storage_ref: str) -> bool:
        """Best-effort delete; returns ``True`` on success or if already gone."""
        url = f"{self.filer_url}{storage_ref}"
        try:
            resp = requests.delete(url, timeout=settings.REQUEST_TIMEOUT_SECONDS)
            ok = resp.status_code in (200, 202, 204, 404)
            if not ok:
                logger.warning(
                    "SeaweedFS delete returned %s for %s", resp.status_code, storage_ref
                )
            return ok
        except Exception as exc:  # noqa: BLE001
            logger.warning("SeaweedFS delete failed for %s: %s", storage_ref, exc)
            return False
