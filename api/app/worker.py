"""Processing worker: `python -m app.worker`.

Claims one job at a time from the Postgres `jobs` table (FOR UPDATE SKIP LOCKED, so
several workers can run side by side), downloads the file, checks its real type
from its first bytes, extracts located passages in a separate process with a time
limit, and stores them in one transaction.
"""

import json
import logging
import multiprocessing as mp
import signal
import tempfile
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import psycopg

from app.extract import ExtractResult, PermanentError
from app.extract.media import Transcriber, transcribe_media
from app.storage import Storage

log = logging.getLogger("worker")

MAX_ATTEMPTS = 3
JOB_TIMEOUT_S = 10 * 60
STALE_AFTER = "15 minutes"  # a 'running' job older than this belongs to a crashed worker
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
IDLE_SLEEP_S = 2.0

Connect = Callable[[], AbstractContextManager[psycopg.Connection]]
Extract = Callable[[str, Path], ExtractResult]
Convert = Callable[[Path, Path], Path]  # docx -> pdf in a work dir


# --------------------------------------------------------------------------- extraction


def _ocr_languages() -> str:
    import os

    return os.environ.get("OCR_LANGUAGES", "eng")


def extract_file(kind: str, path: str) -> ExtractResult:
    """Runs inside the child process."""
    if kind == "pdf":
        from app.extract.pdf import extract_pdf

        return extract_pdf(Path(path), ocr_languages=_ocr_languages())
    if kind == "text":
        from app.extract.text import extract_text

        return extract_text(Path(path))
    raise PermanentError(f"Processing for {kind} files isn't available yet.")


def _limit_memory() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except (ImportError, ValueError, OSError):
        pass  # not enforceable on this OS (e.g. macOS); the container limit still applies


def run_extractor(
    kind: str, path: Path, timeout: float = JOB_TIMEOUT_S, target=extract_file
) -> ExtractResult:
    """Parse in a separate process so a hostile or huge file can't hang or bloat the worker."""
    ctx = mp.get_context("spawn")
    with ctx.Pool(1, initializer=_limit_memory, maxtasksperchild=1) as pool:
        try:
            return pool.apply_async(target, (kind, str(path))).get(timeout)
        except mp.TimeoutError as exc:
            raise TimeoutError("Processing took too long.") from exc
        # leaving the `with` terminates the child, even if it is still running


# --------------------------------------------------------------------------- file type check

