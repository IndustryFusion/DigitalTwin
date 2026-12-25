# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Structured, multi-format document parsing (RECOMMENDED DEFAULT for image/table-heavy documents).

This is the *additive middle layer* that sits parallel to :mod:`pdf_parser`.
Instead of extracting raw per-page text blocks, it converts a document into a
**structured element stream** that preserves document structure — headings,
tables (kept intact as markdown) and images — so downstream chunking can be
**section / subsection aware** rather than page-block aware.

Supported inputs:

* ``.pdf`` / ``.docx`` / ``.pptx`` / ``.html`` -> converted to structured
  markdown + extracted images via `Docling`_.
* ``.md`` / ``.markdown`` -> parsed directly (no converter dependency needed).

The common intermediate is a flat, ordered list of :class:`DocElement`. Each
element is one of ``heading`` / ``text`` / ``table`` / ``image`` and carries a
best-effort ``page`` number when the converter exposes provenance. This keeps
the rest of the structured pipeline converter-agnostic and unit-testable
(the markdown path needs no heavy dependencies).

.. _Docling: https://github.com/DS4SD/docling
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings

from .uploads import check_zip_contents

logger = get_logger("rag.structured-parser")


# --------------------------------------------------------------------------- #
# Intermediate representation
# --------------------------------------------------------------------------- #
@dataclass
class DocElement:
    """A single structural element of a document, in reading order.

    ``kind``:
        * ``"heading"`` -> ``text`` is the heading title, ``level`` is 1-based
          depth (``1`` = top section, ``2`` = subsection, ...).
        * ``"text"``    -> a paragraph / list item / body text run.
        * ``"table"``   -> ``text`` is the table rendered as markdown (kept
          intact — never split across chunks).
        * ``"image"``   -> ``image_base64`` holds a PNG payload; ``text`` may
          hold an alt-text / caption if the converter provided one.
    """

    kind: str
    text: str = ""
    level: int = 0
    page: Optional[int] = None
    image_base64: Optional[str] = None
    mime: str = "image/png"


@dataclass
class StructuredDocument:
    """Aggregated structured parse of a document."""

    filename: str
    elements: List[DocElement] = field(default_factory=list)
    num_pages: Optional[int] = None
    converter: str = "markdown"
    metadata: Dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Heading detection helpers (shared by the markdown parser and the chunker)
# --------------------------------------------------------------------------- #
# "4", "4.3", "4.3.1", "4.3.1.2" optionally trailed by a dot, then a title.
_NUMBERED_HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,4})\.?\s+(\S.*)$")
_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(\S.*?)\s*#*\s*$")
# Patterns that look numbered but are almost never section headings.
_HEADING_STOPWORDS = re.compile(
    r"^(fig\.?|figure|abb\.?|abbildung|tab\.?|table|tabelle|error|fehler|"
    r"code|version|rev\.?|no\.?|nr\.?)\b",
    re.IGNORECASE,
)
_MAX_HEADING_LEN = 120


def _clean_heading_text(text: str) -> str:
    """Strip markdown emphasis markers (``**bold**``, ``*italic*``, ``__bold__``)
    that some converters wrap
    heading titles in, so stored/citable heading text stays plain.
    """
    cleaned = text.strip()
    for marker in ("***", "___", "**", "__", "*", "_"):
        if cleaned.startswith(marker) and cleaned.endswith(marker) and len(cleaned) > 2 * len(marker):
            cleaned = cleaned[len(marker) : -len(marker)].strip()
            break
    return cleaned


