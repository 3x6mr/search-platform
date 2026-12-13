# Search Platform

Upload PDFs, Word documents, text and video/audio, then search inside them. Each result opens the
file **at the exact passage** (page with the words highlighted) or plays the video **from the exact
second**.

**Live:** https://search-platform-blond.vercel.app
**Test login:** `demo@example.com` / `Demo-Iq1PsyPfrlvlsc` (a shared demo account with 1,216 sample files: PDFs, Word, text, video and audio)
**Technical note:** [docs/TECHNICAL-NOTE.md](docs/TECHNICAL-NOTE.md): storage, processing, search, scaling to 1M files, cost
**Demo video (1 min):** [docs/demo/demo.mp4](docs/demo/demo.mp4)
**Q&A** (optimizations, security, stack, next steps): [docs/QA.md](docs/QA.md)

| Search | Opens at the passage | Video at the second |
|---|---|---|
| ![Search results](docs/screenshots/3-search.png) | ![PDF at the passage](docs/screenshots/4-document-at-passage.png) | ![Video at 0:26](docs/screenshots/5-video-at-second.png) |

## Features

- **Uploads** of PDF, DOCX, TXT, MD, MP4, MOV, WEBM and MP3 up to 50 MB, straight to storage
  (resumable, several at once, progress per file).
- **Processing** in the background: text with positions, OCR for scanned pages (English and
  Arabic), Word → PDF for faithful viewing, speech-to-text with timestamps for video and audio.
- **Search** across everything or one type or one file: `"exact phrase"`, `-exclude`, accents
  ignored, typo correction ("quartrly" → "quarterly"), highlighted snippets.
- **Viewers** that open where the match is, with Prev/Next through every match; video transcript
  that follows playback and seeks on click.
- **Create an account** in seconds (email and password), or use the demo login above. Each
  account gets 500 MB of storage.
- **Private by design:** each user sees only their own files (checked in every query and by
  database Row Level Security); files are served through short-lived signed links.

## Performance

200 queries against production with 1,216 files, 4,494 pages and 15,716 passages
([`scripts/bench.py`](scripts/bench.py), results in [`docs/benchmark.json`](docs/benchmark.json)):

| | p50 | p95 | p99 |
|---|---|---|---|
| Server time, all queries | 20 ms | **56 ms** | 93 ms |
| First (cold) pass | 21 ms | 65 ms | 129 ms |

Target: p95 under 300 ms.

## How it's built

| Part | Technology | Hosted on |
|---|---|---|
| Web app | Next.js 16, React 19, Tailwind, react-pdf | Vercel |
| API | FastAPI (Python 3.12), psycopg 3 | Railway |
| Worker | Same image: PyMuPDF, Tesseract, LibreOffice, ffmpeg, Groq Whisper | Railway |
| Database and sign-in | Postgres 17 full-text search, Supabase Auth | Supabase |
| File storage | Cloudflare R2 (private, presigned URLs) | Cloudflare |

| Folder | What it is |
|---|---|
| `web/` | Next.js app (sign-in, upload, search, viewers) and Playwright tests |
| `api/` | FastAPI API, processing worker, migration runner, tests |
| `infra/` | SQL migrations, Dockerfile, Railway service configs |
| `scripts/` | Seed (1,000+ realistic files) and benchmark |
| `docs/` | Architecture, technical note, benchmark results, screenshots |

More: [Architecture](docs/ARCHITECTURE.md) · [Contributing, hotfixes and migrations](CONTRIBUTING.md) · [Security](SECURITY.md)

## Local setup

Needs Node 24, [uv](https://docs.astral.sh/uv/), and for processing: ffmpeg, Tesseract and LibreOffice.

1. Database schema: `cd api && cp .env.example .env` (fill it in), then `uv run python -m app.migrate`.
2. API: `uv sync && uv run uvicorn app.asgi:app --reload` (in `api/`).
3. Worker: `uv run python -m app.worker` (in `api/`).
4. Web: `cd web && cp .env.example .env.local` (fill it in), then `npm install && npm run dev`.

Seed and benchmark: `cd api && uv run python ../scripts/seed.py`, then `uv run python ../scripts/bench.py`.

## Checks

The same ones CI runs on every push (plus CodeQL and a Docker image build):

```bash
cd api && uv run ruff check . ../scripts && uv run pytest
cd web && npm run lint && npm run typecheck && npm test && npm run build
```

API tests need a Postgres at `TEST_DATABASE_URL` (default `postgresql://postgres@localhost:54329/sp_test`).
End-to-end: `cd web && npm run e2e` (demo sign-in in `web/.env.e2e`; set `E2E_BASE_URL` and
`E2E_API_URL` to test a deployment).

## Deployment

Pushing to `main` deploys automatically: Vercel builds `web/`, Railway builds `infra/Dockerfile`
for the API and worker, runs pending migrations first, and only switches over once
`/health/ready` passes. See [CONTRIBUTING.md](CONTRIBUTING.md) for hotfixes and rollback.
