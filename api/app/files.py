"""The signed-in user's files."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.auth import UserDep
from app.db import ConnDep

router = APIRouter(prefix="/files", tags=["files"])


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
