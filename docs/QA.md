# Search Platform: questions and answers

Live app: https://search-platform-blond.vercel.app · Demo video: [docs/demo/demo.mp4](demo/demo.mp4) ·
Details: [technical note](TECHNICAL-NOTE.md), [architecture](ARCHITECTURE.md), [security](../SECURITY.md)

---

## 1. What methods did I use to optimize the process for users?

I worked on three things: getting files in quickly, finding things quickly, and landing exactly
where the answer is.

### Uploading

- **Straight to storage.** The browser uploads to Cloudflare R2 using presigned links, so a 50 MB
  video never passes through the API. Nothing gets in the way of an upload: no server size limit,
  no timeout, no queue.
- **Parallel and resumable.** Files are sent in 8 MB parts, several at once, with a progress bar
  for each file. If the connection drops, the upload continues from the parts already stored.
- **Instant feedback.** Each file shows *Uploading → Queued → Processing → Ready*. A file that
  can't be read gets a plain-language reason and a **Retry** button.
- **Processing happens in the background.** A separate worker extracts the text, so the page never
  waits. As soon as a file says *Ready*, every word in it can be searched (the demo shows this
  less than a minute after upload).

### Searching

- **Search is very fast.** On the live site, with 1,216 files, a typical search takes
  **0.02 seconds**, and 95 out of 100 searches take under **0.06 seconds**. The goal was under
  0.3 seconds. How:
  - **An index, like the one at the back of a book.** The app doesn't read every file on each
    search. It looks the words up in a ready-made index that points straight to the right
    passages.
  - **Best results first, extra work only for those.** It picks the best 300 passages, adds file
    details only to them, and prepares the highlighted previews only for the ~20 results you
    actually see.
  - **Typo fixes are quick.** The app keeps a list of the words in each user's files, so fixing a
    typo is a quick lookup in that list.
  - **Short distances.** The server and the database are in the same data center, and connections
    to the database are reused instead of opened for every search.
  - **Measured, not guessed.** A test script runs 200 real searches and records how long each one
    takes.
- **Results appear as you type**, after a short pause. You can copy the page link to share or save
  a search, and press `/` anywhere to jump to the search box.
- **Forgiving search.** It ignores accents (café = cafe), finds exact phrases in `"quotes"`, leaves
  out words marked with `-`, and fixes typos ("quartrly revenu" → "quarterly revenue"). You can
  also search just one file type or just one file.
- **Help when nothing is found.** It offers to search all file types, suggests removing quotes or
  using fewer words, and reminds you that files still being processed aren't searchable yet.

### Opening a result

- **The exact place.** A document opens on the right page with the matching words marked and the
  passage tinted. A video starts at the second the words are spoken, and its transcript scrolls
  along and jumps to any line you click.
- **Prev / Next** steps through every match across the file without going back to the result
  list.
- **Word files look like the original.** They're converted to PDF once, during processing, so the
  layout is preserved and the viewer can highlight exact lines.
- **No broken videos.** Download links expire after 5 minutes for security. If one expires while
  you watch, the player quietly gets a new link and carries on at the same second.

### When something goes wrong

- Errors are short sentences that say what to do next. Server errors show a **reference code**
  that matches the logs, so a problem report can be traced in one search.
- There are proper error pages with *Try again*, a real 404 page, and rate-limit messages that say
  how long to wait.

---

## 2. How did I apply security?

| Area | What I did |
|---|---|
| **Sign-up** | Anyone can create an account with an email and password (8–72 characters). New accounts are limited to 3 per IP per hour, and each account can store at most 500 MB, so an open sign-up can't be used to run up storage costs. |
| **Sign-in** | Supabase Auth. The API checks each token's signature against Supabase's public keys (JWKS), plus its issuer, audience and expiry. Failed sign-ins are limited per IP and per email. A wrong email and a wrong password get the same message, so accounts can't be probed. |
| **Each user's data stays theirs** | Every query filters by the signed-in user's id. Row Level Security is enabled on every table as a second wall. Tests check that user B can never see user A's files. |
| **Private file storage** | The R2 bucket is private. The browser only ever gets a presigned link for one file: 5 minutes to view, 15 minutes per upload part. The app's storage key can only read and write objects in this one bucket; it can't change bucket settings. |
| **Upload checks** | Only allowed extensions, a 50 MB limit checked against the size actually stored, and a check of the file's first bytes that it really is what its extension says before anything opens it. |
| **Safe processing** | Untrusted files are parsed in a child process with a time limit and a memory limit, inside a container running as a **non-root** user. LibreOffice runs headless with a throwaway profile, so macros never run. Uploaded content is never executed or rendered as HTML. |
| **Browser protections** | A Content-Security-Policy: scripts only from the app itself; connections only to the API, Supabase and R2; no framing. Also `nosniff`, no referrer, HSTS and a Permissions-Policy. Document text and file names are always rendered as text, never as HTML. |
| **API protections** | CORS allows only the web app's origin. Search and upload start are rate-limited per user (`429` with `Retry-After`). Error responses never include internals. Request IDs make everything traceable, and **search queries are never logged**. |
| **Secrets** | Secrets live only in the hosting platforms' environment variables and in git-ignored local files. When I set up production, they went from the local file straight to Railway through its CLI, never through chat or a commit. The git history was scanned before the repository went public, and commits use a GitHub no-reply address. |
| **Supply chain** | CI runs `pip-audit` and `npm audit` on every push, CodeQL runs a security scan on every pull request and weekly, and Dependabot proposes updates, which are merged only once CI passes. |
| **Deletion** | Deleting a file removes its database rows (passages, jobs) and the stored objects. |
| **Demo account** | Reviewers use a separate `demo@example.com` account holding a copy of the sample data, so no personal account is exposed. |

