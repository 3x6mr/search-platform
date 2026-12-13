# Technical note

How files are stored, processed and searched, how the design scales to 1,000,000 files, and what
it costs to run.

```mermaid
flowchart LR
  B[Browser] -- "presigned upload / view" --> R2[(Cloudflare R2<br/>private bucket)]
  B -- "API calls (signed-in)" --> A[FastAPI · Railway]
  A -- metadata, search --> PG[(Postgres · Supabase)]
  K[Worker · Railway] -- "claims jobs" --> PG
  K -- "reads files" --> R2
  K -- "audio" --> G[Groq Whisper]
```

## Storage

- **Files go straight from the browser to a private Cloudflare R2 bucket** through presigned
  links, in 8 MB parts that resume after a dropped connection. File bytes never pass through
  our servers.
- Each file lives at `users/{user}/{file}/original.{ext}`. A Word file also gets a `viewer.pdf`.
  Files are viewed through links that expire after 5 minutes.
- Postgres holds the details of each file (name, type, size, status, pages or duration). Every
  query filters by the signed-in user, and Row Level Security enforces the same rule a second
  time. Each account can store up to 500 MB.

## Processing

1. Finishing an upload queues a job in the same transaction that marks the file as uploaded.
2. A **worker** claims jobs safely (`FOR UPDATE SKIP LOCKED`), checks that the file's content
   matches its type, and extracts its text in a separate process limited to 10 minutes and
   1 GB of memory.
3. Each file type has its own extractor, and every passage (about 80–150 words) is saved with
   its exact location:
   - **PDF:** text and line positions; scanned pages are read with OCR (English and Arabic).
     Location: page and highlight boxes.
   - **Word:** converted to PDF by LibreOffice, then handled like a PDF. Location: page and boxes.
   - **Text and Markdown:** split into paragraphs. Location: character positions.
   - **Video and audio:** ffmpeg extracts the audio, Groq Whisper transcribes it, and the
     transcript is cut into 15–30 second passages. Location: start and end second.
4. The file is marked **Ready**. A failure is retried 3 times. A file that can never work (for
   example, a corrupt one) fails at once, with the reason and a Retry button.

## Search

- Postgres full-text search, using a GIN index on every passage. It ignores accents, so it works
  for English, French and Arabic, and supports `"exact phrases"`, `-exclusions`, a filter by file
  type, and search within one file.
- Each search is one SQL query:
  1. Rank the matching passages and keep the best 300.
  2. Add their file details and boost exact phrase matches.
  3. Keep at most 3 passages per file.
  4. Build highlighted snippets only for the ~20 results shown.
- **Typo correction:** if nothing matches, each word is checked against that user's own
  vocabulary and the search runs again.
- **Opening a result:** the link carries the location. `?page=4` opens the document on that page
  with the words marked. `?t=26` starts the video at 0:26.
- **Measured in production** (1,216 files, 15,716 passages, 200 queries): **p50 20 ms, p95 56 ms**
  of server time, against a 300 ms target.

## Scaling to 1,000,000 files

Assume about 5 TB of files, about 150 million passages, and 20% of files being video.

| Part | What changes |
|---|---|
| Uploads and storage | Nothing. Uploads already go straight to R2, and R2 charges nothing for downloads. |
| API | More instances behind a load balancer (it keeps no state), with rate limits moved to Redis. |
| Processing | Separate queues for documents and media, so a long video never delays a PDF; more workers when a queue grows. Workers can already run in parallel safely. |
| Search | Split the passages table by user and add read replicas. Past about 100 million passages, move search to a dedicated engine (OpenSearch or Typesense) fed from Postgres, which stays the source of truth. |
| Database | Larger Supabase compute behind the connection pooler, which the app already uses. |

## Cost (USD per month, estimates)

| Item | Today (≈1,000 files) | 1,000,000 files |
|---|---|---|
| Web (Vercel) | $0 | $20–50 |
| API and worker (Railway) | about $5 | $200–500 |
| Postgres (Supabase) | $0 (Pro: $25) | $200–400 |
| Search engine | included in Postgres | $300–800, if moved to a cluster |
| R2 storage ($0.015 per GB) | about $0 (10 GB free) | about $75 |
| Transcription ($0.04 per hour) | under $1, one-time | about $1,300 one-time for 33,000 hours, then new uploads only |
| **Total per month** | **about $5–30** | **about $800–1,800** |
