-- 0001_init.sql: core schema for the Search Platform.
-- Target: Supabase Postgres (extensions live in the `extensions` schema there).

-- ---------------------------------------------------------------------------
-- Extensions
-- ---------------------------------------------------------------------------
create schema if not exists extensions;
create extension if not exists unaccent with schema extensions;
create extension if not exists pg_trgm  with schema extensions;

-- unaccent() is only STABLE, so Postgres rejects it inside a generated column.
-- This IMMUTABLE wrapper pins the dictionary explicitly, which makes it safe to
-- mark immutable. Use it everywhere: the generated column AND the search query,
-- or the index won't match the query.
create or replace function public.immutable_unaccent(text)
  returns text
  language sql
  immutable
  parallel safe
  strict
  set search_path = ''
as $$
  select extensions.unaccent('extensions.unaccent'::regdictionary, $1)
$$;

-- ---------------------------------------------------------------------------
-- files: one row per uploaded file
-- ---------------------------------------------------------------------------
create table public.files (
  id           uuid primary key default gen_random_uuid(),
  owner_id     uuid not null references auth.users (id) on delete cascade,
  name         text not null check (char_length(name) between 1 and 255),
  mime         text not null,
  size_bytes   bigint not null check (size_bytes > 0 and size_bytes <= 52428800), -- 50 MB
  storage_key  text not null unique,
  upload_id    text,               -- R2 multipart upload id, cleared once completed
  kind         text not null check (kind in ('pdf', 'doc', 'text', 'video', 'audio')),
  status       text not null default 'uploading'
               check (status in ('uploading', 'queued', 'processing', 'ready', 'failed')),
  error        text,
  page_count   int,
  duration_s   numeric,
  viewer_key   text,               -- converted PDF for DOCX
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

create index files_owner_created_idx on public.files (owner_id, created_at desc);

-- ---------------------------------------------------------------------------
-- chunks: searchable passages, each with its exact location
-- ---------------------------------------------------------------------------
create table public.chunks (
  id          bigint generated always as identity primary key,
  file_id     uuid not null references public.files (id) on delete cascade,
  owner_id    uuid not null references auth.users (id) on delete cascade,
  seq         int not null,
  text        text not null,
  -- documents
  page        int,
  char_start  int,
  char_end    int,
  bbox        jsonb,
  -- media
  t_start     numeric,
  t_end       numeric,
  tsv         tsvector generated always as
                (to_tsvector('simple'::regconfig, public.immutable_unaccent(text))) stored,
  unique (file_id, seq),
  -- every chunk must carry a location: a page for documents or a time range for media
  check (page is not null or (t_start is not null and t_end is not null))
);

create index chunks_tsv_idx   on public.chunks using gin (tsv);
create index chunks_trgm_idx  on public.chunks using gin (text extensions.gin_trgm_ops);
create index chunks_owner_idx on public.chunks (owner_id);

-- ---------------------------------------------------------------------------
-- jobs: durable processing queue (claimed with FOR UPDATE SKIP LOCKED)
-- ---------------------------------------------------------------------------
create table public.jobs (
  id          bigint generated always as identity primary key,
  file_id     uuid not null references public.files (id) on delete cascade,
  type        text not null default 'process',
  status      text not null default 'queued'
              check (status in ('queued', 'running', 'done', 'failed')),
  attempts    int not null default 0,
  run_after   timestamptz not null default now(),
  locked_at   timestamptz,
  last_error  text,
  created_at  timestamptz not null default now()
);

-- Lets the worker's claim query find due jobs without scanning the whole table.
create index jobs_status_run_after_idx on public.jobs (status, run_after);
create index jobs_file_idx on public.jobs (file_id);

-- ---------------------------------------------------------------------------
-- updated_at trigger for files
-- ---------------------------------------------------------------------------
create or replace function public.touch_updated_at()
  returns trigger
  language plpgsql
  set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

create trigger files_touch_updated_at
  before update on public.files
  for each row execute function public.touch_updated_at();

-- ---------------------------------------------------------------------------
-- Row Level Security: a second wall behind the API's owner_id filters.
-- The API connects with a privileged role and filters by owner_id itself;
-- these policies stop anything that reaches the tables through Supabase's
-- public REST API with a user's token from seeing another user's rows.
-- ---------------------------------------------------------------------------
alter table public.files  enable row level security;
alter table public.chunks enable row level security;
alter table public.jobs   enable row level security;

create policy files_owner_select on public.files
  for select to authenticated using ((select auth.uid()) = owner_id);
create policy files_owner_delete on public.files
  for delete to authenticated using ((select auth.uid()) = owner_id);

create policy chunks_owner_select on public.chunks
  for select to authenticated using ((select auth.uid()) = owner_id);

-- jobs: no policies, so only privileged roles (API / worker) can touch them.

-- Nothing for anonymous visitors.
revoke all on public.files, public.chunks, public.jobs from anon;
