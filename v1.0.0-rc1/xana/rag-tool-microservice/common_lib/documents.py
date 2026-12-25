# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Text chunk record passed between the pipelines and the vector store.

Replaces ``langchain_core.documents.Document`` (same ``page_content`` /
``metadata`` fields), so the services don't depend on LangChain and its
transitive ``langsmith`` / ``orjson`` (MPL-2.0) packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class Document:
    page_content: str
    metadata: Dict[str, Any] = field(default_factory=dict)