def numbered_heading_level(text: str) -> Optional[int]:
    """Return the heading depth if ``text`` is a numbered heading, else None.

    Depth is the count of dot-separated numeric segments (``4`` -> 1,
    ``4.3`` -> 2, ``4.3.1`` -> 3). Guards against false positives such as
    error codes, figure/table captions and version strings, and requires the
    candidate to be a short, single line (a real heading, not a paragraph that
    merely starts with a number).
    """
    if not text:
        return None
    stripped = text.strip()
    if "\n" in stripped or len(stripped) > _MAX_HEADING_LEN:
        return None
    if _HEADING_STOPWORDS.match(stripped):
        return None
    match = _NUMBERED_HEADING_RE.match(stripped)
    if not match:
        return None
    number = match.group(1)
    title = match.group(2).strip()
    # A real heading title starts with a letter. Reject rows/measurements whose
    # "title" is (or starts with) a number/unit, e.g. a table row "4.3 12.5 mm".
    if not title or not title[0].isalpha():
        return None
    return number.count(".") + 1


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
_MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd"}
_ZIP_SUFFIXES = {".docx", ".pptx"}
_DOCLING_SUFFIXES = {".pdf", ".docx", ".pptx", ".html", ".htm", ".xhtml"}


def parse_document(path: str | Path) -> StructuredDocument:
    """Parse a document into a :class:`StructuredDocument` by file type."""
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix in _MARKDOWN_SUFFIXES:
        text = path.read_text(encoding="utf-8", errors="replace")
        doc = parse_markdown_text(text, filename=path.name)
        doc.metadata["source"] = str(path)
        logger.info(
            "Parsed markdown %s: %d element(s)", log_safe(path.name), len(doc.elements)
        )
        return doc

    if suffix in _DOCLING_SUFFIXES:
        doc = _parse_with_docling(path)
        doc.metadata["source"] = str(path)
        logger.info(
            "Parsed %s via %s: %d element(s), %s page(s)",
            log_safe(path.name),
            doc.converter,
            len(doc.elements),
            doc.num_pages,
        )
        return doc

    raise ValueError(
        f"Unsupported file type for structured ingestion: '{suffix}'. "
        f"Supported: {sorted(_MARKDOWN_SUFFIXES | _DOCLING_SUFFIXES)}"
    )


# --------------------------------------------------------------------------- #
# Markdown parser (dependency-free; also reused to parse converter output)
# --------------------------------------------------------------------------- #
_MD_IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def parse_markdown_text(md: str, filename: str = "document.md") -> StructuredDocument:
    """Parse a markdown string into ordered :class:`DocElement` objects.

    Recognises ATX headings (``#``..``######``) and, when enabled, numbered
    headings (``4.3 Title``); pipe tables are captured intact as ``table``
    elements; inline images with embedded ``data:`` URIs become ``image``
    elements. Everything else accumulates into ``text`` paragraphs separated by
    blank lines.
    """
    detect_numbered = settings.STRUCTURED_DETECT_NUMBERED_HEADINGS
    lines = md.splitlines()
    elements: List[DocElement] = []
    para: List[str] = []
    i = 0

    def flush_paragraph() -> None:
        if para:
            text = "\n".join(para).strip()
            if text:
                elements.append(DocElement(kind="text", text=text))
            para.clear()

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        stripped = line.strip()

        # Blank line -> paragraph boundary.
        if not stripped:
            flush_paragraph()
            i += 1
            continue

        # Fenced code block: keep verbatim as a text element.
        if stripped.startswith("```"):
            flush_paragraph()
            fence = [raw]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                fence.append(lines[i])
                i += 1
            if i < len(lines):
                fence.append(lines[i])
                i += 1
            elements.append(DocElement(kind="text", text="\n".join(fence)))
            continue

        # ATX heading.
        atx = _ATX_HEADING_RE.match(line)
        if atx:
            flush_paragraph()
            elements.append(
                DocElement(
                    kind="heading",
                    text=_clean_heading_text(atx.group(2)),
                    level=len(atx.group(1)),
                )
            )
            i += 1
            continue

        # Standalone image line with an embedded data URI.
        img = _MD_IMAGE_RE.fullmatch(stripped)
        if img and img.group("src").strip().startswith("data:"):
            flush_paragraph()
            payload = _data_uri_to_b64(img.group("src").strip())
            if payload:
                b64, mime = payload
                elements.append(
                    DocElement(
                        kind="image",
                        text=img.group("alt").strip(),
                        image_base64=b64,
                        mime=mime,
                    )
                )
            i += 1
            continue

        # Pipe table: a header row followed by a separator row.
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            flush_paragraph()
            table_lines = [line]
            i += 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                table_lines.append(lines[i].rstrip())
                i += 1
            elements.append(DocElement(kind="table", text="\n".join(table_lines)))
            continue

        # Numbered heading fallback (e.g. "4.3 Nozzle Replacement").
        if detect_numbered and not para:
            level = numbered_heading_level(stripped)
            if level is not None:
                flush_paragraph()
                elements.append(
                    DocElement(kind="heading", text=stripped, level=level)
                )
                i += 1
                continue

        para.append(line)
        i += 1

    flush_paragraph()
    return StructuredDocument(
        filename=filename, elements=elements, converter="markdown"
    )


