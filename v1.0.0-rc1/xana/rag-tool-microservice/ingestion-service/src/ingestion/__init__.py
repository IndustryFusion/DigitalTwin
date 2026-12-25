# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Multimodal PDF ingestion."""

from .pipeline import IngestionPipeline
from .pdf_parser import parse_pdf, ParsedDocument

__all__ = ["IngestionPipeline", "parse_pdf", "ParsedDocument"]
