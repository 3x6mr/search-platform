# Architecture

How the parts fit, where each concern lives, and how each one grows.

```
Browser ──► Next.js (web/)            sign-in, pages, viewers
   │  │
   │  └──► FastAPI (api/app)           uploads, files, search   ──► Postgres (Supabase)
   │                                                               files · chunks · jobs · lexemes
   └──► R2 (presigned URLs)            file bytes, never through our servers
                                                                 ▲
Worker (api/app/worker.py) ── claims jobs ── extracts ── writes ─┘   (reads/writes R2)
```

## Components

| Part | Responsibility | State |
|---|---|---|
| `web/` | Next.js 16 App Router. Sign-in (Supabase Auth, cookie session checked in `src/proxy.ts`), upload engine, search page, PDF/text/media viewers. | None of its own |
| `api/app/main.py` | FastAPI app: middleware (CORS, security headers, request context), routers, health checks. | Stateless |
| `api/app/uploads.py` | Multipart upload to R2 via presigned part URLs; size and type checks; queues a job. | DB rows |
| `api/app/files.py` | List, open (signed GET), passage location, transcript, retry, delete. | DB rows + R2 |
| `api/app/search.py` | Full-text search (Postgres FTS, accent-insensitive), ranking, snippets, typo correction. | Read-only |
| `api/app/worker.py` | Job loop: claim (`FOR UPDATE SKIP LOCKED`), type check, extract in a child process with time and memory limits, store passages atomically, retry with backoff. | DB + R2 |
| `api/app/extract/` | One module per format: `pdf.py` (+OCR), `docx.py` (LibreOffice → PDF), `text.py`, `media.py` (ffmpeg + Whisper). Each returns passages with a precise location. | Pure functions |
| `api/app/migrate.py` | Applies `infra/migrations/*.sql` once each, in order, recorded in `schema_migrations`. | DB |
| `api/app/observability.py` | Request IDs, access logs, JSON error shape, optional Sentry. | — |
| `api/app/ratelimit.py` | Per-user token buckets for search and upload start. | In memory (per instance) |

## Data model

- **files**: one row per upload; `status` uploading → queued → processing → ready | failed.
- **chunks**: searchable passages (~80–150 words). Each has `page` + character offsets + rectangles (documents) or `t_start`/`t_end` seconds (media). `tsv` is a generated, GIN-indexed tsvector.
- **jobs**: the processing queue (status, attempts, `run_after` for backoff, `locked_at` for crash recovery).
- **lexemes**: each user's distinct indexed words, filled by a trigger; used for typo correction.
- Every table carries `owner_id`; every query filters by it, and RLS is enabled as a second wall.

## Request flow: search

1. Browser calls `GET /search?q=…` with the Supabase access token.
2. API verifies the JWT against Supabase's JWKS (cached), applies the rate limit.
3. One SQL statement ranks matches on `chunks` only, keeps the top 300, then joins file details,
   boosts exact phrases, keeps ≤3 passages per file, and builds highlights for the returned rows.
4. No hits and plain words? Each word is corrected against the user's `lexemes` (trigram + edit
   distance) and the search runs again. Response says what was searched.

## Where to add things

| To add… | Do this |
|---|---|
| A file format | New module in `api/app/extract/`, register it in `worker.extract_file` and `check_type`, add the extension to `uploads.ALLOWED` and `web/src/lib/upload/rules.ts`. |
| An API endpoint | A router function with `UserDep` (auth) and `ConnDep` (DB); filter by `user.id`; raise `HTTPException` with a sentence the user can act on. |
| A database change | A new numbered file in `infra/migrations/` (never edit an applied one). See CONTRIBUTING.md. |
| A setting / feature switch | A field on `Settings` in `api/app/config.py` (env var), documented in `.env.example`. Web: `NEXT_PUBLIC_*` in `web/src/lib/env.ts`. |
| A page | `web/src/app/(app)/<name>/page.tsx` (signed-in) — errors are caught by `(app)/error.tsx`. |

## Scaling path

| Concern | Now (≈1k files) | Next step | At 1M files |
|---|---|---|---|
| API | 1 instance | More instances behind a load balancer (stateless); move rate limits to Redis | Autoscale on CPU/latency |
| Processing | 1 worker (Railway) | More workers (jobs are claimed safely in parallel) | Separate queues per kind so long videos never delay documents; autoscale on queue depth |
| Search | Postgres FTS + GIN, p95 48 ms | Read replica for search | Partition `chunks` by owner hash; or move search to a dedicated engine; pgvector for semantic search |
| Storage | R2, direct from browser | — | Same (R2 has no egress fees) |
| DB connections | Pool of 10 per process | Supabase transaction pooler | Same |

## Operations

- **Health**: `GET /health` (liveness, shows release), `GET /health/ready` (checks the database).
- **Logs**: one line per request with method, path, status, ms and request ID (`LOG_FORMAT=json`
  when deployed). Query strings are never logged.
- **Errors**: every error body is `{"detail": "...", "request_id": "..."}`; server errors show the
  reference to the user, matching the logs. Set `SENTRY_DSN` to collect them.
- **Benchmarks**: `scripts/bench.py` (results in `docs/benchmark.json`).
