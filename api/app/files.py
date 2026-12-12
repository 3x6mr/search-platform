"""The signed-in user's files: list, detail (with a short-lived URL), passage location, delete."""

import logging
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Response, status
from pydantic import BaseModel

from app.auth import UserDep
from app.db import ConnDep
from app.storage import StorageDep

log = logging.getLogger("files")
router = APIRouter(prefix="/files", tags=["files"])
FileId = Annotated[uuid.UUID, Path()]


class FileOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    status: str
    size_bytes: int
    error: str | None
    created_at: datetime


class FileList(BaseModel):
    files: list[FileOut]


class FileDetail(FileOut):
    page_count: int | None
    duration_s: float | None
    url: str | None  # signed, expires after a few minutes


class ChunkLocation(BaseModel):
    id: int
    page: int | None
    char_start: int | None
    char_end: int | None
    bbox: list[list[float]] | None
    t_start: float | None
    t_end: float | None
    text: str


def not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "File not found.")


@router.get("")
def list_files(user: UserDep, conn: ConnDep, limit: int = Query(50, ge=1, le=200)) -> FileList:
    rows = conn.execute(
        """select id, name, kind, status, size_bytes, error, created_at
             from files where owner_id = %s
            order by created_at desc limit %s""",
        (user.id, limit),
    ).fetchall()
    cols = FileOut.model_fields.keys()
    return FileList(files=[FileOut(**dict(zip(cols, r, strict=True))) for r in rows])


@router.get("/{file_id}")
def file_detail(file_id: FileId, user: UserDep, conn: ConnDep, storage: StorageDep) -> FileDetail:
    row = conn.execute(
        """select id, name, kind, status, size_bytes, error, created_at, page_count, duration_s,
                  coalesce(viewer_key, storage_key)
             from files where id = %s and owner_id = %s""",
        (file_id, user.id),
    ).fetchone()
    if row is None:
        raise not_found()
    *fields, key = row
    detail = dict(
        zip(list(FileOut.model_fields) + ["page_count", "duration_s"], fields, strict=True)
    )
    if detail["duration_s"] is not None:
        detail["duration_s"] = float(detail["duration_s"])
    url = storage.presign_get(key, detail["name"]) if detail["status"] != "uploading" else None
    return FileDetail(**detail, url=url)


@router.get("/{file_id}/chunks/{chunk_id}")
def chunk_location(file_id: FileId, chunk_id: int, user: UserDep, conn: ConnDep) -> ChunkLocation:
    row = conn.execute(
        """select id, page, char_start, char_end, bbox, t_start, t_end, text
             from chunks where id = %s and file_id = %s and owner_id = %s""",
        (chunk_id, file_id, user.id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Passage not found.")
    loc = dict(zip(ChunkLocation.model_fields, row, strict=True))
    for k in ("t_start", "t_end"):
        if loc[k] is not None:
            loc[k] = float(loc[k])
    return ChunkLocation(**loc)


class TranscriptLine(BaseModel):
    id: int
    t_start: float
    t_end: float
    text: str


class Transcript(BaseModel):
    lines: list[TranscriptLine]


@router.get("/{file_id}/transcript")
def transcript(file_id: FileId, user: UserDep, conn: ConnDep) -> Transcript:
    """The timed passages of a video/audio file, in order, for the transcript panel."""
    if not conn.execute(
        "select 1 from files where id = %s and owner_id = %s", (file_id, user.id)
    ).fetchone():
        raise not_found()
    rows = conn.execute(
        """select id, t_start, t_end, text from chunks
            where file_id = %s and owner_id = %s and t_start is not null
            order by seq limit 5000""",
        (file_id, user.id),
    ).fetchall()
    return Transcript(
        lines=[
            TranscriptLine(id=r[0], t_start=float(r[1]), t_end=float(r[2]), text=r[3]) for r in rows
        ]
    )


@router.post("/{file_id}/retry")
def retry(file_id: FileId, user: UserDep, conn: ConnDep) -> dict[str, str]:
    """Queue a failed file for processing again."""
    row = conn.execute(
        """update files set status = 'queued', error = null
            where id = %s and owner_id = %s and status = 'failed' returning id""",
        (file_id, user.id),
    ).fetchone()
    if row is None:
        exists = conn.execute(
            "select 1 from files where id = %s and owner_id = %s", (file_id, user.id)
        ).fetchone()
        if not exists:
            raise not_found()
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed files can be retried.")
    conn.execute("insert into jobs (file_id) values (%s)", (file_id,))
    return {"status": "queued"}


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: FileId, user: UserDep, conn: ConnDep, storage: StorageDep) -> Response:
    row = conn.execute(
        """delete from files where id = %s and owner_id = %s
           returning storage_key, viewer_key, upload_id""",
        (file_id, user.id),
    ).fetchone()
    if row is None:
        raise not_found()
    conn.commit()  # chunks and jobs go with the row (on delete cascade)

    key, viewer_key, upload_id = row
    try:
        if upload_id:
            storage.abort_multipart(key, upload_id)
        storage.delete_object(key)
        if viewer_key:
            storage.delete_object(viewer_key)
    except Exception:  # the row is gone; a leftover object is only a cost, never a leak
        log.exception("could not delete objects for file %s", file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
