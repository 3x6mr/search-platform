-- Typo tolerance via a per-user vocabulary instead of trigram scans over passage text.
-- A misspelled query word is matched against the owner's distinct indexed words (small,
-- trigram-indexed), corrected, and the normal full-text search runs with the correction.

create table public.lexemes (
  owner_id uuid not null references auth.users (id) on delete cascade,
  word     text not null,
  primary key (owner_id, word)
);

alter table public.lexemes enable row level security;  -- no policies: API/worker only
revoke all on public.lexemes from anon, authenticated;

create index lexemes_word_trgm_idx on public.lexemes using gin (word extensions.gin_trgm_ops);

-- Fill from every batch of inserted passages (one statement per COPY, not per row).
create function public.chunks_add_lexemes() returns trigger
language plpgsql
set search_path = ''
as $$
begin
  insert into public.lexemes (owner_id, word)
  select distinct n.owner_id, w
    from new_rows n, unnest(tsvector_to_array(n.tsv)) as w
   where length(w) between 2 and 40
  on conflict do nothing;
  return null;
end;
$$;

create trigger chunks_lexemes
  after insert on public.chunks
  referencing new table as new_rows
  for each statement execute function public.chunks_add_lexemes();

insert into public.lexemes (owner_id, word)
select distinct c.owner_id, w
  from public.chunks c, unnest(tsvector_to_array(c.tsv)) as w
 where length(w) between 2 and 40
on conflict do nothing;

-- The trigram index over full passage text is no longer used and is expensive to keep.
drop index if exists public.chunks_trgm_idx;