_TYPE_CHECKS: dict[str, Callable[[bytes], bool]] = {
    "pdf": lambda h: b"%PDF-" in h[:1024],
    "doc": lambda h: h.startswith(b"PK\x03\x04"),
    "text": lambda h: True,  # the text extractor rejects binary content itself
    "video": lambda h: (
        h[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free") or h.startswith(b"\x1a\x45\xdf\xa3")
    ),
    "audio": lambda h: (
        h.startswith(b"ID3") or (len(h) > 1 and h[0] == 0xFF and h[1] & 0xE0 == 0xE0)
    ),
}


def check_type(kind: str, path: Path) -> None:
    """Never trust the extension or the browser's MIME type: look at the bytes."""
    with open(path, "rb") as f:
        head = f.read(2048)
    if not _TYPE_CHECKS[kind](head):
        raise PermanentError("The file's contents don't match its type.")


# --------------------------------------------------------------------------- job handling

_CLAIM = f"""
update jobs set status = 'running', attempts = attempts + 1, locked_at = now()
 where id = (
   select id from jobs
    where (status = 'queued' and run_after <= now())
       or (status = 'running' and locked_at < now() - interval '{STALE_AFTER}')
    order by run_after
    for update skip locked
    limit 1)
returning id, file_id, attempts
"""  # noqa: S608 (constant interpolation)

_COPY_CHUNKS = (
    "copy chunks (file_id, owner_id, seq, text, page, char_start, char_end, bbox, t_start, t_end)"
    " from stdin"
)


def _fail(connect: Connect, job_id: int, file_id, message: str, detail: str) -> None:
    with connect() as conn:
        conn.execute(
            "update jobs set status = 'failed', locked_at = null, last_error = %s where id = %s",
            (detail[:2000], job_id),
        )
        conn.execute(
            "update files set status = 'failed', error = %s where id = %s", (message, file_id)
        )


def _retry_later(connect: Connect, job_id: int, file_id, attempts: int, detail: str) -> None:
    with connect() as conn:
        conn.execute(
            """update jobs set status = 'queued', locked_at = null, last_error = %s,
                      run_after = now() + interval '30 seconds' * power(4, %s - 1)
                where id = %s""",
            (detail[:2000], attempts, job_id),
        )
        conn.execute("update files set status = 'queued' where id = %s", (file_id,))


def _store(
    connect: Connect,
    job_id: int,
    file_id,
    owner_id,
    result: ExtractResult,
    viewer_key: str | None = None,
) -> None:
    with connect() as conn:  # one transaction: readers never see half a file
        conn.execute("delete from chunks where file_id = %s", (file_id,))
        with conn.cursor().copy(_COPY_CHUNKS) as copy:
            for c in result.chunks:
                copy.write_row(
                    (
                        file_id,
                        owner_id,
                        c.seq,
                        c.text,
                        c.page,
                        c.char_start,
                        c.char_end,
                        json.dumps(c.bbox) if c.bbox else None,
                        c.t_start,
                        c.t_end,
                    )
                )
        conn.execute(
            """update files set status = 'ready', error = null, page_count = %s, duration_s = %s,
                      viewer_key = coalesce(%s, viewer_key)
                where id = %s""",
            (result.page_count, result.duration_s, viewer_key, file_id),
        )
        conn.execute(
            "update jobs set status = 'done', locked_at = null, last_error = null where id = %s",
            (job_id,),
        )


def _default_convert(src: Path, work: Path) -> Path:
    from app.extract.docx import convert_docx

    return convert_docx(src, work)


def run_once(
    connect: Connect,
    storage: Storage,
    *,
    extract: Extract = run_extractor,
    convert: Convert = _default_convert,
    transcribe: Transcriber | None = None,
) -> bool:
    """Process at most one job. Returns False when there was nothing to do."""
    with connect() as conn:
        job = conn.execute(_CLAIM).fetchone()
        if job is None:
            return False
        job_id, file_id, attempts = job
        info = conn.execute(
            "update files set status = 'processing' where id = %s"
            " returning owner_id, storage_key, kind",
            (file_id,),
        ).fetchone()
    if info is None:  # file deleted meanwhile; its job went with it
        return True
    owner_id, key, kind = info
    log.info("job %s: %s file %s (attempt %s)", job_id, kind, file_id, attempts)

    try:
        viewer_key = None
        with tempfile.TemporaryDirectory(prefix="sp-") as tmp:
            work = Path(tmp)
            path = work / "original"
            storage.download(key, str(path))
            check_type(kind, path)
            if kind == "doc":
                # Word -> PDF once; the PDF is what the viewer shows and what gets indexed,
                # so page numbers in results match the page the viewer opens.
                pdf = convert(path, work)
                viewer_key = key.rsplit("/", 1)[0] + "/viewer.pdf"
                storage.upload(viewer_key, str(pdf), "application/pdf")
                result = extract("pdf", pdf)
            elif kind in ("video", "audio"):
                if transcribe is None:
                    raise PermanentError("Transcription isn't set up yet.")
                result = transcribe_media(path, work, transcribe)
            else:
                result = extract(kind, path)
        _store(connect, job_id, file_id, owner_id, result, viewer_key)
        log.info("job %s: ready, %s chunks", job_id, len(result.chunks))
    except psycopg.errors.ForeignKeyViolation:
        log.info("job %s: file was deleted while processing", job_id)
    except PermanentError as exc:
        log.info("job %s: failed: %s", job_id, exc)
        _fail(connect, job_id, file_id, str(exc), str(exc))
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        if attempts >= MAX_ATTEMPTS:
            log.warning("job %s: giving up after %s attempts: %s", job_id, attempts, detail)
            _fail(
                connect,
                job_id,
                file_id,
                "Processing failed. Delete the file and try again.",
                detail,
            )
        else:
            log.warning("job %s: will retry: %s", job_id, detail)
            _retry_later(connect, job_id, file_id, attempts, detail)
    return True


# --------------------------------------------------------------------------- entry point


def main() -> None:
    from app.config import get_settings
    from app.db import open_pool
    from app.observability import configure_logging, init_error_tracking
    from app.storage import get_storage
    from app.transcribe import GroqTranscriber

    settings = get_settings()
    configure_logging(settings)
    init_error_tracking(settings, "worker")
    import os

    os.environ.setdefault("OCR_LANGUAGES", settings.ocr_languages)
    if settings.soffice_bin:
        os.environ.setdefault("SOFFICE_BIN", settings.soffice_bin)
    pool = open_pool(settings.database_url)
    storage = get_storage()
    transcriber = GroqTranscriber(settings.groq_api_key, settings.groq_model)
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        log.info("stopping after the current job")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("worker started")
    while not stopping:
        try:
            if not run_once(pool.connection, storage, transcribe=transcriber):
                time.sleep(IDLE_SLEEP_S)
        except Exception:
            log.exception("worker loop error")
            time.sleep(5)
    pool.close()


if __name__ == "__main__":
    main()
