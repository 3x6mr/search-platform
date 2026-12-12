"""Word documents, video/audio transcription and OCR."""

import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path

import httpx
import psycopg
import pymupdf
import pytest

from app import worker
from app.extract import PermanentError
from app.extract import media as media_mod
from app.extract.docx import convert_docx, find_soffice
from app.extract.media import extract_audio_pieces, group_timed, transcribe_media
from app.extract.pdf import extract_pdf
from app.transcribe import GroqTranscriber, TranscriptionError
from tests.conftest import USER_A, USER_B

has_ffmpeg = shutil.which("ffmpeg") is not None
has_soffice = find_soffice() is not None
has_tesseract = shutil.which("tesseract") is not None


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args], check=True)


def seg(start, end, text, **kw):
    return {"start": start, "end": end, "text": text, **kw}


# ------------------------------------------------------------------ timed chunking


def test_group_timed_makes_15_to_30_second_passages():
    segments = [seg(i * 6, i * 6 + 6, f"sentence {i}") for i in range(10)]  # 60 s of 6 s segments
    chunks = group_timed(segments)
    assert [c.seq for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert c.page is None and c.t_start is not None and c.t_end > c.t_start
        assert c.t_end - c.t_start <= 30
    assert chunks[0].t_start == 0 and chunks[-1].t_end == 60
    assert " ".join(c.text for c in chunks).split() == " ".join(s["text"] for s in segments).split()


def test_group_timed_drops_hallucinated_silence():
    chunks = group_timed(
        [
            seg(0, 5, "real words here"),
            seg(5, 30, "Thank you.", no_speech_prob=0.95, avg_logprob=-1.5),
            seg(30, 35, ""),
        ]
    )
    assert [c.text for c in chunks] == ["real words here"]


@pytest.mark.skipif(not has_ffmpeg, reason="ffmpeg not installed")
def test_long_audio_is_split_and_timestamps_stay_absolute(tmp_path, monkeypatch):
    monkeypatch.setattr(media_mod, "PIECE_SECONDS", 2)
    src = tmp_path / "talk.mp4"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=5", "-c:a", "aac", str(src))

    seen = []

    def fake(piece: Path):
        seen.append(piece.name)
        return [seg(0.5, 1.5, f"words from {piece.stem}")]

    result = transcribe_media(src, tmp_path, fake)
    assert len(seen) == 3  # 5 s in 2 s pieces
    # Three short segments merge into one passage spanning all pieces: offsets were added.
    assert result.chunks[0].t_start == 0.5
    assert result.chunks[-1].t_end >= 4.5
    assert 4.5 < result.duration_s < 5.5


@pytest.mark.skipif(not has_ffmpeg, reason="ffmpeg not installed")
def test_video_without_audio_fails_clearly(tmp_path):
    src = tmp_path / "silent.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=5", str(src))
    with pytest.raises(PermanentError, match="no audio"):
        extract_audio_pieces(src, tmp_path)


# ------------------------------------------------------------------ Groq client


def transcriber(handler, key="gsk_test"):
    return GroqTranscriber(
        key, "whisper-large-v3-turbo", httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_groq_parses_segments_and_sends_verbose_json(tmp_path):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"ID3fake")
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.content
        return httpx.Response(
            200, json={"segments": [{"start": 0, "end": 2.5, "text": " Hi", "id": 0}]}
        )

    assert transcriber(handler)(audio) == [
        {"start": 0, "end": 2.5, "text": " Hi", "no_speech_prob": None, "avg_logprob": None}
    ]
    assert seen["auth"] == "Bearer gsk_test"
    assert b"verbose_json" in seen["body"] and b"whisper-large-v3-turbo" in seen["body"]


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (429, TranscriptionError),
        (503, TranscriptionError),
        (401, TranscriptionError),
        (400, PermanentError),
    ],
)
def test_groq_errors_are_classified(tmp_path, code, error):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    with pytest.raises(error):
        transcriber(lambda r: httpx.Response(code, json={}))(audio)


