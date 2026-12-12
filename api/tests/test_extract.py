"""Extraction must never lose a passage's location."""

from pathlib import Path

import pymupdf
import pytest

from app.extract import PermanentError
from app.extract.pdf import MAX_WORDS, extract_pdf
from app.extract.text import extract_text


def words(n: int, tag: str) -> str:
    return " ".join(f"{tag}{i}" for i in range(n))


def make_pdf(path: Path, pages: list[list[str]]) -> Path:
    """Each page is a list of paragraphs; each paragraph becomes its own text block."""
    doc = pymupdf.open()
    for paragraphs in pages:
        page = doc.new_page()
        y = 50
        height = 200 if len(paragraphs) > 1 else 740  # a lone paragraph gets the whole page
        for para in paragraphs:
            rect = pymupdf.Rect(50, y, 550, y + height)
            assert page.insert_textbox(rect, para, fontsize=9) >= 0, "test text overflowed"
            y += height + 10
    doc.save(path)
    return path


def test_pdf_chunks_keep_page_and_offsets(tmp_path):
    pdf = make_pdf(
        tmp_path / "doc.pdf",
        [
            ["The quick brown fox jumps over the lazy dog.", words(60, "alpha")],
            [words(50, "beta"), "Café résumé naïve façade."],
        ],
    )
    result = extract_pdf(pdf)

    assert result.page_count == 2
    assert result.chunks, "expected chunks"
    assert [c.seq for c in result.chunks] == list(range(len(result.chunks)))

    for c in result.chunks:
        page_text = result.page_texts[c.page]
        assert page_text[c.char_start : c.char_end] == c.text  # offsets point at the passage
        assert c.bbox, "every passage needs a rectangle to highlight"
        for x0, y0, x1, y1 in c.bbox:
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1  # normalized to page size

    fox = next(c for c in result.chunks if "quick brown fox" in c.text)
    assert fox.page == 1
    cafe = next(c for c in result.chunks if "Café" in c.text)
    assert cafe.page == 2


def test_pdf_chunks_never_cross_pages(tmp_path):
    pdf = make_pdf(tmp_path / "doc.pdf", [[words(30, "one")], [words(30, "two")]])
    result = extract_pdf(pdf)
    for c in result.chunks:
        assert ("one" in c.text) != ("two" in c.text)


def test_pdf_small_paragraphs_merge_and_large_ones_split(tmp_path):
    small = [words(20, f"p{i}x") for i in range(3)]  # 60 words, should merge into one chunk
    big = words(400, "big")  # must be split
    pdf = make_pdf(tmp_path / "doc.pdf", [small, [big]])
    result = extract_pdf(pdf)

    page1 = [c for c in result.chunks if c.page == 1]
    assert len(page1) == 1 and all(f"p{i}x0" in page1[0].text for i in range(3))

    page2 = [c for c in result.chunks if c.page == 2]
    assert len(page2) >= 3
    assert all(len(c.text.split()) <= MAX_WORDS for c in page2)
    joined = " ".join(c.text for c in page2).split()
    assert [w for w in joined if w.startswith("big")] == [f"big{i}" for i in range(400)]


def test_pdf_blank_pages_are_reported(tmp_path):
    pdf = make_pdf(tmp_path / "doc.pdf", [[], [words(30, "text")]])
    result = extract_pdf(pdf)
    assert result.pages_without_text == [1]


def test_pdf_rejects_corrupt_file(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\n" + b"\0" * 2048)
    with pytest.raises(PermanentError):
        extract_pdf(bad)


def test_text_chunks_by_paragraph_with_offsets(tmp_path):
    body = "First paragraph here.\n\n" + words(200, "w") + "\n\nLast one with Café."
    path = tmp_path / "notes.md"
    path.write_text(body, encoding="utf-8")
    result = extract_text(path)

    full = result.page_texts[1]
    assert full == body
    for c in result.chunks:
        assert c.page == 1
        assert full[c.char_start : c.char_end] == c.text
        assert len(c.text.split()) <= MAX_WORDS
    assert any("Café" in c.text for c in result.chunks)


def test_text_rejects_binary(tmp_path):
    path = tmp_path / "x.txt"
    path.write_bytes(b"\x00\x01\x02binary")
    with pytest.raises(PermanentError):
        extract_text(path)
