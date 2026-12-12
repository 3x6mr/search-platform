"""Turn files into searchable passages that keep their exact location.

Every chunk carries where it came from: the page and character offsets into that
page's text (plus normalized rectangles for highlighting) for documents, or start
and end seconds for media. A chunk without a location is never produced.
"""

import re
from dataclasses import dataclass, field

MAX_WORDS = 150  # passages are about 80-150 words
SPLIT_WORDS = 120  # size of the pieces an oversized paragraph is cut into

_WORD = re.compile(r"\S+")

Rect = tuple[float, float, float, float]


class PermanentError(Exception):
    """The file itself is unusable (corrupt, wrong type, encrypted). Retrying won't help."""


@dataclass
class Chunk:
    seq: int
    text: str
    page: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    bbox: list[Rect] = field(default_factory=list)
    t_start: float | None = None
    t_end: float | None = None


@dataclass
class ExtractResult:
    chunks: list[Chunk]
    page_count: int | None = None
    duration_s: float | None = None
    page_texts: dict[int, str] = field(default_factory=dict)
    pages_without_text: list[int] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)


@dataclass
class Segment:
    """A paragraph-like span of a page's text, with its rectangle if known."""

    start: int
    end: int
    bbox: Rect | None = None
    # (start, end, rect) of each text line inside the segment, when known. Lets a passage
    # cut out of a large block be highlighted by its own lines instead of the whole block.
    lines: list[tuple[int, int, Rect]] = field(default_factory=list)

    def rects_for(self, start: int, end: int) -> list[Rect]:
        hits = [r for s, e, r in self.lines if s < end and e > start]
        if not hits:
            return [self.bbox] if self.bbox else []
        return [
            (
                min(r[0] for r in hits),
                min(r[1] for r in hits),
                max(r[2] for r in hits),
                max(r[3] for r in hits),
            )
        ]


def group_segments(
    page: int, page_text: str, segments: list[Segment], first_seq: int
) -> list[Chunk]:
    """Merge consecutive paragraphs up to MAX_WORDS; split any paragraph that is larger."""
    chunks: list[Chunk] = []
    current: list[Segment] = []
    current_words = 0

    def emit(start: int, end: int, rects: list[Rect]) -> None:
        chunks.append(
            Chunk(
                seq=first_seq + len(chunks),
                text=page_text[start:end],
                page=page,
                char_start=start,
                char_end=end,
                bbox=rects,
            )
        )

    def flush() -> None:
        nonlocal current, current_words
        if current:
            emit(current[0].start, current[-1].end, [s.bbox for s in current if s.bbox])
        current, current_words = [], 0

    for seg in segments:
        spans = [m.span() for m in _WORD.finditer(page_text, seg.start, seg.end)]
        if not spans:
            continue
        if len(spans) > MAX_WORDS:
            flush()
            for i in range(0, len(spans), SPLIT_WORDS):
                piece = spans[i : i + SPLIT_WORDS]
                emit(piece[0][0], piece[-1][1], seg.rects_for(piece[0][0], piece[-1][1]))
            continue
        if current_words + len(spans) > MAX_WORDS:
            flush()
        current.append(seg)
        current_words += len(spans)
    flush()
    return chunks
