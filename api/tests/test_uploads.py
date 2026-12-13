"""Upload flow: init -> parts PUT straight to storage -> (resume) -> complete."""

import uuid

import pytest

from app.uploads import MAX_BYTES, PART_SIZE
from tests.conftest import USER_A, USER_B

MB = 1024 * 1024


def init(client, name="report.pdf", size=20 * MB, mime="application/pdf"):
    return client.post("/uploads/init", json={"name": name, "size": size, "mime": mime})


def upload_all_parts(storage, body, size):
    remaining = size
    for part in body["parts"]:
        n = part["part_number"]
        chunk = min(PART_SIZE, remaining)
        storage.put_part(storage_upload_id(storage), n, chunk)
        remaining -= chunk


def storage_upload_id(storage):
    (upload_id,) = storage.uploads.keys()
    return upload_id


# ---------------------------------------------------------------- init


def test_init_creates_file_and_multipart(make_client, storage, db):
    res = init(make_client())
    assert res.status_code == 201, res.text
    body = res.json()

    assert body["part_size"] == PART_SIZE
    assert [p["part_number"] for p in body["parts"]] == [1, 2, 3]  # 20 MB / 8 MB parts
    assert all(p["url"].startswith("https://") for p in body["parts"])

    row = db.execute(
        "select owner_id, status, kind, size_bytes, storage_key, upload_id"
        " from files where id = %s",
        (body["file_id"],),
    ).fetchone()
    owner_id, status, kind, size, key, upload_id = row
    assert owner_id == USER_A.id
    assert (status, kind, size) == ("uploading", "pdf", 20 * MB)
    assert key == f"users/{USER_A.id}/{body['file_id']}/original.pdf"
    assert upload_id in storage.uploads


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("notes.docx", "doc"),
        ("readme.MD", "text"),
        ("a.txt", "text"),
        ("talk.mp4", "video"),
        ("talk.MOV", "video"),
        ("clip.webm", "video"),
        ("song.mp3", "audio"),
    ],
)
def test_init_maps_extension_to_kind(make_client, db, name, kind):
    res = init(make_client(), name=name, size=MB, mime="application/octet-stream")
    assert res.status_code == 201, res.text
    assert db.execute("select kind from files").fetchone()[0] == kind


@pytest.mark.parametrize("name", ["evil.exe", "page.html", "image.svg", "noext", "archive.pdf.zip"])
def test_init_rejects_unsupported_type(make_client, db, name):
    res = init(make_client(), name=name, size=MB)
    assert res.status_code == 415
    assert db.execute("select count(*) from files").fetchone()[0] == 0


def test_init_rejects_file_over_50mb(make_client, db):
    res = init(make_client(), size=MAX_BYTES + 1)
    assert res.status_code == 413
    assert "50 MB" in res.json()["detail"]


def test_init_accepts_exactly_50mb(make_client):
    res = init(make_client(), size=MAX_BYTES)
    assert res.status_code == 201
    assert len(res.json()["parts"]) == 7  # ceil(50 / 8)


def test_init_refuses_upload_past_the_storage_limit(make_client, db):
    # 10 files of 49 MB already stored: 490 MB of the 500 MB allowance.
    for i in range(10):
        db.execute(
            """insert into files (owner_id, name, mime, size_bytes, storage_key, kind, status)
               values (%s, %s, 'application/pdf', %s, %s, 'pdf', 'ready')""",
            (USER_A.id, f"big-{i}.pdf", 49 * MB, f"users/{USER_A.id}/big-{i}"),
        )
    db.commit()
    res = init(make_client(), size=20 * MB)
    assert res.status_code == 413
    assert "490 MB of your 500 MB" in res.json()["detail"]
    assert init(make_client(), size=10 * MB).status_code == 201  # still fits
    assert init(make_client(USER_B), size=50 * MB).status_code == 201  # others unaffected


def test_init_rejects_empty_file(make_client):
    assert init(make_client(), size=0).status_code == 422


def test_init_strips_path_from_name(make_client, db):
    res = init(make_client(), name="../../etc/secret\x00report.pdf")
    assert res.status_code == 201
    name = db.execute("select name from files").fetchone()[0]
    assert "/" not in name and "\x00" not in name and name.endswith(".pdf")


