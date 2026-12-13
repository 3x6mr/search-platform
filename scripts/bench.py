# ruff: noqa: E501, S311  (report formatting; query sampling is not security-relevant)
"""Search benchmark: 200 realistic queries -> p50 / p95 / p99.

Queries are sampled from the indexed passages themselves (single words, word pairs,
quoted phrases, rare words, typos that take the fuzzy path, -exclusions, type filters,
accents, Arabic, in-file search), with a fixed seed so runs are comparable.

Every query runs twice: a cold first pass (data may still be on disk) and a warm second
pass (steady state of a running server); the per-category table is the warm pass.

Two modes:

  --mode db    (default) Runs the API's exact search SQL with EXPLAIN ANALYZE and reports
               Postgres's own planning + execution time. This is the server-side cost and
               is independent of where this script runs.
  --mode http  Calls GET /search on a deployed API with a real session token and reports
               the time the API spent (took_ms) and the full round trip seen by the client.

    cd api
    uv run python ../scripts/bench.py                      # db mode
    uv run python ../scripts/bench.py --mode http --url https://api.example.com --token "$TOKEN"
"""

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import psycopg  # noqa: E402

from app import search as s  # noqa: E402
from app.config import get_settings  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "benchmark.json"


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def typo(word: str, rng: random.Random) -> str:
    i = rng.randrange(1, len(word) - 1)
    op = rng.choice(["drop", "swap", "double"])
    if op == "drop":
        return word[:i] + word[i + 1 :]
    if op == "swap":
        return word[: i - 1] + word[i] + word[i - 1] + word[i + 1 :]
    return word[:i] + word[i] + word[i:]


def make_queries(conn, owner, rng: random.Random) -> list[dict]:
    texts = [
        r[0]
        for r in conn.execute(
            """select text from chunks where owner_id = %s and page is not null
                order by md5(id::text || %s) limit 400""",
            (owner, str(rng.random())),
        ).fetchall()
    ]
    files = [
        r[0]
        for r in conn.execute(
            "select id from files where owner_id = %s and status = 'ready' order by md5(id::text) limit 50",
            (owner,),
        ).fetchall()
    ]
    words = [w.strip(".,?!").lower() for t in texts for w in t.split()]
    words = [w for w in words if w.isalpha() and len(w) >= 4]
    freq: dict[str, int] = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    by_freq = sorted(freq, key=freq.get, reverse=True)
    common, mid, rare = by_freq[:60], by_freq[60:600], by_freq[-2000:]

    def phrase(n: int) -> str:
        t = rng.choice(texts).split()
        i = rng.randrange(0, max(1, len(t) - n))
        return " ".join(w.strip(".,?!") for w in t[i : i + n])

    qs: list[dict] = []
    add = lambda cat, q, **kw: qs.append({"cat": cat, "q": q, **kw})  # noqa: E731
    for _ in range(40):
        add("common word", rng.choice(common))
    for _ in range(30):
        add("mid word", rng.choice(mid))
    for _ in range(20):
        add("rare word", rng.choice(rare))
    for _ in range(30):
        add("two words", f"{rng.choice(mid)} {rng.choice(common + mid)}")
    for _ in range(25):
        add("quoted phrase", f'"{phrase(rng.randint(2, 4))}"')
    for _ in range(15):
        add("typo (fuzzy)", typo(rng.choice([w for w in mid if len(w) >= 6]), rng))
    for _ in range(10):
        add("exclusion", f"{rng.choice(common)} -{rng.choice(mid)}")
    for _ in range(10):
        add("type filter", rng.choice(common + mid), kind=rng.choice(["pdf", "doc", "text"]))
    for q in [
        "cafe",
        "resume",
        "sao paulo",
        "zurich",
        "naive",
        "café résumé",
        "الميزانية",
        "تقرير",
    ]:
        add("accents / arabic", q)
    for _ in range(12):
        add("in one file", rng.choice(common), file_id=rng.choice(files))
    return qs[:200]


def run_db(conn, owner, queries) -> list[dict]:
    out = []
    for item in queries:
        in_file = "file_id" in item
        params = s.build_params(item["q"], owner, item.get("kind"), item.get("file_id"), 20)
        plan = conn.execute(
            "explain (analyze, timing off, format json) " + s.fts_sql(in_file), params
        ).fetchone()[0][0]
        ms = plan["Planning Time"] + plan["Execution Time"]
        rows = plan["Plan"]["Actual Rows"]
        fuzzy = False
        if rows == 0 and s._fuzzy_allowed(item["q"]):
            # Typo path: correct words against the user's vocabulary, then search again.
            conn.execute(
                "select set_config('pg_trgm.similarity_threshold', %s, false)",
                (s.SIMILARITY_THRESHOLD,),
            )
            cplan = conn.execute(
                "explain (analyze, timing off, format json) " + s.CORRECT_SQL,
                {"owner": owner, "terms": s.query_terms(item["q"])},
            ).fetchone()[0][0]
            ms += cplan["Planning Time"] + cplan["Execution Time"]
            corrected = s.correct(conn, owner, item["q"])
            if corrected:
                fuzzy = True
                p2 = s.build_params(corrected, owner, item.get("kind"), item.get("file_id"), 20)
                fplan = conn.execute(
                    "explain (analyze, timing off, format json) " + s.fts_sql(in_file), p2
                ).fetchone()[0][0]
                ms += fplan["Planning Time"] + fplan["Execution Time"]
                rows = fplan["Plan"]["Actual Rows"]
        out.append(
            {
                **item,
                "file_id": str(item.get("file_id") or "") or None,
                "ms": round(ms, 2),
                "rows": rows,
                "fuzzy": fuzzy,
            }
        )
    return out


