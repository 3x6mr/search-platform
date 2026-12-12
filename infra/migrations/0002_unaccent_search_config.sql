-- 0002: an accent-insensitive text search configuration.
--
-- With 0001, accents were stripped from the text before indexing. Matching worked,
-- but ts_headline() runs on the ORIGINAL text, so "cafe" never highlighted "Café".
-- A configuration that applies unaccent as a dictionary fixes both: the index, the
-- query and the highlighter all fold accents the same way, and the original text
-- (accents included) is what the user sees.

create text search configuration public.simple_unaccent (copy = pg_catalog.simple);
alter text search configuration public.simple_unaccent
  alter mapping for hword, hword_part, word
  with extensions.unaccent, simple;

drop index if exists public.chunks_tsv_idx;
alter table public.chunks drop column tsv;
alter table public.chunks
  add column tsv tsvector
  generated always as (to_tsvector('public.simple_unaccent'::regconfig, text)) stored;
create index chunks_tsv_idx on public.chunks using gin (tsv);

-- Search filters by owner first; this lets the planner combine it with the GIN index.
create index if not exists chunks_file_seq_idx on public.chunks (file_id, seq);