# ---------------------------------------------------------------- resume


def test_parts_lists_uploaded_parts_for_resume(make_client, storage):
    client = make_client()
    body = init(client).json()
    storage.put_part(storage_upload_id(storage), 1, PART_SIZE)

    res = client.get(f"/uploads/{body['file_id']}/parts")
    assert res.status_code == 200
    data = res.json()
    assert data["uploaded"] == [1]
    assert [p["part_number"] for p in data["parts"]] == [1, 2, 3]


def test_parts_hidden_from_other_users(make_client):
    body = init(make_client(USER_A)).json()
    res = make_client(USER_B).get(f"/uploads/{body['file_id']}/parts")
    assert res.status_code == 404


# ---------------------------------------------------------------- complete


def test_complete_queues_file_and_job(make_client, storage, db):
    client = make_client()
    body = init(client, size=20 * MB).json()
    upload_all_parts(storage, body, 20 * MB)

    res = client.post(f"/uploads/{body['file_id']}/complete")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "queued"

    status, upload_id = db.execute(
        "select status, upload_id from files where id = %s", (body["file_id"],)
    ).fetchone()
    assert (status, upload_id) == ("queued", None)
    jobs = db.execute("select status from jobs where file_id = %s", (body["file_id"],)).fetchall()
    assert jobs == [("queued",)]


def test_complete_rejects_missing_parts(make_client, storage, db):
    client = make_client()
    body = init(client, size=20 * MB).json()
    storage.put_part(storage_upload_id(storage), 1, PART_SIZE)

    res = client.post(f"/uploads/{body['file_id']}/complete")
    assert res.status_code == 409
    assert db.execute("select status from files").fetchone()[0] == "uploading"
    assert db.execute("select count(*) from jobs").fetchone()[0] == 0


def test_complete_rejects_real_size_over_limit(make_client, storage, db):
    """The browser declared 49 MB but actually stored more: delete it and reject."""
    client = make_client()
    body = init(client, size=49 * MB).json()
    upload_id = storage_upload_id(storage)
    for part in body["parts"]:
        storage.put_part(upload_id, part["part_number"], PART_SIZE)  # 7 x 8 MB = 56 MB

    res = client.post(f"/uploads/{body['file_id']}/complete")
    assert res.status_code == 413
    key = db.execute("select storage_key from files").fetchone()[0]
    assert storage.object_size(key) is None
    assert db.execute("select status from files").fetchone()[0] == "failed"
    assert db.execute("select count(*) from jobs").fetchone()[0] == 0


def test_complete_by_other_user_is_404(make_client, storage):
    body = init(make_client(USER_A)).json()
    upload_all_parts(storage, body, 20 * MB)
    assert make_client(USER_B).post(f"/uploads/{body['file_id']}/complete").status_code == 404


def test_complete_twice_is_409(make_client, storage):
    client = make_client()
    body = init(client).json()
    upload_all_parts(storage, body, 20 * MB)
    assert client.post(f"/uploads/{body['file_id']}/complete").status_code == 200
    assert client.post(f"/uploads/{body['file_id']}/complete").status_code == 409


def test_unknown_file_id_is_404(make_client):
    assert make_client().post(f"/uploads/{uuid.uuid4()}/complete").status_code == 404


# ---------------------------------------------------------------- abort / list


def test_abort_removes_upload(make_client, storage, db):
    client = make_client()
    body = init(client).json()
    upload_id = storage_upload_id(storage)

    assert client.delete(f"/uploads/{body['file_id']}").status_code == 204
    assert upload_id in storage.aborted
    assert db.execute("select count(*) from files").fetchone()[0] == 0


def test_files_list_shows_only_own_files(make_client):
    init(make_client(USER_A), name="mine.pdf")
    init(make_client(USER_B), name="theirs.pdf")

    res = make_client(USER_A).get("/files")
    assert res.status_code == 200
    names = [f["name"] for f in res.json()["files"]]
    assert names == ["mine.pdf"]
