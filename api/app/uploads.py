"""Resumable direct-to-R2 uploads.

1. POST /uploads/init        validates, creates the file row and the multipart upload,
                             returns presigned URLs for every 8 MB part
2. browser PUTs parts        straight to R2 (never through this API)
3. GET  /uploads/{id}/parts  after a reload or network drop: which parts already
                             arrived, plus fresh URLs
4. POST /uploads/{id}/complete
                             assembles the object, checks its REAL size, queues processing
"""

import math
import unicodedata
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from pydantic import BaseModel, Field

from app.auth import UserDep
from app.config import Settings, get_settings
from app.db import ConnDep
from app.ratelimit import UPLOADS, limit
from app.storage import StorageDep

MAX_BYTES = 50 * 1024 * 1024
PART_SIZE = 8 * 1024 * 1024  # R2 needs equal-sized parts (except the last), min 5 MiB

# extension -> (kind, content type). The client's declared MIME type is never trusted.
ALLOWED: dict[str, tuple[str, str]] = {
    "pdf": ("pdf", "application/pdf"),
    "docx": ("doc", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "txt": ("text", "text/plain; charset=utf-8"),
    "md": ("text", "text/markdown; charset=utf-8"),
    "mp4": ("video", "video/mp4"),
    "mov": ("video", "video/quicktime"),
    "webm": ("video", "video/webm"),
    "mp3": ("audio", "audio/mpeg"),
}

router = APIRouter(prefix="/uploads", tags=["uploads"])
FileId = Annotated[uuid.UUID, Path()]


class InitRequest(BaseModel):
    name: str = Field(min_length=1, max_length=1000)
    size: int = Field(gt=0)
    mime: str | None = None  # informational only


class PartUrl(BaseModel):
    part_number: int
    url: str


class InitResponse(BaseModel):
    file_id: uuid.UUID
    part_size: int
    parts: list[PartUrl]


class PartsResponse(BaseModel):
    part_size: int
    uploaded: list[int]
    parts: list[PartUrl]


class CompleteResponse(BaseModel):
    file_id: uuid.UUID
    status: str


def clean_name(raw: str) -> str:
    """Keep only the base name, drop control characters, cap the length."""
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C").strip()
    if len(base) > 255:
        stem, dot, ext = base.rpartition(".")
        base = (stem[: 254 - len(ext)] + dot + ext) if dot else base[:255]
    return base


def part_urls(storage, key: str, upload_id: str, size: int) -> list[PartUrl]:
    count = math.ceil(size / PART_SIZE)
    return [
        PartUrl(part_number=n, url=storage.presign_part(key, upload_id, n))
        for n in range(1, count + 1)
    ]


def too_large() -> HTTPException:
    return HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Files can be at most 50 MB.")


def check_storage_quota(conn, owner_id, new_bytes: int, limit_mb: int) -> None:
    """Refuse an upload that would take the account past its storage limit."""
    (used,) = conn.execute(
        "select coalesce(sum(size_bytes), 0) from files where owner_id = %s", (owner_id,)
    ).fetchone()
    if used + new_bytes > limit_mb * 1024 * 1024:
        used_mb = used / (1024 * 1024)
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"You've used {used_mb:.0f} MB of your {limit_mb} MB. Delete files to upload more.",
        )


@router.post("/init", status_code=status.HTTP_201_CREATED, dependencies=[limit(UPLOADS)])
def init_upload(
    body: InitRequest,
    user: UserDep,
    conn: ConnDep,
    storage: StorageDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> InitResponse:
    name = clean_name(body.name)
    ext = name.rpartition(".")[2].lower() if "." in name else ""
    if not name or ext not in ALLOWED:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type. Upload PDF, DOCX, TXT, MD, MP4, MOV, WEBM or MP3.",
        )
    if body.size > MAX_BYTES:
        raise too_large()
    check_storage_quota(conn, user.id, body.size, settings.user_storage_limit_mb)

    kind, content_type = ALLOWED[ext]
    file_id = uuid.uuid4()
    key = f"users/{user.id}/{file_id}/original.{ext}"

    upload_id = storage.create_multipart(key, content_type)
    try:
        conn.execute(
            """insert into files
                 (id, owner_id, name, mime, size_bytes, storage_key, upload_id, kind)
               values (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (file_id, user.id, name, content_type, body.size, key, upload_id, kind),
        )
    except Exception:
        storage.abort_multipart(key, upload_id)
        raise

    return InitResponse(
        file_id=file_id,
        part_size=PART_SIZE,
        parts=part_urls(storage, key, upload_id, body.size),
    )


_SELECT_UPLOAD = (
    "select storage_key, upload_id, size_bytes, status from files where id = %s and owner_id = %s"
)
_SELECT_UPLOAD_LOCKED = _SELECT_UPLOAD + " for update"


def _uploading_file(conn, user, file_id, *, lock: bool = False):
    query = _SELECT_UPLOAD_LOCKED if lock else _SELECT_UPLOAD
    row = conn.execute(query, (file_id, user.id)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found.")
    key, upload_id, size, file_status = row
    if file_status != "uploading" or upload_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This upload is already finished.")
    return key, upload_id, size


@router.get("/{file_id}/parts")
def list_parts(file_id: FileId, user: UserDep, conn: ConnDep, storage: StorageDep) -> PartsResponse:
    key, upload_id, size = _uploading_file(conn, user, file_id)
    uploaded = [p.number for p in storage.list_parts(key, upload_id)]
    return PartsResponse(
        part_size=PART_SIZE, uploaded=uploaded, parts=part_urls(storage, key, upload_id, size)
    )


@router.post("/{file_id}/complete")
def complete_upload(
    file_id: FileId, user: UserDep, conn: ConnDep, storage: StorageDep
) -> CompleteResponse:
    key, upload_id, size = _uploading_file(conn, user, file_id, lock=True)

    parts = storage.list_parts(key, upload_id)
    expected = set(range(1, math.ceil(size / PART_SIZE) + 1))
    missing = sorted(expected - {p.number for p in parts})
    if missing:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Upload incomplete: missing parts {missing}."
        )
    # Only the declared parts count; anything extra is ignored by the assembled object.
    parts = [p for p in parts if p.number in expected]

    storage.complete_multipart(key, upload_id, parts)

    # Never trust the declared size: check what R2 actually stored.
    real_size = storage.object_size(key)
    if real_size is None or real_size > MAX_BYTES:
        storage.delete_object(key)
        conn.execute(
            "update files set status = 'failed', upload_id = null, error = %s where id = %s",
            (
                "File is larger than 50 MB." if real_size else "Upload could not be assembled.",
                file_id,
            ),
        )
        conn.commit()
        raise (
            too_large() if real_size else HTTPException(status.HTTP_409_CONFLICT, "Upload failed.")
        )

    conn.execute(
        "update files set status = 'queued', upload_id = null, size_bytes = %s where id = %s",
        (real_size, file_id),
    )
    conn.execute("insert into jobs (file_id, type) values (%s, 'process')", (file_id,))
    return CompleteResponse(file_id=file_id, status="queued")


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def abort_upload(file_id: FileId, user: UserDep, conn: ConnDep, storage: StorageDep) -> Response:
    key, upload_id, _ = _uploading_file(conn, user, file_id, lock=True)
    storage.abort_multipart(key, upload_id)
    conn.execute("delete from files where id = %s", (file_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
