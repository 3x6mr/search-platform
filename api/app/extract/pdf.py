"""PDF -> passages with page, character offsets and normalized rectangles (PyMuPDF)."""

import re
from pathlib import Path

import pymupdf

from app.extract import MAX_WORDS, ExtractResult, PermanentError, Segment, group_segments

__all__ = ["MAX_WORDS", "extract_pdf"]

MIN_PAGE_CHARS = 20  # below this a page is probably scanned and needs OCR
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")


def _clean(block_text: str) -> str:
    # NUL can't be stored in Postgres text; PDFs occasionally contain it.
    return " ".join(_HYPHEN_BREAK.sub(r"\1\2", block_text).replace("\x00", " ").split())


def _norm(rect, width: float, height: float) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = rect
    clamp = lambda v: round(min(1.0, max(0.0, v)), 4)  # noqa: E731
    return (clamp(x0 / width), clamp(y0 / height), clamp(x1 / width), clamp(y1 / height))


def extract_pdf(path: Path) -> ExtractResult:
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise PermanentError("Could not read this PDF.") from exc

    with doc:
        if doc.needs_pass:
            raise PermanentError("This PDF is password-protected.")
        if doc.page_count == 0:
            raise PermanentError("Could not read this PDF.")

        result = ExtractResult(chunks=[], page_count=doc.page_count)
        for index in range(doc.page_count):
            page = doc[index]
            number = index + 1
            width, height = page.rect.width, page.rect.height

            parts: list[str] = []
            segments: list[Segment] = []
            offset = 0
            for x0, y0, x1, y1, raw, _no, block_type in page.get_text("blocks", sort=True):
                if block_type != 0:  # image block
                    continue
                text = _clean(raw)
                if not text:
                    continue
                if parts:
                    parts.append("\n\n")
                    offset += 2
                segments.append(
                    Segment(offset, offset + len(text), _norm((x0, y0, x1, y1), width, height))
                )
                parts.append(text)
                offset += len(text)

            page_text = "".join(parts)
            result.page_texts[number] = page_text
            if len(page_text) < MIN_PAGE_CHARS:
                result.pages_without_text.append(number)
            result.chunks += group_segments(number, page_text, segments, len(result.chunks))
        return result