def test_groq_missing_key_is_reported(tmp_path):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    with pytest.raises(PermanentError, match="Groq API key"):
        transcriber(lambda r: httpx.Response(200), key="")(audio)


# ------------------------------------------------------------------ DOCX


def minimal_docx(path: Path, paragraphs: list[str]) -> Path:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
    return path


@pytest.mark.skipif(not has_soffice, reason="LibreOffice not installed")
def test_docx_converts_to_pdf_with_searchable_pages(tmp_path):
    src = minimal_docx(
        tmp_path / "memo.docx", ["Board memo about the Café expansion.", "Second paragraph."]
    )
    work = tmp_path / "work"
    work.mkdir()
    pdf = convert_docx(src, work)
    result = extract_pdf(pdf, ocr_languages=None)
    assert result.page_count >= 1
    assert any("Café expansion" in c.text and c.page == 1 for c in result.chunks)


@pytest.mark.skipif(not has_soffice, reason="LibreOffice not installed")
def test_broken_docx_fails_permanently(tmp_path):
    src = tmp_path / "bad.docx"
    src.write_bytes(b"PK\x03\x04 not really a zip")
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(PermanentError):
        convert_docx(src, work)


# ------------------------------------------------------------------ OCR


@pytest.mark.skipif(not has_tesseract, reason="Tesseract not installed")
def test_scanned_page_is_read_with_ocr_and_keeps_rectangles(tmp_path):
    # Render text to an image, then build a PDF that contains only that image.
    src = pymupdf.open()
    src.new_page().insert_textbox(
        pymupdf.Rect(72, 72, 540, 300), "Scanned invoice total amount due", fontsize=22
    )
    pix = src[0].get_pixmap(dpi=150)
    scanned = pymupdf.open()
    page = scanned.new_page()
    page.insert_image(page.rect, pixmap=pix)
    path = tmp_path / "scan.pdf"
    scanned.save(path)

    without = extract_pdf(path, ocr_languages=None)
    assert without.pages_without_text == [1] and without.chunks == []

    result = extract_pdf(path, ocr_languages="eng")
    assert result.ocr_pages == [1]
    text = " ".join(c.text for c in result.chunks).lower()
    assert "invoice" in text and "amount" in text
    assert all(c.bbox for c in result.chunks)


# ------------------------------------------------------------------ worker + API


@pytest.fixture
def connect(database):
    return lambda: psycopg.connect(database)


def add_file(db, storage, data: bytes, kind: str, ext: str) -> uuid.UUID:
    file_id = uuid.uuid4()
    key = f"users/{USER_A.id}/{file_id}/original.{ext}"
    storage.put_object(key, data)
    db.execute(
        """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status)
           values (%s, %s, %s, 'x', %s, %s, %s, 'queued')""",
        (file_id, USER_A.id, f"f.{ext}", len(data), key, kind),
    )
    db.execute("insert into jobs (file_id) values (%s)", (file_id,))
    return file_id


@pytest.mark.skipif(not has_ffmpeg, reason="ffmpeg not installed")
def test_worker_transcribes_audio_into_timed_chunks(db, storage, connect, tmp_path):
    src = tmp_path / "a.mp3"
    ffmpeg("-f", "lavfi", "-i", "sine=duration=3", "-c:a", "libmp3lame", str(src))
    file_id = add_file(db, storage, src.read_bytes(), "audio", "mp3")

    def fake(piece):
        return [seg(0.0, 1.2, "hello there"), seg(1.2, 2.8, "general kenobi")]

    worker.run_once(connect, storage, transcribe=fake)

    status, duration = db.execute(
        "select status, duration_s from files where id = %s", (file_id,)
    ).fetchone()
    assert status == "ready" and 2.5 < float(duration) < 3.5
    rows = db.execute(
        "select t_start, t_end, text, page from chunks where file_id = %s order by seq", (file_id,)
    ).fetchall()
    assert rows and rows[0][3] is None and float(rows[0][0]) == 0.0
    assert "general kenobi" in " ".join(r[2] for r in rows)


