# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Helpers shared by the default (:mod:`src.api`) and structured
(:mod:`src.structured_api`) ingestion REST layers."""

from __future__ import annotations

from typing import Callable

from fastapi import HTTPException

from common_lib.clients.seaweedfs_client import SeaweedFSClient
from common_lib.logger import get_logger
from common_lib.settings import settings
from common_lib.store.pgvector_store import PgVectorStore

from .ingestion.uploads import IngestInputError, PathNotAllowedError, public_error

logger = get_logger("ingestion.api")


def client_error(exc: Exception) -> HTTPException | None:
    """Map caller mistakes to 4xx; ``None`` means it's a server error."""
    if isinstance(exc, PathNotAllowedError):
        return HTTPException(status_code=403, detail=public_error(exc))
    if isinstance(exc, (IngestInputError, FileNotFoundError, IsADirectoryError)):
        return HTTPException(status_code=422, detail=public_error(exc))
    return None


def delete_with_blobs(
    store: PgVectorStore, storage_factory: Callable[[], SeaweedFSClient], filename: str
) -> int:
    """Delete the DB rows first, then best-effort delete the original blobs.

    The storage refs are read before the rows go away; if the DB delete
    fails nothing has been lost. A blob another collection still records is
    kept. A failed blob delete only leaves an orphan
    blob behind (logged), never a DB row pointing at missing bytes.
    """
    storage_refs = store.get_storage_refs(filename) if settings.ENABLE_SEAWEEDFS else []
    deleted = store.delete_document(filename)
    for storage_ref in storage_refs:
        # The same bytes in another collection (pipeline or realm) share the blob.
        if store.storage_ref_in_use(storage_ref):
            continue
        try:
            storage_factory().delete(storage_ref)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Orphaned blob %s (delete failed): %s", storage_ref, exc)
    return deleted
