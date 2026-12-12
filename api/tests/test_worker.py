"""Worker: claim a job, download, check the bytes, extract, store chunks atomically."""

import uuid

import psycopg
import pymupdf
import pytest

from app import worker
from app.extract import PermanentError
from tests.conftest import USER_A


@pytest.fixture
def connect(database):
    return lambda: psycopg.connect(database)


def pdf_bytes(*pages: str) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 750), text, fontsize=10)
    return doc.tobytes()


def add_file(db, storage, data: bytes, kind="pdf", name="doc.pdf") -> uuid.UUID:
    file_id = uuid.uuid4()
    key = f"users/{USER_A.id}/{file_id}/original.{name.rsplit('.', 1)[1]}"
    storage.put_object(key, data)
    db.execute(
        """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status)
           values (%s, %s, %s, 'x', %s, %s, %s, 'queued')""",
        (file_id, USER_A.id, name, len(data), key, kind),
    )
    db.execute("insert into jobs (file_id) values (%s)", (file_id,))
    return file_id


def inline(kind, path):  # run extraction in-process for tests
    return worker.extract_file(kind, str(path))


def file_row(db, file_id):
    return db.execute(
        "select status, error, page_count from files where id = %s", (file_id,)
    ).fetchone()


def job_row(db, file_id):
    return db.execute(
        "select status, attempts, last_error, run_after > now() from jobs where file_id = %s",
        (file_id,),
    ).fetchone()


def test_no_job_returns_false(db, storage, connect):
    assert worker.run_once(connect, storage, extract=inline) is False


def test_pdf_becomes_ready_with_located_chunks(db, storage, connect):
    file_id = add_file(db, storage, pdf_bytes("Hello searchable world.", "Second page text here."))

    assert worker.run_once(connect, storage, extract=inline) is True

    assert file_row(db, file_id) == ("ready", None, 2)
    assert job_row(db, file_id)[0] == "done"
    chunks = db.execute(
        "select owner_id, page, text, bbox from chunks where file_id = %s order by seq", (file_id,)
    ).fetchall()
    assert [(c[1], c[2]) for c in chunks] == [
        (1, "Hello searchable world."),
        (2, "Second page text here."),
    ]
    assert all(c[0] == USER_A.id and c[3] for c in chunks)


def test_text_file_becomes_ready(db, storage, connect):
    file_id = add_file(db, storage, b"Para one.\n\nPara two.", kind="text", name="n.md")
    worker.run_once(connect, storage, extract=inline)
    assert file_row(db, file_id)[0] == "ready"


def test_reprocessing_replaces_chunks(db, storage, connect):
    file_id = add_file(db, storage, pdf_bytes("Only once."))
    worker.run_once(connect, storage, extract=inline)
    db.execute("insert into jobs (file_id) values (%s)", (file_id,))
    worker.run_once(connect, storage, extract=inline)
    count = db.execute("select count(*) from chunks where file_id = %s", (file_id,)).fetchone()
    assert count == (1,)


def test_bytes_not_matching_type_fail_permanently(db, storage, connect):
    file_id = add_file(db, storage, b"PK\x03\x04 this is a zip, not a pdf")
    worker.run_once(connect, storage, extract=inline)

    status, error, _ = file_row(db, file_id)
    assert status == "failed" and "match its type" in error
    assert job_row(db, file_id)[:2] == ("failed", 1)


def test_corrupt_pdf_fails_without_retry(db, storage, connect):
    file_id = add_file(db, storage, b"%PDF-1.4\n" + b"\0" * 4096)
    worker.run_once(connect, storage, extract=inline)
    assert file_row(db, file_id)[:2] == ("failed", "Could not read this PDF.")
    assert job_row(db, file_id)[:2] == ("failed", 1)


def test_transient_error_retries_with_backoff_then_fails(db, storage, connect):
    file_id = add_file(db, storage, pdf_bytes("x"))

    def flaky(kind, path):
        raise OSError("disk hiccup")

    worker.run_once(connect, storage, extract=flaky)
    status, attempts, last_error, delayed = job_row(db, file_id)
    assert (status, attempts, delayed) == ("queued", 1, True)
    assert "disk hiccup" in last_error
    assert file_row(db, file_id)[0] == "queued"

    for _ in range(worker.MAX_ATTEMPTS - 1):
        db.execute("update jobs set run_after = now() where file_id = %s", (file_id,))
        worker.run_once(connect, storage, extract=flaky)

    assert job_row(db, file_id)[:2] == ("failed", worker.MAX_ATTEMPTS)
    status, error, _ = file_row(db, file_id)
    assert status == "failed" and "try again" in error.lower()


def test_delayed_job_is_not_claimed_early(db, storage, connect):
    file_id = add_file(db, storage, pdf_bytes("x"))
    db.execute(
        "update jobs set run_after = now() + interval '1 hour' where file_id = %s", (file_id,)
    )
    assert worker.run_once(connect, storage, extract=inline) is False


def test_stale_running_job_is_reclaimed(db, storage, connect):
    file_id = add_file(db, storage, pdf_bytes("Recovered."))
    db.execute(
        "update jobs set status = 'running', locked_at = now() - interval '1 hour'"
        " where file_id = %s",
        (file_id,),
    )
    assert worker.run_once(connect, storage, extract=inline) is True
    assert file_row(db, file_id)[0] == "ready"


def test_unsupported_kind_fails_clearly(db, storage, connect):
    file_id = add_file(
        db, storage, b"\x00\x00\x00\x18ftypmp42" + b"\0" * 64, kind="video", name="v.mp4"
    )
    worker.run_once(connect, storage, extract=inline)
    status, error, _ = file_row(db, file_id)
    assert status == "failed" and "isn't set up yet" in error  # no transcriber configured


def _slow(kind, path):  # module-level so the child process can import it
    import time

    time.sleep(30)


def test_timeout_in_subprocess_is_reported(tmp_path):
    with pytest.raises(TimeoutError):
        worker.run_extractor("pdf", tmp_path / "x", timeout=1, target=_slow)


def test_extract_file_rejects_unknown_kind(tmp_path):
    with pytest.raises(PermanentError):
        worker.extract_file("video", str(tmp_path / "x"))