def _data_uri_to_b64(data_uri: str) -> Optional[tuple[str, str]]:
    """Split a ``data:<mime>;base64,<payload>`` URI into ``(b64, mime)``."""
    try:
        header, b64 = data_uri.split(",", 1)
    except ValueError:
        return None
    mime = "image/png"
    if header.startswith("data:"):
        meta = header[len("data:") :].split(";", 1)[0]
        if meta:
            mime = meta
    return b64.strip(), mime


# --------------------------------------------------------------------------- #
# Docling converter (PDF / DOCX / PPTX / HTML)
# --------------------------------------------------------------------------- #
def _parse_with_docling(path: Path) -> StructuredDocument:
    """Convert a document to structured elements using Docling.

    Docling is a core (required) dependency. The whole call is defensive:
    version-specific API differences degrade gracefully (e.g. missing image
    payloads still yield text + tables).
    """
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except Exception as exc:  # pragma: no cover - should not happen (core dep)
        raise RuntimeError(
            "Docling failed to import despite being a core dependency — "
            "check the installed environment."
        ) from exc

    # Ask Docling to keep page images and picture crops so we can embed them.
    # generate_page_images MUST be True for generate_picture_images to work:
    # Docling crops figures from the rendered page bitmaps, so without page
    # images there is nothing to crop from and get_image() returns None.
    want_images = settings.STRUCTURED_ENABLE_IMAGES
    try:
        pdf_opts = PdfPipelineOptions()
        pdf_opts.generate_page_images = want_images   # pixel source for crops
        pdf_opts.generate_picture_images = want_images
        pdf_opts.images_scale = 2.0
        # OCR is orthogonal to VLM image captioning (which handles
        # picture/figure crops separately, see _docling_item_to_element).
        # Only needed for scanned/image-only PDFs with no text layer.
        pdf_opts.do_ocr = settings.STRUCTURED_ENABLE_OCR
        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_opts)
            }
        )
    except Exception:  # pragma: no cover - fall back to defaults
        converter = DocumentConverter()

    if path.suffix.lower() in _ZIP_SUFFIXES:
        check_zip_contents(path)
    result = converter.convert(
        str(path),
        max_num_pages=settings.MAX_DOCUMENT_PAGES,
        max_file_size=settings.MAX_UPLOAD_BYTES,
    )
    doc = result.document
    elements = _docling_document_to_elements(doc, want_images)

    num_pages = None
    try:
        num_pages = len(getattr(doc, "pages", []) or []) or None
    except Exception:  # pragma: no cover
        num_pages = None

    return StructuredDocument(
        filename=path.name,
        elements=elements,
        num_pages=num_pages,
        converter="docling",
    )


