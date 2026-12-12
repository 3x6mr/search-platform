"""PDF -> passages with page, character offsets and normalized rectangles (PyMuPDF)."""

import logging
import re
from pathlib import Path

import pymupdf

from app.extract import MAX_WORDS, ExtractResult, PermanentError, Segment, group_segments

__all__ = ["MAX_WORDS", "extract_pdf"]

log = logging.getLogger("extract.pdf")
MIN_PAGE_CHARS = 20  # below this a page is probably scanned and needs OCR
_HYPHEN_END = re.compile(r"\w-$")  # a word broken across lines


def _norm(rect, width: float, height: float) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = rect
    clamp = lambda v: round(min(1.0, max(0.0, v)), 4)  # noqa: E731
    return (clamp(x0 / width), clamp(y0 / height), clamp(x1 / width), clamp(y1 / height))


def _page_segments(page, textpage=None) -> tuple[str, list[Segment]]:
    """Page text (blocks joined by blank lines) plus each block's and each line's rectangle."""
    width, height = page.rect.width, page.rect.height
    page_text = ""
    segments: list[Segment] = []
    data = page.get_text("dict", sort=True, textpage=textpage)
    for block in data["blocks"]:
        if block.get("type") != 0:  # image block
            continue
        lines: list[tuple[str, tuple]] = []
        for line in block["lines"]:
            text = " ".join(
                "".join(sp["text"] for sp in line["spans"]).replace("\x00", " ").split()
            )
            if text:
                lines.append((text, line["bbox"]))
        if not lines:
            continue

        block_start = len(page_text) + (2 if page_text else 0)
        text = ""
        line_spans: list[tuple[int, int, tuple]] = []
        for line_text, rect in lines:
            if text and _HYPHEN_END.search(text) and line_text[0].isalnum():
                text = text[:-1]  # "infor-" + "mation" -> "information"
            elif text:
                text += " "
            line_start = block_start + len(text)
            text += line_text
            line_spans.append((line_start, block_start + len(text), _norm(rect, width, height)))

        page_text += ("\n\n" if page_text else "") + text
        segments.append(
            Segment(
                block_start,
                block_start + len(text),
                _norm(block["bbox"], width, height),
                lines=line_spans,
            )
        )
    return page_text, segments


def _ocr_page(page, languages: str):
    """Text of a scanned page via Tesseract; None when OCR isn't available here."""
    try:
        return page.get_textpage_ocr(language=languages, dpi=200, full=True)
    except Exception as exc:  # Tesseract missing or failed: keep the page unsearchable
        log.warning("OCR unavailable for page %s: %s", page.number + 1, exc)
        return None


def extract_pdf(path: Path, ocr_languages: str | None = "eng") -> ExtractResult:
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
            page_text, segments = _page_segments(page)

            if len(page_text) < MIN_PAGE_CHARS and ocr_languages:
                textpage = _ocr_page(page, ocr_languages)
                if textpage is not None:
                    page_text, segments = _page_segments(page, textpage)
                    if len(page_text) >= MIN_PAGE_CHARS:
                        result.ocr_pages.append(number)

            result.page_texts[number] = page_text
            if len(page_text) < MIN_PAGE_CHARS:
                result.pages_without_text.append(number)
            result.chunks += group_segments(number, page_text, segments, len(result.chunks))
        return result
