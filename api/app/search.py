"""Full-text search over the signed-in user's passages.

Postgres FTS with an accent-folding config (websearch syntax: "exact phrase", or, -word),
ts_rank_cd ranking plus a boost for a literal phrase hit, at most 3 passages per file,
and typo correction against the user's own vocabulary
when nothing matches. Snippets are returned as plain-text segments flagged
as matches, never as HTML, so document content can't inject markup into the page.
"""

import re
import time
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.auth import UserDep
from app.db import ConnDep
from app.ratelimit import SEARCH, limit

router = APIRouter(tags=["search"])

PER_FILE = 3
CANDIDATES = 300
IN_FILE_LIMIT = 500
START, STOP = "", ""  # private-use sentinels around matches
HEADLINE_OPTS = (
    f"StartSel={START}, StopSel={STOP}, MaxWords=35, MinWords=15, "
    'MaxFragments=2, FragmentDelimiter=" … "'
)

Kind = Literal["pdf", "doc", "text", "video", "audio"]


class Segment(BaseModel):
    text: str
    hit: bool


class Passage(BaseModel):
    chunk_id: int
    page: int | None
    t_start: float | None
    t_end: float | None
    snippet: list[Segment]


class FileRef(BaseModel):
    id: uuid.UUID
    name: str
    kind: str


class Result(BaseModel):
    file: FileRef
    passages: list[Passage]


class SearchResponse(BaseModel):
    query: str
    fuzzy: bool
    corrected: str | None = None  # the query actually searched when words were corrected
    took_ms: int
    results: list[Result]


# The tsquery and phrase pattern are bound parameters; nothing user-supplied is interpolated.
# 1. hits: rank matching passages using only the chunks table (GIN index + ts_rank_cd),
#    keep the best CANDIDATES. 2. scored: only for those, load text and file details and
#    add the exact-phrase boost. 3. top: at most PER_FILE per file. 4. headlines last.
_SEARCH = """
with q as (select websearch_to_tsquery('public.simple_unaccent', %(q)s) as query),
hits as (
  select c.id, ts_rank_cd(c.tsv, q.query) as rank
    from chunks c cross join q
   where c.owner_id = %(owner)s
     and c.tsv @@ q.query
     and (%(kind)s::text is null
          or c.file_id in (select id from files where owner_id = %(owner)s and kind = %(kind)s))
     and (%(file_id)s::uuid is null or c.file_id = %(file_id)s)
   order by {hits_order}
   limit %(limit)s
),
scored as (
  select c.id, c.file_id, c.seq, c.page, c.t_start, c.t_end, c.text, f.name, f.kind,
         h.rank
           + case when %(like)s <> ''
                   and public.immutable_unaccent(lower(c.text))
                       like public.immutable_unaccent(%(like)s) escape '\\'
                  then 1.0 else 0 end as rank
    from hits h
    join chunks c on c.id = h.id
    join files f on f.id = c.file_id and f.status = 'ready'
),
top as (
  select s.*,
         row_number() over (partition by s.file_id order by s.rank desc) as rn,
         max(s.rank) over (partition by s.file_id) as file_rank
    from scored s
)
select t.id, t.file_id, t.name, t.kind, t.page, t.t_start, t.t_end, t.rank,
       ts_headline('public.simple_unaccent',
                   replace(replace(t.text, %(start)s, ''), %(stop)s, ''),
                   q.query, %(opts)s)
  from top t cross join q
 where t.rn <= %(per_file)s
 order by {final_order}
 limit %(max_rows)s
"""
# Best passages first, grouped by file; headlines only for the rows that are returned.
_FTS_RANKED = _SEARCH.format(
    hits_order="rank desc", final_order="t.file_rank desc, t.file_id, t.rank desc"
)
_FTS_IN_FILE = _SEARCH.format(hits_order="c.seq", final_order="t.seq")

# For each query word: itself if the user's files contain it, else the closest word from
# their vocabulary (trigram-similar, and within a few edits of what was typed), else null.
CORRECT_SQL = """
select t.term,
       coalesce(
         (select l.word from lexemes l where l.owner_id = %(owner)s and l.word = t.term),
         (select l.word from lexemes l
           where l.owner_id = %(owner)s and l.word operator(extensions.%%) t.term
             and extensions.levenshtein_less_equal(l.word, t.term, t.max_edits) <= t.max_edits
           order by extensions.levenshtein_less_equal(l.word, t.term, t.max_edits),
                    extensions.similarity(l.word, t.term) desc, l.word
           limit 1))
  from (select lower(public.immutable_unaccent(x)) as term, n,
               1 + length(x) / 4 as max_edits  -- typos are 1-2 edits; nonsense is many more
          from unnest(%(terms)s::text[]) with ordinality as u(x, n)) t
 order by t.n
"""
SIMILARITY_THRESHOLD = "0.3"