async def run_http(url: str, token: str, queries, concurrency: int) -> list[dict]:
    import httpx

    sem = asyncio.Semaphore(concurrency)
    out: list[dict] = []
    async with httpx.AsyncClient(
        base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30
    ) as client:
        await client.get("/search", params={"q": "warmup"})

        async def one(item):
            params = {"q": item["q"]}
            if item.get("kind"):
                params["type"] = item["kind"]
            if item.get("file_id"):
                params["file_id"] = str(item["file_id"])
            while True:
                async with sem:
                    t = time.perf_counter()
                    r = await client.get("/search", params=params)
                    rtt = (time.perf_counter() - t) * 1000
                if r.status_code != 429:
                    break
                # The API limits each user to ~2 searches/s; wait as told, don't time it.
                await asyncio.sleep(float(r.headers.get("Retry-After", "1")))
            r.raise_for_status()
            body = r.json()
            out.append(
                {
                    **item,
                    "file_id": params.get("file_id"),
                    "ms": body["took_ms"],
                    "client_ms": round(rtt, 1),
                    "rows": sum(len(x["passages"]) for x in body["results"]),
                    "fuzzy": body["fuzzy"],
                }
            )

        await asyncio.gather(*(one(q) for q in queries))
    return out


def summary(values: list[float]) -> dict:
    return {
        "n": len(values),
        "p50": round(pct(values, 50), 1),
        "p95": round(pct(values, 95), 1),
        "p99": round(pct(values, 99), 1),
        "max": round(max(values), 1),
        "mean": round(statistics.fmean(values), 1),
    }


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--mode", choices=["db", "http"], default="db")
    p.add_argument("--url")
    p.add_argument("--token")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--email", help="demo account (default: the only user)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--save", action="store_true", help=f"write results to {OUT}")
    args = p.parse_args()

    settings = get_settings()
    rng = random.Random(args.seed)
    with psycopg.connect(settings.database_url, prepare_threshold=None, autocommit=True) as conn:
        if args.email:
            owner = conn.execute(
                "select id from auth.users where email = %s", (args.email,)
            ).fetchone()[0]
        else:
            owner = conn.execute(
                "select owner_id from files group by 1 order by count(*) desc limit 1"
            ).fetchone()[0]
        stats = conn.execute(
            """select (select count(*) from files where owner_id = %(o)s and status = 'ready'),
                      (select count(*) from chunks where owner_id = %(o)s),
                      (select count(*) from chunks),
                      (select coalesce(sum(page_count), 0) from files where owner_id = %(o)s)""",
            {"o": owner},
        ).fetchone()
        queries = make_queries(conn, owner, rng)
        conn.execute("analyze chunks")
        if args.mode == "db":
            for item in queries[:10]:  # warm the cache like a running server
                conn.execute(
                    s.fts_sql("file_id" in item),
                    s.build_params(item["q"], owner, item.get("kind"), item.get("file_id"), 20),
                )
            cold = run_db(conn, owner, queries)
            results = run_db(conn, owner, queries)  # second pass: steady state, warm cache
            cold_summary = summary([r["ms"] for r in cold])
        else:
            if not (args.url and args.token):
                sys.exit("--mode http needs --url and --token")
            cold = asyncio.run(run_http(args.url, args.token, queries, args.concurrency))
            results = asyncio.run(run_http(args.url, args.token, queries, args.concurrency))
            cold_summary = summary([r["ms"] for r in cold])

    overall = summary([r["ms"] for r in results])
    cats: dict[str, list[float]] = {}
    for r in results:
        cats.setdefault(r["cat"], []).append(r["ms"])
    print(
        f"\nCorpus: {stats[0]} ready files, {stats[3]} pages, {stats[1]} passages "
        f"({stats[2]} in the whole table)"
    )
    label = "Postgres planning + execution" if args.mode == "db" else "API time (took_ms)"
    print(f"Mode: {args.mode} · {label} · {len(results)} queries\n")
    print(f"{'category':<18}{'n':>4}{'p50':>9}{'p95':>9}{'max':>9}")
    for cat, vals in cats.items():
        print(f"{cat:<18}{len(vals):>4}{pct(vals, 50):>9.1f}{pct(vals, 95):>9.1f}{max(vals):>9.1f}")
    print(
        f"{'ALL (cold pass)':<18}{cold_summary['n']:>4}{cold_summary['p50']:>9.1f}"
        f"{cold_summary['p95']:>9.1f}{cold_summary['max']:>9.1f}   p99 {cold_summary['p99']:.1f} ms"
    )
    print(
        f"{'ALL (warm)':<18}{overall['n']:>4}{overall['p50']:>9.1f}{overall['p95']:>9.1f}{overall['max']:>9.1f}"
        f"   p99 {overall['p99']:.1f} ms"
    )
    if args.mode == "http":
        print("client round trip:", summary([r["client_ms"] for r in results]))
    slow = sorted(results, key=lambda r: r["ms"], reverse=True)[:5]
    print("\nslowest:", [(r["q"], r["ms"], r["rows"]) for r in slow])

    if args.save:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(
            json.dumps(
                {
                    "when": datetime.now(UTC).isoformat(timespec="seconds"),
                    "mode": args.mode,
                    "corpus": {"ready_files": stats[0], "pages": stats[3], "passages": stats[1]},
                    "overall_ms": overall,
                    "cold_first_pass_ms": cold_summary,
                    "by_category": {k: summary(v) for k, v in cats.items()},
                    "queries": results,
                },
                indent=1,
                default=str,
            )
        )
        print(f"saved {OUT}")


if __name__ == "__main__":
    main()
