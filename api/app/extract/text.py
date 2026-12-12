"""TXT / MD -> passages split on blank lines, with character offsets into the file."""

import re
from pathlib import Path

from app.extract import ExtractResult, PermanentError, Segment, group_segments

_PARAGRAPH = re.compile(r"\S(?:.*?\S)?(?=\s*\n\s*\n|\s*\Z)", re.S)


def extract_text(path: Path) -> ExtractResult:
    data = path.read_bytes()
    if b"\x00" in data[:8192]:
        raise PermanentError("This doesn't look like a text file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PermanentError("Text files must be UTF-8 encoded.") from exc

    segments = [Segment(m.start(), m.end()) for m in _PARAGRAPH.finditer(text)]
    chunks = group_segments(1, text, segments, 0)
    return ExtractResult(chunks=chunks, page_count=1, page_texts={1: text})
