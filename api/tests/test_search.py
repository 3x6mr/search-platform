"""Search, file detail and delete: precise, owner-scoped, safe to render."""

import json
import uuid

import pytest

from tests.conftest import USER_A, USER_B


@pytest.fixture
def add(db, storage):
    """add(user, name, kind, [(page, text), ...]) -> file_id, with chunks stored ready."""

    def _add(user, name, chunks, kind="pdf", status="ready"):
        file_id = uuid.uuid4()
        key = f"users/{user.id}/{file_id}/original.pdf"
        storage.put_object(key, b"%PDF-1.4 test")
        db.execute(
            """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status,
                                  page_count)
               values (%s, %s, %s, 'application/pdf', 10, %s, %s, %s, %s)""",
            (file_id, user.id, name, key, kind, status, max((p for p, _ in chunks), default=1)),
        )
        for seq, (page, text) in enumerate(chunks):
            db.execute(
                """insert into chunks
                     (file_id, owner_id, seq, text, page, char_start, char_end, bbox)
                   values (%s, %s, %s, %s, %s, 0, %s, %s)""",
                (file_id, user.id, seq, text, page, len(text), json.dumps([[0.1, 0.2, 0.9, 0.3]])),
            )
        return file_id

    return _add


def search(client, **params):
    res = client.get("/search", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def hits(passage) -> list[str]:
    return [s["text"] for s in passage["snippet"] if s["hit"]]


def test_phrase_search_returns_exact_passage_and_page(make_client, add):
    file_id = add(
        USER_A,
        "report.pdf",
        [(1, "Intro text about nothing."), (7, "The quarterly revenue grew by ten percent.")],
    )
    body = search(make_client(), q='"quarterly revenue"')

    assert body["fuzzy"] is False
    (result,) = body["results"]
    assert result["file"]["id"] == str(file_id)
    (passage,) = result["passages"]
    assert passage["page"] == 7
    assert hits(passage) == ["quarterly", "revenue"]
    assert "quarterly revenue grew" in "".join(s["text"] for s in passage["snippet"])


def test_phrase_requires_words_in_order(make_client, add):
    add(USER_A, "a.pdf", [(1, "revenue was quarterly")])
    assert search(make_client(), q='"quarterly revenue"')["results"] == []


def test_accents_are_ignored_but_shown(make_client, add):
    add(USER_A, "fr.pdf", [(2, "Le Café Résumé est prêt.")])
    (result,) = search(make_client(), q="cafe resume")["results"]
    assert hits(result["passages"][0]) == ["Café", "Résumé"]


def test_arabic_text_is_searchable(make_client, add):
    add(USER_A, "ar.pdf", [(1, "مرحبا بالعالم العربي")])
    assert len(search(make_client(), q="العربي")["results"]) == 1


def test_users_never_see_each_others_results(make_client, add):
    add(USER_B, "secret.pdf", [(1, "confidential merger plans")])
    assert search(make_client(USER_A), q="merger")["results"] == []
    assert len(search(make_client(USER_B), q="merger")["results"]) == 1


def test_at_most_three_passages_per_file(make_client, add):
    add(USER_A, "big.pdf", [(i, f"apollo mission log entry {i}") for i in range(1, 11)])
    add(USER_A, "small.pdf", [(1, "apollo")])
    results = search(make_client(), q="apollo")["results"]
    assert len(results) == 2
    assert max(len(r["passages"]) for r in results) == 3


def test_exclude_and_or_operators(make_client, add):
    add(USER_A, "a.pdf", [(1, "solar power plant")])
    add(USER_A, "b.pdf", [(1, "solar wind storm")])
    names = lambda body: sorted(r["file"]["name"] for r in body["results"])  # noqa: E731
    assert names(search(make_client(), q="solar -wind")) == ["a.pdf"]
    assert names(search(make_client(), q="plant or storm")) == ["a.pdf", "b.pdf"]


def test_type_filter(make_client, add):
    add(USER_A, "a.pdf", [(1, "shared word")])
    add(USER_A, "b.md", [(1, "shared word")], kind="text")
    results = search(make_client(), q="shared", type="text")["results"]
    assert [r["file"]["name"] for r in results] == ["b.md"]


def test_typo_is_corrected_from_the_users_own_words(make_client, add):
    add(USER_A, "a.pdf", [(3, "Full text search engines rank documents.")])
    body = search(make_client(), q="serch engnes")
    assert body["fuzzy"] is True and body["corrected"] == "search engines"
    (result,) = body["results"]
    assert result["passages"][0]["page"] == 3
    assert hits(result["passages"][0]) == ["search", "engines"]


def test_typo_correction_never_uses_another_users_words(make_client, add):
    add(USER_B, "secret.pdf", [(1, "confidential merger codename halcyon")])
    add(USER_A, "mine.pdf", [(1, "ordinary words only")])
    body = search(make_client(USER_A), q="halcyn")
    assert body["results"] == [] and body["corrected"] is None


def test_nonsense_is_not_corrected_into_unrelated_words(make_client, add):
    add(USER_A, "a.pdf", [(1, "the word inexistent appears here")])
    body = search(make_client(), q="xqzvbnonexistent")
    assert body["results"] == [] and body["corrected"] is None


def test_correct_words_are_not_changed(make_client, add):
    add(USER_A, "a.pdf", [(1, "alpha beta")])
    body = search(make_client(), q="alpha gamma")  # gamma is nowhere: no rewrite to junk
    assert body["results"] == [] and body["fuzzy"] is False


def test_markup_in_documents_is_returned_as_plain_text(make_client, add):
    add(USER_A, "x.pdf", [(1, "beware <script>alert(1)</script> payload")])
    (result,) = search(make_client(), q="payload")["results"]
    snippet = result["passages"][0]["snippet"]
    # Segments are plain strings (never HTML); Postgres also drops tag-like tokens.
    assert all(set(s) == {"text", "hit"} for s in snippet)
    assert "payload" in "".join(s["text"] for s in snippet)


def test_search_within_one_file_lists_all_matches_in_order(make_client, add):
    file_id = add(USER_A, "big.pdf", [(i, f"apollo entry {i}") for i in (5, 1, 9, 3)])
    (result,) = search(make_client(), q="apollo", file_id=str(file_id))["results"]
    assert [p["page"] for p in result["passages"]] == [5, 1, 9, 3]  # document order (seq)


def test_only_ready_files_are_searched(make_client, add):
    add(USER_A, "p.pdf", [(1, "pending words")], status="processing")
    assert search(make_client(), q="pending")["results"] == []


@pytest.mark.parametrize("q", ["", "   ", "x" * 201])
def test_bad_queries_are_rejected(make_client, q):
    assert make_client().get("/search", params={"q": q}).status_code == 422


# ------------------------------------------------------------------ file detail / chunk / delete


def test_file_detail_includes_short_lived_url(make_client, add):
    file_id = add(USER_A, "r.pdf", [(1, "x")])
    body = make_client().get(f"/files/{file_id}").json()
    assert body["name"] == "r.pdf" and body["page_count"] == 1
    assert body["url"].startswith("https://r2.test/users/")


def test_file_detail_and_chunk_hidden_from_other_user(make_client, add, db):
    file_id = add(USER_A, "r.pdf", [(1, "x")])
    chunk_id = db.execute("select id from chunks where file_id = %s", (file_id,)).fetchone()[0]
    other = make_client(USER_B)
    assert other.get(f"/files/{file_id}").status_code == 404
    assert other.get(f"/files/{file_id}/chunks/{chunk_id}").status_code == 404


def test_chunk_location_for_viewer(make_client, add, db):
    file_id = add(USER_A, "r.pdf", [(4, "located passage")])
    chunk_id = db.execute("select id from chunks where file_id = %s", (file_id,)).fetchone()[0]
    body = make_client().get(f"/files/{file_id}/chunks/{chunk_id}").json()
    assert body["page"] == 4 and body["bbox"] == [[0.1, 0.2, 0.9, 0.3]]


def test_delete_removes_file_chunks_and_object(make_client, add, db, storage):
    file_id = add(USER_A, "r.pdf", [(1, "x")])
    key = db.execute("select storage_key from files where id = %s", (file_id,)).fetchone()[0]

    assert make_client(USER_B).delete(f"/files/{file_id}").status_code == 404
    assert make_client().delete(f"/files/{file_id}").status_code == 204

    assert db.execute("select count(*) from files").fetchone() == (0,)
    assert db.execute("select count(*) from chunks").fetchone() == (0,)
    assert storage.object_size(key) is None