def _docling_document_to_elements(doc: Any, want_images: bool) -> List[DocElement]:
    """Walk a ``DoclingDocument`` in reading order into :class:`DocElement`s."""
    elements: List[DocElement] = []

    try:
        items = list(doc.iterate_items())
    except Exception as exc:  # pragma: no cover - fall back to markdown export
        logger.warning(
            "Docling iterate_items() failed (%s); falling back to markdown "
            "export (no page numbers).",
            exc,
        )
        try:
            md = doc.export_to_markdown()
        except Exception:
            md = ""
        return parse_markdown_text(md).elements

    for entry in items:
        item = entry[0] if isinstance(entry, tuple) else entry
        try:
            element = _docling_item_to_element(item, doc, want_images)
        except Exception as exc:  # pragma: no cover - defensive per item
            logger.debug("Skipping docling item: %s", exc)
            element = None
        if element is not None:
            elements.append(element)
    return elements


def _docling_page_no(item: Any) -> Optional[int]:
    try:
        prov = getattr(item, "prov", None)
        if prov:
            page_no = getattr(prov[0], "page_no", None)
            if isinstance(page_no, int):
                # Docling pages are 1-based; normalise to 0-based to match the
                # default pipeline's ``page`` metadata.
                return max(page_no - 1, 0)
    except Exception as exc:  # pragma: no cover
        logger.debug("Docling item has no usable page provenance: %s", exc)
    return None


def _docling_item_to_element(
    item: Any, doc: Any, want_images: bool
) -> Optional[DocElement]:
    label = str(getattr(item, "label", "") or "").lower()
    page = _docling_page_no(item)

    # Headings / titles.
    if label in {"section_header", "title", "subtitle", "page_header"}:
        text = _clean_heading_text((getattr(item, "text", "") or "").strip())
        if not text:
            return None
        level = getattr(item, "level", None)
        if not isinstance(level, int) or level < 1:
            level = 1 if label in {"title"} else 2
        # Prefer explicit numbering depth when the title itself is numbered.
        numbered = numbered_heading_level(text)
        if numbered is not None:
            level = numbered
        return DocElement(kind="heading", text=text, level=level, page=page)

    # Tables -> markdown, kept intact.
    if label == "table" or getattr(item, "data", None) is not None and hasattr(
        item, "export_to_markdown"
    ):
        try:
            md = item.export_to_markdown(doc)
        except TypeError:
            md = item.export_to_markdown()
        except Exception:
            md = getattr(item, "text", "") or ""
        md = (md or "").strip()
        if md:
            return DocElement(kind="table", text=md, page=page)
        return None

    # Pictures / figures.
    if label in {"picture", "figure"}:
        if not want_images:
            return None
        b64 = _docling_picture_b64(item, doc)
        caption = _docling_caption(item, doc)
        if b64:
            return DocElement(
                kind="image", text=caption, image_base64=b64, mime="image/png",
                page=page,
            )
        # No image payload available: keep the caption as text so it stays
        # searchable — but only if it is long enough to be useful standalone.
        # Short labels like "Not-Aus-Taster" (13 chars) add noise as isolated
        # chunks; they will appear in nearby body text anyway.
        if caption and len(caption) >= 40:
            return DocElement(kind="text", text=caption, page=page)
        return None

    # Everything else with text -> body text.
    text = (getattr(item, "text", "") or "").strip()
    if text:
        return DocElement(kind="text", text=text, page=page)
    return None


def _docling_picture_b64(item: Any, doc: Any) -> Optional[str]:
    try:
        pil = item.get_image(doc)
    except Exception:
        pil = getattr(getattr(item, "image", None), "pil_image", None)
    if pil is None:
        return None
    try:
        if pil.mode not in ("RGB", "L"):
            pil = pil.convert("RGB")
        buf = io.BytesIO()
        pil.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:  # pragma: no cover
        return None


def _docling_caption(item: Any, doc: Any) -> str:
    try:
        caption = item.caption_text(doc)
        if caption:
            return caption.strip()
    except Exception as exc:  # pragma: no cover
        logger.debug("Docling caption lookup failed: %s", exc)
    return ""
