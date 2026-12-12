# Search Platform

Upload PDFs, documents and videos, then search inside them. Each result opens the file at the exact passage, or the video at the exact second.

| Folder | What it is |
|---|---|
| `web/` | Next.js app (sign-in, upload, search, viewers) |
| `api/` | FastAPI API and processing worker |
| `infra/migrations/` | Postgres schema (run in order) |
| `scripts/` | Seed and benchmark scripts |

## Local setup

1. Apply the database schema: `cd api && uv run python -m app.migrate` (uses `DATABASE_URL`).
2. API: `cd api && cp .env.example .env` (fill it in), then `uv sync && uv run uvicorn app.asgi:app --reload`.
3. Web: `cd web && cp .env.example .env.local` (fill it in), then `npm install && npm run dev`.

API tests need a Postgres at `TEST_DATABASE_URL` (default `postgresql://postgres@localhost:54329/sp_test`); they are skipped without one.

Checks (the same ones CI runs): `cd api && uv run ruff check . ../scripts && uv run pytest`, and `cd web && npm run lint && npm run typecheck && npm test`. End-to-end: `cd web && npm run e2e` (demo sign-in in `web/.env.e2e`).

More: [Architecture](docs/ARCHITECTURE.md) · [Contributing, hotfixes and migrations](CONTRIBUTING.md) · [Security](SECURITY.md)
