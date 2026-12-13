# Technical note

How files are stored, processed and searched; how it scales to 1,000,000 files; what it costs.

```mermaid
flowchart LR
  B[Browser] -- sign-in --> SA[Supabase Auth]
  B -- pages --> W[Next.js on Vercel]
  B -- "API calls (JWT)" --> A[FastAPI on Railway]
  B -- "presigned PUT / GET" --> R2[(Cloudflare R2<br/>private bucket)]
  A -- metadata, search --> PG[(Postgres on Supabase<br/>files · chunks · jobs)]
  A -- presigns --> R2
  K[Worker on Railway] -- "claim job<br/>(SKIP LOCKED)" --> PG
  K -- "download, extract" --> R2
  K -- "audio" --> G[Groq Whisper]
  K -- "passages + locations" --> PG
```

## 1. Storage

- **Bytes never pass through our servers.** The browser asks the API to start an upload, gets
  presigned URLs for 8 MB parts, and PUTs them straight to a **private R2 bucket**; the API then
  completes the multipart upload and checks the real stored size (≤ 50 MB). Interrupted uploads
  resume from the parts already stored.
- Key layout: `users/{owner_id}/{file_id}/original.{ext}`, plus `viewer.pdf` for Word files.
- Files are shown through **signed GET URLs valid for 5 minutes**; the video player renews an
  expired URL and resumes at the same second.
- Metadata (name, kind, size, status, pages, duration) lives in Postgres; every row carries
  `owner_id`, every query filters by it, and Row Level Security is on as a second wall.

## 2. Processing

1. Upload complete → a `jobs` row is queued in the same transaction as the file's status change.
2. The **worker** claims jobs with `FOR UPDATE SKIP LOCKED` (safe with any number of workers),
   checks the file's first bytes match its extension, and runs the extractor **in a child process
   with a 10-minute and 1 GB limit**, as a non-root user.
3. Extractor per type, each returning **passages of ~80–150 words with an exact location**:

   | Type | How | Location stored |
   |---|---|---|
   | PDF | PyMuPDF text with line positions; pages without text are OCR'd (Tesseract, English + Arabic) | page + highlight rectangles |
   | DOCX | LibreOffice converts to PDF (macros never run), then as PDF; the PDF is kept for viewing | page + rectangles |
   | TXT / MD | paragraphs | character offsets |
   | Video / audio | ffmpeg extracts mono 16 kHz audio in 10-minute pieces → Groq Whisper with segment timestamps → 15–30 s passages | start / end seconds |

4. Passages are written atomically; the file becomes **Ready**. Failures retry 3 times with
   backoff; files that can never work (corrupt, no audio) fail at once with a clear reason and a
   Retry button.

## 3. Search

- Each passage has a generated `tsvector` (accent-insensitive `simple` config, so English,
  French and Arabic all work) with a **GIN index**.
- One SQL statement: rank matches on passages only (`ts_rank_cd`, top 300) → join file details →
  boost exact phrases → keep ≤ 3 passages per file → build `ts_headline` snippets **only for the
  ~20 rows returned**. Supports `"exact phrases"`, `-exclusions`, a type filter and search within
  one file.
- **Typos:** when nothing matches, each word is corrected against that user's own vocabulary
  (a `lexemes` table kept by a trigger; trigram similarity + edit distance) and the search reruns:
  "quartrly revenu" → "showing results for quarterly revenue".
- **Opening a result:** the link carries the location: `?page=4` opens the PDF viewer on that
  page with the words marked and the passage tinted (from the stored rectangles); `?t=26` starts
  the video at 0:26 with the transcript line highlighted. Prev/Next steps through every match.

**Measured** (production, 1,216 files / 4,494 pages / 15,716 passages, 200 queries over 10
categories, [`docs/benchmark.json`](benchmark.json)): server time **p50 20 ms, p95 56 ms, p99 93 ms**
(target p95 < 300 ms). End-to-end from a laptop outside the US, p50 ≈ 240 ms, mostly network distance.

## 4. Scaling to 1,000,000 files

Assume ~5 TB of files, ~150 M passages, 20% video.

| Layer | Change | Why |
|---|---|---|
| Uploads | none | Direct-to-R2 already scales; R2 has no egress fees. |
| API | 2+ instances behind the load balancer; rate limits move to Redis | Stateless already; autoscale on latency. |
| Processing | Separate queues for documents and media; autoscale workers on queue depth | A 1-hour video never delays a PDF; jobs already claim safely in parallel. |
| Transcription | Stay on Groq for bursts, or self-host faster-whisper on GPU workers | Cost and throughput control at 30k+ hours. |
| Search | Partition `chunks` by owner hash and add read replicas; past ~100 M passages move search to a dedicated engine (OpenSearch / Typesense) fed from Postgres | Each query only touches one user's partition; Postgres stays the source of truth. |
| Database | Larger Supabase compute, transaction pooler (already used) | Connection count stays flat as workers grow. |
| Semantic search (optional) | pgvector embeddings per passage, hybrid ranking | Finds meaning, not only words. |

## 5. Cost (USD per month, estimates)

| Item | Today (≈1,000 files) | 1,000,000 files |
|---|---|---|
| Web (Vercel) | $0 Hobby | ~$20–50 |
| API + worker (Railway) | ~$5 (Hobby, usage included) | ~$200–500 autoscaled |
| Postgres (Supabase) | $0 Free (Pro $25 for backups/no pause) | ~$200–400 |
| Search engine | included in Postgres | ~$300–800 if moved to a cluster |
| R2 storage | ~$0 (free 10 GB) | ~$75 (5 TB × $0.015) |
| Transcription (Groq $0.04/h) | < $1 one-time | ≈ $1,300 one-time for 33k hours, then new uploads only |
| **Total recurring** | **≈ $5–30** | **≈ $800–1,800** |