def test_worker_converts_docx_and_stores_viewer_pdf(db, storage, connect, tmp_path):
    file_id = add_file(db, storage, b"PK\x03\x04 docx bytes", "doc", "docx")

    def fake_convert(src, work):
        pdf = work / "out.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Converted memo text")
        doc.save(pdf)
        return pdf

    worker.run_once(
        connect, storage, convert=fake_convert, extract=lambda k, p: worker.extract_file(k, str(p))
    )

    status, viewer_key = db.execute(
        "select status, viewer_key from files where id = %s", (file_id,)
    ).fetchone()
    assert status == "ready" and viewer_key.endswith("/viewer.pdf")
    assert storage.blobs[viewer_key].startswith(b"%PDF")
    assert db.execute("select page from chunks where file_id = %s", (file_id,)).fetchone() == (1,)


def test_transcript_endpoint_orders_lines_and_is_owner_only(make_client, db):
    file_id = uuid.uuid4()
    db.execute(
        """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status)
           values (%s, %s, 'v.mp4', 'video/mp4', 10, %s, 'video', 'ready')""",
        (file_id, USER_A.id, f"users/{USER_A.id}/{file_id}/original.mp4"),
    )
    for seq, (start, text) in enumerate([(0, "first"), (20, "second")]):
        db.execute(
            """insert into chunks (file_id, owner_id, seq, text, t_start, t_end)
               values (%s, %s, %s, %s, %s, %s)""",
            (file_id, USER_A.id, seq, text, start, start + 20),
        )
    body = make_client().get(f"/files/{file_id}/transcript").json()
    assert [(line["t_start"], line["text"]) for line in body["lines"]] == [
        (0.0, "first"),
        (20.0, "second"),
    ]
    assert make_client(USER_B).get(f"/files/{file_id}/transcript").status_code == 404


def test_retry_requeues_only_failed_files(make_client, db):
    file_id = uuid.uuid4()
    db.execute(
        """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status, error)
           values (%s, %s, 'x.pdf', 'application/pdf', 10, %s, 'pdf', 'failed', 'boom')""",
        (file_id, USER_A.id, f"users/{USER_A.id}/{file_id}/original.pdf"),
    )
    assert make_client(USER_B).post(f"/files/{file_id}/retry").status_code == 404
    assert make_client().post(f"/files/{file_id}/retry").status_code == 200
    assert db.execute("select status, error from files").fetchone() == ("queued", None)
    assert db.execute("select count(*) from jobs where file_id = %s", (file_id,)).fetchone() == (1,)
    assert make_client().post(f"/files/{file_id}/retry").status_code == 409


def test_passage_cut_from_a_large_block_highlights_only_its_lines(tmp_path):
    # One block of ~400 words (like LibreOffice output without paragraph spacing).
    doc = pymupdf.open()
    page = doc.new_page()
    words = " ".join(f"word{i}" for i in range(400))
    page.insert_textbox(pymupdf.Rect(50, 40, 560, 800), words, fontsize=9)
    path = tmp_path / "big.pdf"
    doc.save(path)

    chunks = extract_pdf(path, ocr_languages=None).chunks
    assert len(chunks) >= 3  # split into ~120-word pieces
    heights = [c.bbox[0][3] - c.bbox[0][1] for c in chunks]
    tops = [c.bbox[0][1] for c in chunks]
    assert tops == sorted(tops) and len(set(tops)) == len(tops)  # each lower than the last
    block_height = max(c.bbox[0][3] for c in chunks) - min(tops)
    assert all(h < block_height * 0.5 for h in heights)


def test_hyphenated_line_breaks_are_joined(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "The important infor-")
    page.insert_text((72, 84), "mation arrives today.")
    path = tmp_path / "h.pdf"
    doc.save(path)
    text = " ".join(c.text for c in extract_pdf(path, ocr_languages=None).chunks)
    assert "information arrives" in text