def _phrase_pattern(q: str) -> str:
    """A LIKE pattern for the literal query, used to boost exact phrase hits."""
    words = re.sub(r'["()]|(?:^|\s)-\S+|\bor\b', " ", q, flags=re.I).split()
    if len(words) < 2:
        return ""
    text = " ".join(words).lower()
    text = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{text}%"


def _fuzzy_allowed(q: str) -> bool:
    """Typo tolerance is for plain words; a quoted phrase or -exclusion must match exactly."""
    return '"' not in q and not re.search(r"(?:^|\s)-\S", q)


def _segments(headline: str) -> list[Segment]:
    out: list[Segment] = []
    for part in re.split(f"({START}.*?{STOP})", headline):
        if not part:
            continue
        hit = part.startswith(START)
        out.append(Segment(text=part.strip(START + STOP), hit=hit))
    return out


_WORDS = re.compile(r"\w+", re.U)


def query_terms(q: str) -> list[str]:
    """Plain words of a query, for typo correction (the caller has excluded quotes/-words)."""
    return [w for w in _WORDS.findall(q) if w.lower() != "or"][:8]


def correct(conn, owner, q: str) -> str | None:
    """The query with misspelled words replaced by the closest indexed word, if any changed."""
    terms = query_terms(q)
    if not terms:
        return None
    conn.execute(
        "select set_config('pg_trgm.similarity_threshold', %s, true)", (SIMILARITY_THRESHOLD,)
    )
    rows = conn.execute(CORRECT_SQL, {"owner": owner, "terms": terms}).fetchall()
    words = [fixed or term for term, fixed in rows]
    if words == [t for t, _ in rows]:
        return None
    return " ".join(words)


def _group(rows, *, per_file: int | None, max_files: int) -> list[Result]:
    results: dict[uuid.UUID, Result] = {}
    for chunk_id, file_id, name, kind, page, t_start, t_end, snippet in rows:
        res = results.get(file_id)
        if res is None:
            if len(results) >= max_files:
                continue
            res = results[file_id] = Result(
                file=FileRef(id=file_id, name=name, kind=kind), passages=[]
            )
        if per_file is None or len(res.passages) < per_file:
            res.passages.append(
                Passage(
                    chunk_id=chunk_id,
                    page=page,
                    t_start=float(t_start) if t_start is not None else None,
                    t_end=float(t_end) if t_end is not None else None,
                    snippet=snippet,
                )
            )
    return list(results.values())


def build_params(q: str, owner, kind: str | None, file_id, limit: int) -> dict:
    """Query parameters for the search SQL (shared with scripts/bench.py)."""
    in_file = file_id is not None
    return {
        "q": q,
        "owner": owner,
        "kind": kind,
        "file_id": file_id,
        "like": _phrase_pattern(q),
        "start": START,
        "stop": STOP,
        "opts": HEADLINE_OPTS,
        "limit": IN_FILE_LIMIT if in_file else CANDIDATES,
        "per_file": IN_FILE_LIMIT if in_file else PER_FILE,
        "max_rows": IN_FILE_LIMIT if in_file else PER_FILE * limit,
    }


def fts_sql(in_file: bool) -> str:
    return _FTS_IN_FILE if in_file else _FTS_RANKED


@router.get("/search", dependencies=[limit(SEARCH)])
def search(
    user: UserDep,
    conn: ConnDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    type: Kind | None = None,  # noqa: A002 (public query parameter name)
    file_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchResponse:
    started = time.perf_counter()
    q = q.strip()
    if not q:
        raise HTTPException(422, "Enter something to search for.")

    in_file = file_id is not None
    params = build_params(q, user.id, type, file_id, limit)

    # Rank all candidates, keep the best few per file, and only then build headlines.
    rows = conn.execute(fts_sql(in_file), params).fetchall()
    corrected = None
    if not rows and _fuzzy_allowed(q):
        corrected = correct(conn, user.id, q)
        if corrected:
            params = build_params(corrected, user.id, type, file_id, limit)
            rows = conn.execute(fts_sql(in_file), params).fetchall()
    shaped = [(*r[:7], _segments(r[8])) for r in rows]

    results = _group(
        shaped,
        per_file=None if in_file else PER_FILE,
        max_files=1 if in_file else limit,
    )
    took = int((time.perf_counter() - started) * 1000)
    return SearchResponse(
        query=q,
        fuzzy=bool(rows) and corrected is not None,
        corrected=corrected if rows else None,
        took_ms=took,
        results=results,
    )
