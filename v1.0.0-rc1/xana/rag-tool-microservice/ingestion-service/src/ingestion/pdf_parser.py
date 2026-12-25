# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""PDF parsing for multimodal ingestion.

Extracts three kinds of content, each carrying page and spatial metadata so
downstream retrieval can reason about *where* on the page something is (useful
for industrial diagrams with arrows, boxes and callouts):

* text blocks (via pdfminer.six layout analysis)
* tables (via pdfplumber) rendered as pipe-delimited markdown
* images: full rendered page images and/or individually embedded raster figures
  (via pypdfium2)

All bounding boxes use a top-left origin in PDF points: ``[x0, top, x1, bottom]``.
"""

from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import pdfplumber
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTTextContainer
from PIL import Image

from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings

from .uploads import check_page_count

logger = get_logger("rag.pdf-parser")


@dataclass
class TextBlock:
    """A page-scoped text block with its bounding box."""

    page: int
    text: str
    bbox: Optional[List[float]] = None
    kind: str = "text"  # "text" | "table"


@dataclass
class ImageBlock:
    """A page or figure image with its base64 payload and spatial context.

    ``pages`` lists every page on which byte-identical content was found
    (e.g. a repeated logo, icon or diagram); the image is only embedded and
    captioned once (deduplicated by content hash) but remains citable on all
    of its occurrences via this list. ``page``/``bbox`` refer to the first
    occurrence.
    """

    page: int
    image_base64: str
    mime: str = "image/png"
    kind: str = "page_image"  # "page_image" | "figure"
    bbox: Optional[List[float]] = None
    xref: Optional[int] = None
    pages: List[int] = field(default_factory=list)
    content_hash: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.pages:
            self.pages = [self.page]


@dataclass
class ParsedDocument:
    """Aggregated output of :func:`parse_pdf`."""

    filename: str
    num_pages: int
    text_blocks: List[TextBlock] = field(default_factory=list)
    image_blocks: List[ImageBlock] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


def _png_bytes_b64(image: Image.Image) -> tuple[bytes, str]:
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    raw = buf.getvalue()
    return raw, base64.b64encode(raw).decode("utf-8")


def _content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _dedupe_or_add(
    blocks: List[ImageBlock],
    seen_hashes: Dict[str, ImageBlock],
    *,
    raw: bytes,
    b64: str,
    page_index: int,
    kind: str,
    bbox: Optional[List[float]],
    xref: Optional[int] = None,
) -> None:
    """Add a new image block, or merge into an existing one with the same
    content hash so identical images (repeated logos/icons/diagrams) are
    embedded and captioned only once while remaining citable on every page.
    """
    content_hash = _content_hash(raw)
    existing = seen_hashes.get(content_hash)
    if existing is not None:
        if page_index not in existing.pages:
            existing.pages.append(page_index)
        return
    new_block = ImageBlock(
        page=page_index,
        image_base64=b64,
        kind=kind,
        bbox=bbox,
        xref=xref,
        content_hash=content_hash,
    )
    seen_hashes[content_hash] = new_block
    blocks.append(new_block)


def _extract_tables(pdf_path: Path) -> List[TextBlock]:
    blocks: List[TextBlock] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page_index, page in enumerate(pdf.pages):
                for table in page.extract_tables() or []:
                    rows = []
                    for row in table:
                        cells = [(c or "").replace("\n", " ").strip() for c in row]
                        rows.append("| " + " | ".join(cells) + " |")
                    if rows:
                        blocks.append(
                            TextBlock(
                                page=page_index,
                                text="\n".join(rows),
                                kind="table",
                            )
                        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Table extraction failed for %s: %s", log_safe(pdf_path.name), exc)
    return blocks


def _extract_text_blocks(pdf_path: Path) -> List[TextBlock]:
    """Paragraph-level text blocks with bounding boxes.

    pdfminer reports coordinates with a bottom-left origin; they are flipped
    to the top-left origin used by every other block.
    """
    blocks: List[TextBlock] = []
    for page_index, layout in enumerate(extract_pages(str(pdf_path), laparams=LAParams())):
        for element in layout:
            if not isinstance(element, LTTextContainer):
                continue
            text = element.get_text()
            if not text or not text.strip():
                continue
            x0, y0, x1, y1 = element.bbox
            blocks.append(
                TextBlock(
                    page=page_index,
                    text=text.strip(),
                    bbox=[x0, layout.height - y1, x1, layout.height - y0],
                    kind="text",
                )
            )
    return blocks


def _extract_embedded_images(
    page: "pdfium.PdfPage",
    page_index: int,
    blocks: List[ImageBlock],
    seen_hashes: Dict[str, ImageBlock],
) -> None:
    _, page_height = page.get_size()
    # max_depth descends into form XObjects so nested figures are found too.
    for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,), max_depth=5):
        try:
            image = obj.get_bitmap(render=False).to_pil()
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Skipping embedded image on page %d: %s", page_index, exc)
            continue
        if image.width < settings.MIN_IMAGE_WIDTH or image.height < settings.MIN_IMAGE_HEIGHT:
            continue
        bbox = None
        try:
            left, bottom, right, top = obj.get_pos()
            bbox = [left, page_height - top, right, page_height - bottom]
        except Exception:
            bbox = None
        raw, b64 = _png_bytes_b64(image)
        _dedupe_or_add(
            blocks,
            seen_hashes,
            raw=raw,
            b64=b64,
            page_index=page_index,
            kind="figure",
            bbox=bbox,
        )


def parse_pdf(pdf_path: str | Path) -> ParsedDocument:
    """Parse a PDF into text, table and image blocks with spatial metadata."""
    pdf_path = Path(pdf_path)
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        check_page_count(len(doc))
    except Exception:
        doc.close()
        raise
    parsed = ParsedDocument(
        filename=pdf_path.name,
        num_pages=len(doc),
        metadata={"source": str(pdf_path)},
    )

    parsed.text_blocks.extend(_extract_text_blocks(pdf_path))

    zoom = settings.PAGE_IMAGE_DPI / 72.0
    seen_hashes: Dict[str, ImageBlock] = {}

    for page_index in range(len(doc)):
        page = doc[page_index]
        width, height = page.get_size()

        # Full page render (captures overall diagram layout).
        if settings.ENABLE_PAGE_IMAGES:
            image = page.render(scale=zoom).to_pil()
            raw, b64 = _png_bytes_b64(image)
            _dedupe_or_add(
                parsed.image_blocks,
                seen_hashes,
                raw=raw,
                b64=b64,
                page_index=page_index,
                kind="page_image",
                bbox=[0, 0, width, height],
            )

        # Individually embedded figures.
        if settings.ENABLE_EMBEDDED_IMAGES:
            _extract_embedded_images(page, page_index, parsed.image_blocks, seen_hashes)

        page.close()

    doc.close()

    # Tables via pdfplumber (dedicated table detection).
    parsed.text_blocks.extend(_extract_tables(pdf_path))

    duplicates_merged = sum(len(b.pages) - 1 for b in parsed.image_blocks)
    logger.info(
        "Parsed %s: %d page(s), %d text/table block(s), %d unique image block(s) "
        "(%d duplicate occurrence(s) deduplicated)",
        parsed.filename,
        parsed.num_pages,
        len(parsed.text_blocks),
        len(parsed.image_blocks),
        duplicates_merged,
    )
    return parsed