How to report a problem, and what's planned next: [SECURITY.md](../SECURITY.md).

---

## 3. What stack and tools did I use, and why?

| Layer | Choice | Why |
|---|---|---|
| Web app | **Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS** | Server rendering and streaming for quick first paint, typed end to end, and a quick way to build a clean interface. Deploys to Vercel without configuration. |
| Document viewer | **react-pdf (PDF.js)** | Renders the real page and its text layer in the browser, so I can mark exact words and tint the exact lines of a passage. |
| API | **FastAPI (Python 3.12)** with **psycopg 3** | Python has the best libraries for extracting text from documents and media. FastAPI gives typed request validation and fast async I/O. Plain SQL through psycopg gives full control over the search query. |
| Database and search | **Postgres 17 on Supabase**: full-text search, GIN index, `unaccent`, `pg_trgm`, `fuzzystrmatch` | One system holds both the data and the search index, so there's nothing to keep in sync. It meets the speed target comfortably at this size and has a clear path to grow (see the technical note). Supabase also provides sign-in and Row Level Security. |
| Sign-in | **Supabase Auth** | Proven password authentication and sessions, with tokens the API can verify on its own. |
| File storage | **Cloudflare R2** | S3-compatible, so presigned multipart uploads work directly from the browser. **No charge for downloads**, which matters for video, and storage is cheap. |
| Text extraction | **PyMuPDF**, **Tesseract OCR** (English and Arabic), **LibreOffice** (Word → PDF) | PyMuPDF is fast and gives each line's position, which the highlights need. Tesseract handles scanned pages. LibreOffice turns Word files into PDFs so they keep their real layout. |
| Speech to text | **ffmpeg** + **Groq Whisper large-v3-turbo** | Accurate transcription with timestamps for each segment, which is what lets a video start at the right second. It's fast and cheap (about $0.04 per hour of audio). |
| Background jobs | A **Postgres-backed queue** (`FOR UPDATE SKIP LOCKED`) | It needs no extra service like Redis or a message broker. Any number of workers can claim jobs safely, retries and crash recovery are built in, and a job is created in the same transaction as the file. |
| Hosting | **Vercel** (web), **Railway** (API and worker from one Docker image), **Supabase**, **R2** | Each part runs where it fits best. Everything deploys automatically on push, and the API sits in the same region as the database. It runs for roughly $5 a month at today's size. |
| Quality | **GitHub Actions** (Ruff, pytest against a real Postgres, ESLint, TypeScript, Vitest, a production build, a Docker build), **Playwright** end-to-end tests, **CodeQL**, **Dependabot** | Every change is checked the same way before it reaches users. The end-to-end test runs the whole journey against the live site. |
| Tooling | **uv** (Python), **npm**, **Docker**, a migration runner of my own (`python -m app.migrate`) | Reproducible locked installs. Migrations are versioned, each applied exactly once, and checked so an applied file can't be edited afterwards. |

---

## 4. If I added a new feature or fixed something, what would it be?

### Feature: search by meaning ("hybrid search")

Today a search finds the **words** you type. I'd add search by **meaning** as well, so
"staff costs" also finds a passage about "salaries and wages":

- During processing, store an embedding (a numeric fingerprint of the meaning) for each passage
  in Postgres with **pgvector**, next to the existing full-text index.
- At search time, run the keyword search and the meaning search side by side, then merge the two
  rankings (reciprocal rank fusion). Exact-word matches stay on top; related passages fill in
  below them.
- The result opens exactly as it does now, because each passage already knows its page or second.

This builds on what's there (same tables, same viewer, same worker), costs little to run, and is
the biggest improvement users would notice.

### Fixes and hardening I'd do next

1. **A read-only demo account.** The public demo login can currently upload and delete files.
   A "demo" flag that blocks deletes and resets the data every night would keep the reviewer
   experience the same for everyone.
2. **Malware scanning** (ClamAV) of every upload before it's processed.
3. **Separate queues for documents and media,** so a long video never delays a PDF, with workers
   scaling on queue length.
4. **Shared rate limits (Redis)** once the API runs on more than one machine. Today the limits are
   kept in memory, which is correct for a single instance.
5. **Account safety:** confirm new accounts by email (this needs an email sender, since Supabase's
   built-in one only reaches the project team), add "forgot password", turn on leaked-password
   protection, and offer optional two-factor sign-in.
6. **Right-to-left layout** for Arabic. Arabic text is already searchable (OCR and search work);
   the interface just doesn't mirror yet.
