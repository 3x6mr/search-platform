# Security

## Reporting a vulnerability

Please report privately via GitHub's **Report a vulnerability** (Security tab) rather than a
public issue. Expect an acknowledgement within 3 days.

## How the app protects data

| Area | Measure |
|---|---|
| Authentication | Supabase Auth; the API verifies JWT signatures against Supabase's JWKS (issuer, audience, expiry). Sign-in is rate-limited per IP and per email, with one message for wrong email or password. |
| Sign-up | Open sign-up with email and password (8–72 characters). At most 3 new accounts per IP per hour, plus Supabase's own limits; each account may store up to 500 MB (`USER_STORAGE_LIMIT_MB`), so an open sign-up can't run up storage costs. |
| Isolation | Every query filters by the user's id; Row Level Security is enabled on every table as a second wall. Tested with two accounts. |
| Storage | Private R2 bucket; browsers get presigned URLs for one object only, valid 5 min (download) / 15 min (upload part). The R2 token is limited to this bucket. |
| Uploads | Extension allow-list, 50 MB limit checked on the real stored size, file type verified from its first bytes before processing. |
| Processing | Parsers run in a child process with a time limit and a memory limit; LibreOffice runs headless with a throwaway profile (macros never run); uploads are never executed or rendered as HTML. |
| Web | Content-Security-Policy (scripts only from our origin, connections only to the API, Supabase and R2, no framing), nosniff, no-referrer, HSTS. Document text and names are rendered as text, never HTML. |
| API | CORS limited to the web origin; rate limits on search and upload start; uniform error bodies that never include internals; request IDs for tracing. |
| Secrets | Environment variables only; `.env` files are gitignored; CI runs dependency audits and CodeQL; Dependabot keeps dependencies current. |
| Deletion | Deleting a file removes its database rows (passages, jobs) and its stored objects. |

## Planned

- Malware scanning of uploads (e.g. ClamAV) before processing.
- Shared rate-limit store (Redis) when the API runs more than one instance.
- Optional multi-factor authentication for accounts.
