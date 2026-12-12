# Contributing

## Everyday flow

1. Branch from `main`: `feat/…`, `fix/…`, or `hotfix/…`.
2. Make the change with tests. Run the same checks CI runs:
   ```bash
   cd api && uv run ruff check . ../scripts && uv run ruff format --check . ../scripts && uv run pytest
   cd web && npm run lint && npm run typecheck && npm test && npm run build
   ```
3. Open a pull request. CI (lint, types, tests, build, dependency audit) and CodeQL must pass.
4. Merge to `main` → deploys automatically (Phase 6). Every deploy is tagged with its commit SHA,
   visible at `GET /health`.

## Hotfixes

For a production bug that can't wait:

1. Branch `hotfix/<short-name>` from `main` (which is what production runs).
2. Write a failing test that reproduces the bug, then the smallest fix that makes it pass.
3. Pull request labelled `hotfix`; CI must pass — it is the safety net, never skip it.
4. Merge, let it deploy, then confirm: `/health` shows the new release, the error stops in logs /
   Sentry, and run the end-to-end workflow (`.github/workflows/e2e.yml`) against production.
5. If the fix makes things worse: **roll back** by redeploying the previous release (the hosting
   platform keeps previous builds), or `git revert` the merge commit and let it deploy.

Users reporting a problem see a **Reference** code; search the logs for that `request_id`.

## Database changes

Migrations live in `infra/migrations/NNNN_description.sql` and are applied by
`uv run python -m app.migrate` (in `api/`) before the new code starts. Rules:

- **Never edit an applied migration** — the runner refuses (checksum). Add a new file.
- **Backward compatible ("expand, then contract")**, so the old code keeps working during a deploy
  and a rollback is always safe:
  - add a column as nullable or with a default; backfill in a later step;
  - rename = add new column → write both → switch reads → drop old one in a later release;
  - drop columns/tables only after no deployed code uses them.
- Large indexes: `create index concurrently` in its own migration file.
- `uv run python -m app.migrate --status` shows what is applied.

## Settings and feature switches

Configuration comes only from environment variables (`api/app/config.py`, `web/src/lib/env.ts`).
To ship something dark, add a boolean setting that defaults to off, deploy, then switch it on in
the hosting dashboard — no new release needed, and switching it off is the fastest rollback.

## Code conventions

- Every query filters by the signed-in user's id. Add an isolation test (user B can't see A's data).
- Never render document content or file names as HTML; render text.
- Errors: `HTTPException(status, "A sentence that tells the user what to do")`.
- Keep modules focused (one format per extractor, one concern per router).
