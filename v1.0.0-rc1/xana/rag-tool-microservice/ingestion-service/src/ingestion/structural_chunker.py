# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Section / subsection aware chunking (RECOMMENDED DEFAULT for image/table-heavy documents).

Consumes the ordered :class:`~src.ingestion.structured_parser.DocElement`
stream and produces retrieval chunks that respect document structure:

* A running **heading stack** is maintained; every chunk carries the full
  ``heading_path`` (e.g. ``["4 Maintenance", "4.3 Plasma Torch",
  "4.3.1 Nozzle Replacement"]``) plus the deepest section title/number.
* Body text is accumulated **per section** and token-split *within* that
  section only — overlap never crosses a heading boundary, so a chunk never
  bleeds two unrelated sections together.
* **Tables** are emitted as their own chunk, kept intact (never token-split),
  tagged ``content_type="table"`` and carrying the current heading path.
* **Images** are emitted as image chunks carrying the current heading path so
  the ingestion pipeline can embed/caption them exactly like the default
  pipeline, but with far better section context.

The token splitter is the same ``TokenTextSplitter`` (``cl100k_base``) used by
the default pipeline, so token budgets are comparable between the two.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from common_lib.settings import settings
from common_lib.text_splitter import TokenTextSplitter
from common_lib.text_utils import heading_path_str
from .structured_parser import StructuredDocument, numbered_heading_level

# heading_path_str lives in common_lib.text_utils; re-exported for callers
# that import it from here.
__all__ = [
    "ChunkedDocument",
    "SectionChunk",
    "SectionImage",
    "StructuralChunker",
    "heading_path_str",
]


@dataclass
class SectionChunk:
    """A section-scoped retrieval chunk."""

    text: str
    content_type: str  # "text" | "table"
    heading_path: List[str] = field(default_factory=list)
    section: Optional[str] = None  # deepest heading title (with its number)
    page: Optional[int] = None


@dataclass
class SectionImage:
    """An image emitted with its section context for downstream embedding."""

    image_base64: str
    mime: str
    caption: str
    heading_path: List[str] = field(default_factory=list)
    section: Optional[str] = None
    page: Optional[int] = None


@dataclass
class ChunkedDocument:
    """Result of chunking a structured document."""

    filename: str
    text_chunks: List[SectionChunk] = field(default_factory=list)
    images: List[SectionImage] = field(default_factory=list)
    num_pages: Optional[int] = None


class _HeadingStack:
    """Maintains the active heading hierarchy as elements stream in."""

    def __init__(self) -> None:
        # Each entry: (level, title).
        self._stack: List[tuple[int, str]] = []

    def push(self, level: int, title: str) -> None:
        # Pop everything at the same or deeper level, then push.
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, title))

    def path(self) -> List[str]:
        return [title for _, title in self._stack]

    def deepest(self) -> Optional[str]:
        return self._stack[-1][1] if self._stack else None


class StructuralChunker:
    """Turns a :class:`StructuredDocument` into section-aware chunks."""

    def __init__(
        self,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
    ) -> None:
        self.splitter = TokenTextSplitter(
            chunk_size=chunk_size or settings.STRUCTURED_CHUNK_SIZE,
            chunk_overlap=chunk_overlap or settings.STRUCTURED_CHUNK_OVERLAP,
            encoding_name="cl100k_base",
        )
        self._detect_numbered = settings.STRUCTURED_DETECT_NUMBERED_HEADINGS

    # Chunks shorter than this (after stripping) are discarded — they are
    # almost always Docling noise: page-number artifacts ("35/65"), stray list
    # markers (".1"), or image-caption fallbacks without real image data.
    _MIN_CHUNK_CHARS: int = 30

    def chunk(self, document: StructuredDocument) -> ChunkedDocument:
        result = ChunkedDocument(
            filename=document.filename, num_pages=document.num_pages
        )
        stack = _HeadingStack()
        # Buffer of (text, page) body runs for the current section.
        buffer: List[tuple[str, Optional[int]]] = []

        def flush_section() -> None:
            if not buffer:
                return
            body = "\n\n".join(t for t, _ in buffer if t.strip()).strip()
            first_page = next((p for _, p in buffer if p is not None), None)
            buffer.clear()
            if not body or len(body) < self._MIN_CHUNK_CHARS:
                return
            for piece in self.splitter.split_text(body):
                piece = piece.strip()
                if piece and len(piece) >= self._MIN_CHUNK_CHARS:
                    result.text_chunks.append(
                        SectionChunk(
                            text=piece,
                            content_type="text",
                            heading_path=stack.path(),
                            section=stack.deepest(),
                            page=first_page,
                        )
                    )

        for el in document.elements:
            if el.kind == "heading":
                flush_section()
                level = el.level if el.level and el.level > 0 else 1
                stack.push(level, el.text.strip())
                continue

            # A body paragraph that is actually a numbered heading the converter
            # missed -> promote it (numbering-based fix).
            if el.kind == "text" and self._detect_numbered:
                inferred = numbered_heading_level(el.text)
                if inferred is not None:
                    flush_section()
                    stack.push(inferred, el.text.strip())
                    continue

            if el.kind == "text":
                buffer.append((el.text, el.page))
                continue

            if el.kind == "table":
                # Flush preceding prose first so ordering is preserved, then
                # emit the table intact as its own chunk.
                flush_section()
                table_text = el.text.strip()
                if table_text:
                    result.text_chunks.append(
                        SectionChunk(
                            text=table_text,
                            content_type="table",
                            heading_path=stack.path(),
                            section=stack.deepest(),
                            page=el.page,
                        )
                    )
                continue

            if el.kind == "image" and el.image_base64:
                # Do NOT flush the text buffer here — text and images go to
                # separate lists so flushing before each image would emit
                # caption-fallback text elements as isolated tiny chunks.
                # The buffer is flushed at the next heading boundary instead.
                result.images.append(
                    SectionImage(
                        image_base64=el.image_base64,
                        mime=el.mime or "image/png",
                        caption=el.text.strip(),
                        heading_path=stack.path(),
                        section=stack.deepest(),
                        page=el.page,
                    )
                )
                continue

        flush_section()
        return result
