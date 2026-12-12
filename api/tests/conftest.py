"""Shared fixtures: a real Postgres (TEST_DATABASE_URL) and an in-memory storage fake."""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.db import get_conn
from app.main import create_app
from app.migrate import migrate
from app.storage import Part, get_storage

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:54329/sp_test")

# Supabase provides these; a plain Postgres needs stand-ins before the migration runs.
SUPABASE_STUBS = """
do $$ begin
  if not exists (select from pg_roles where rolname = 'anon') then create role anon; end if;
  if not exists (select from pg_roles where rolname = 'authenticated') then
    create role authenticated;
  end if;
end $$;
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key, email text);
create or replace function auth.uid() returns uuid language sql stable
  as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
"""

USER_A = CurrentUser(id=uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001"), email="a@example.com")
USER_B = CurrentUser(id=uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002"), email="b@example.com")


@pytest.fixture(scope="session")
def database():
    try:
        conn = psycopg.connect(TEST_DB, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip(f"No test database at {TEST_DB}")
    with conn:
        conn.execute("drop schema if exists public cascade; create schema public;")
        conn.execute(
            "drop schema if exists auth cascade; drop schema if exists extensions cascade;"
        )
        conn.execute(SUPABASE_STUBS)
    migrate(TEST_DB, log=lambda _msg: None)  # the same runner deployments use
    with psycopg.connect(TEST_DB, autocommit=True) as conn:
        conn.execute(
            "insert into auth.users (id, email) values (%s, %s), (%s, %s)",
            (USER_A.id, USER_A.email, USER_B.id, USER_B.email),
        )
    return TEST_DB


@pytest.fixture
def db(database):
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute(
            "truncate public.jobs, public.chunks, public.files, public.lexemes"
            " restart identity cascade"
        )
        yield conn


class FakeStorage:
    """In-memory stand-in for R2's multipart API."""

    def __init__(self) -> None:
        self.uploads: dict[str, dict] = {}
        self.objects: dict[str, int] = {}
        self.blobs: dict[str, bytes] = {}
        self.aborted: list[str] = []

    def create_multipart(self, key: str, content_type: str) -> str:
        upload_id = f"up-{len(self.uploads) + 1}"
        self.uploads[upload_id] = {"key": key, "content_type": content_type, "parts": {}}
        return upload_id

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str:
        return f"https://r2.test/{key}?uploadId={upload_id}&partNumber={part_number}"

    def list_parts(self, key: str, upload_id: str) -> list[Part]:
        parts = self.uploads[upload_id]["parts"]
        return [Part(number=n, etag=f'"etag-{n}"', size=s) for n, s in sorted(parts.items())]

    def complete_multipart(self, key: str, upload_id: str, parts: list[Part]) -> None:
        upload = self.uploads.pop(upload_id)
        self.objects[key] = sum(upload["parts"][p.number] for p in parts)

    def abort_multipart(self, key: str, upload_id: str) -> None:
        self.uploads.pop(upload_id, None)
        self.aborted.append(upload_id)

    def put_object(self, key: str, data: bytes) -> None:
        self.objects[key] = len(data)
        self.blobs[key] = data

    def upload(self, key: str, src, content_type: str) -> None:
        with open(src, "rb") as f:
            self.put_object(key, f.read())

    def download(self, key: str, dest) -> None:
        with open(dest, "wb") as f:
            f.write(self.blobs[key])

    def object_size(self, key: str) -> int | None:
        return self.objects.get(key)

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    def presign_get(self, key: str, filename: str) -> str:
        return f"https://r2.test/{key}?download={filename}"

    # test helper: what the browser's PUT to a presigned URL would do
    def put_part(self, upload_id: str, number: int, size: int) -> None:
        self.uploads[upload_id]["parts"][number] = size


@pytest.fixture
def storage():
    return FakeStorage()


@pytest.fixture
def make_client(database, storage):
    """Returns a factory: make_client(user) -> TestClient signed in as that user."""
    settings = Settings(
        supabase_url="https://example.supabase.co",
        web_origin="http://localhost:3000",
        database_url=database,
    )

    def factory(user: CurrentUser = USER_A) -> TestClient:
        app = create_app(settings)

        def conn_dep():
            with psycopg.connect(database) as conn:
                yield conn

        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_storage] = lambda: storage
        app.dependency_overrides[get_conn] = conn_dep
        return TestClient(app)

    return factory


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    from app import ratelimit

    for bucket in (ratelimit.SEARCH, ratelimit.UPLOADS):
        bucket._state = {}
