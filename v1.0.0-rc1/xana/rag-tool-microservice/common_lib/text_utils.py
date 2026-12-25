# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Small formatting helpers shared between ingestion-service and
retrieval-service (structured pipeline heading breadcrumbs)."""

from __future__ import annotations

from typing import List


def heading_path_str(heading_path: List[str]) -> str:
    """Render a heading path as a breadcrumb (for context / citations)."""
    return " > ".join(h for h in heading_path if h)
