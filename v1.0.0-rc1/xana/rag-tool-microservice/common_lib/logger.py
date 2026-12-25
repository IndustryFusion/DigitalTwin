# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured logging helper."""

from __future__ import annotations

import logging
import re

from common_lib.settings import settings

_configured = False
_OTHER_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def log_safe(value: object) -> str:
    """Render a caller-supplied value for a log line: line breaks and other
    control characters are escaped so the value can't forge log entries."""
    text = str(value).replace("\r", "\\r").replace("\n", "\\n")
    return _OTHER_CONTROL_CHARS.sub(lambda m: f"\\x{ord(m.group()):02x}", text)


class _SafeFormatter(logging.Formatter):
    """Escapes the rendered message, so values logged without ``log_safe``
    (e.g. exception text quoting a filename) can't forge entries either.
    Tracebacks are appended after this step and keep their line breaks."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = log_safe(record.getMessage())
        return super().formatMessage(record)


def _configure() -> None:
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(
        _SafeFormatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )
    logging.basicConfig(
        level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
        handlers=[handler],
    )
    _configured = True


def get_logger(name: str = "multimodal-rag-tool") -> logging.Logger:
    """Return a configured module logger."""
    _configure()
    return logging.getLogger(name)
