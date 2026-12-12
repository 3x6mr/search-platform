"""Full-text search over the signed-in user's passages.

Postgres FTS with an accent-folding config (websearch syntax: "exact phrase", or, -word),
ts_rank_cd ranking plus a boost for a literal phrase hit, at most 3 passages per file,
and a trigram fallback for typos. Snippets are returned as plain-text segments flagged
as matches, never as HTML, so document content can't inject markup into the page.
"""

import re
import time
import uuid
from difflib import SequenceMatcher
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.auth import UserDep
from app.db import ConnDep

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
    took_ms: int
    results: list[Result]


# The tsquery and phrase pattern are bound parameters; nothing user-supplied is interpolated.
_HITS = """
with q as (select websearch_to_tsquery('public.simple_unaccent', %(q)s) as query),
hits as (
  select c.id, c.file_id, c.seq, c.page, c.t_start, c.t_end, c.text, f.name, f.kind,
         ts_rank_cd(c.tsv, q.query)
           + case when %(like)s <> ''
                   and public.immutable_unaccent(lower(c.text))
                       like public.immutable_unaccent(%(like)s) escape '\\'
                  then 1.0 else 0 end as rank
    from chunks c
    join files f on f.id = c.file_id and f.status = 'ready'
    cross join q
   where c.owner_id = %(owner)s
     and c.tsv @@ q.query
     and (%(kind)s::text is null or f.kind = %(kind)s)
     and (%(file_id)s::uuid is null or c.file_id = %(file_id)s)
   order by {hits_order}
   limit %(limit)s
),
top as (
  select h.*,
         row_number() over (partition by h.file_id order by h.rank desc) as rn,
         max(h.rank) over (partition by h.file_id) as file_rank
    from hits h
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
_FTS_RANKED = _HITS.format(
    hits_order="rank desc", final_order="t.file_rank desc, t.file_id, t.rank desc"
)
_FTS_IN_FILE = _HITS.format(hits_order="seq", final_order="t.seq")

_FUZZY = """
select c.id, c.file_id, f.name, f.kind, c.page, c.t_start, c.t_end,
       extensions.word_similarity(%(q)s, c.text) as rank, c.text
  from chunks c
  join files f on f.id = c.file_id and f.status = 'ready'
 where c.owner_id = %(owner)s
   and %(q)s operator(extensions.<%%) c.text
   and (%(kind)s::text is null or f.kind = %(kind)s)
   and (%(file_id)s::uuid is null or c.file_id = %(file_id)s)
 order by rank desc
 limit %(limit)s
"""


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


def _fuzzy_segments(q: str, text: str, window: int = 35) -> list[Segment]:
    """Mark the words most similar to the query terms, around the first such word."""
    terms = [t.lower() for t in _WORDS.findall(q)]
    words = list(re.finditer(r"\S+", text))
    marked = set()
    for i, m in enumerate(words):
        core = "".join(_WORDS.findall(m.group())).lower()
        if core and any(SequenceMatcher(None, t, core).ratio() >= 0.75 for t in terms):
            marked.add(i)
    first = min(marked, default=0)
    lo = max(0, first - window // 3)
    hi = min(len(words), lo + window)
    segs: list[Segment] = []
    if lo > 0:
        segs.append(Segment(text="… ", hit=False))
    for i in range(lo, hi):
        sep = " " if i < hi - 1 else ""
        if i in marked:
            segs.append(Segment(text=words[i].group(), hit=True))
            segs.append(Segment(text=sep, hit=False))
        else:
            segs.append(Segment(text=words[i].group() + sep, hit=False))
    if hi < len(words):
        segs.append(Segment(text=" …", hit=False))
    return [s for s in segs if s.text]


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


@router.get("/search")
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

    params = {
        "q": q,
        "owner": user.id,
        "kind": type,
        "file_id": file_id,
        "like": _phrase_pattern(q),
        "start": START,
        "stop": STOP,
        "opts": HEADLINE_OPTS,
    }
    in_file = file_id is not None
    params["limit"] = IN_FILE_LIMIT if in_file else CANDIDATES
    params["per_file"] = IN_FILE_LIMIT if in_file else PER_FILE
    params["max_rows"] = IN_FILE_LIMIT if in_file else PER_FILE * limit

    # Rank all candidates, keep the best few per file, and only then build headlines.
    rows = conn.execute(_FTS_IN_FILE if in_file else _FTS_RANKED, params).fetchall()
    fuzzy = False
    shaped = []
    if rows:
        shaped = [(*r[:7], _segments(r[8])) for r in rows]
    elif _fuzzy_allowed(q):
        params["limit"] = IN_FILE_LIMIT if in_file else PER_FILE * limit * 2
        # Default cutoff (0.6) misses common typos like "serch" for "search" (0.44).
        conn.execute("select set_config('pg_trgm.word_similarity_threshold', %s, true)", ("0.4",))
        fuzzy_rows = conn.execute(_FUZZY, params).fetchall()
        fuzzy = bool(fuzzy_rows)
        shaped = [(*r[:7], _fuzzy_segments(q, r[8])) for r in fuzzy_rows]

    results = _group(
        shaped,
        per_file=None if in_file else PER_FILE,
        max_files=1 if in_file else limit,
    )
    took = int((time.perf_counter() - started) * 1000)
    return SearchResponse(query=q, fuzzy=fuzzy, took_ms=took, results=results)
