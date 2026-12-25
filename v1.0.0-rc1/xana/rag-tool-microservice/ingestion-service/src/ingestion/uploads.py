# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Input handling shared by both ingestion pipelines and the REST layer:
base64 decoding, filename sanitising, private temp files, size limits and
the server-side path allow-list."""

from __future__ import annotations

import base64
import binascii
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

from common_lib.settings import settings

Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class _PublicMessageMixin:
    """An error whose message was written for the caller, never derived from
    library exceptions, so it is safe to return in API responses."""

    def __init__(self, public_message: str) -> None:
        super().__init__(public_message)
        self.public_message = public_message


class IngestInputError(_PublicMessageMixin, ValueError):
    """Caller-supplied input is invalid (maps to HTTP 422)."""


class PathNotAllowedError(_PublicMessageMixin, PermissionError):
    """Requested server-side path is outside INGEST_ALLOWED_DIR (HTTP 403)."""


def public_error(exc: Exception) -> str:
    """Client-safe description of a failed ingestion, also what job status
    reports. The raw exception (paths, library internals) stays in the server
    log."""
    if isinstance(exc, _PublicMessageMixin):
        return exc.public_message
    if isinstance(exc, (FileNotFoundError, IsADirectoryError)):
        return "File not found or not a regular file"
    return "Ingestion failed (see service log)"


def sanitize_filename(filename: str) -> str:
    """Basename only, with control characters (e.g. newlines that could
    forge log lines) stripped."""
    name = _CONTROL_CHARS.sub("", Path(filename).name).strip()
    if not name or name in {".", ".."}:
        raise IngestInputError("Invalid filename")
    return name


def decode_base64(data: str) -> bytes:
    """Strictly decode base64, tolerating line-wrapping whitespace."""
    try:
        decoded = base64.b64decode("".join(data.split()), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise IngestInputError("Invalid base64 payload") from exc
    check_size(len(decoded))
    return decoded


def check_size(size: int) -> None:
    if size > settings.MAX_UPLOAD_BYTES:
        raise IngestInputError(f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte limit")


def check_page_count(pages: int) -> None:
    if pages > settings.MAX_DOCUMENT_PAGES:
        raise IngestInputError(f"Document exceeds the {settings.MAX_DOCUMENT_PAGES} page limit")


def check_zip_contents(path: Path) -> None:
    """Reject DOCX/PPTX files (zip archives) that unpack to too much data."""
    try:
        with zipfile.ZipFile(path) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise IngestInputError("File is not a valid DOCX/PPTX document") from exc
    if unpacked > settings.MAX_UNPACKED_BYTES:
        raise IngestInputError("Document unpacks to more data than allowed")


def write_temp_upload(filename: str, data: bytes) -> Path:
    """Write ``data`` to a fresh private (0700) directory under
    LOCAL_STORE_PREFIX, keeping the original basename so parsers record the
    right filename. Concurrent uploads with the same name never collide.
    Remove it with :func:`remove_temp_upload`."""
    base = Path(settings.LOCAL_STORE_PREFIX)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    upload_dir = Path(tempfile.mkdtemp(prefix="upload-", dir=base))
    path = upload_dir / sanitize_filename(filename)
    path.write_bytes(data)
    return path


def remove_temp_upload(path: Path) -> None:
    shutil.rmtree(path.parent, ignore_errors=True)


def _allowed_base() -> Path:
    if not settings.INGEST_ALLOWED_DIR:
        raise PathNotAllowedError(
            "Path ingestion is disabled (INGEST_ALLOWED_DIR is not set); "
            "use the base64 upload endpoint instead"
        )
    return Path(settings.INGEST_ALLOWED_DIR).resolve()


def resolve_ingest_path(raw_path: str | Path) -> Path:
    """Resolve a caller-supplied path (symlinks followed) and verify it lies
    inside INGEST_ALLOWED_DIR. Relative paths are taken relative to it."""
    base = _allowed_base()
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = base / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(base):
        raise PathNotAllowedError("Path is outside the allowed ingestion directory")
    return resolved
