export type Kind = "pdf" | "doc" | "text" | "video" | "audio";

export type Segment = { text: string; hit: boolean };

export type Passage = {
  chunk_id: number;
  page: number | null;
  t_start: number | null;
  t_end: number | null;
  snippet: Segment[];
};

export type SearchResult = { file: { id: string; name: string; kind: Kind }; passages: Passage[] };

export type SearchResponse = {
  query: string;
  fuzzy: boolean;
  corrected: string | null;
  took_ms: number;
  results: SearchResult[];
};

export type FileDetail = {
  id: string;
  name: string;
  kind: Kind;
  status: "uploading" | "queued" | "processing" | "ready" | "failed";
  size_bytes: number;
  error: string | null;
  page_count: number | null;
  duration_s: number | null;
  url: string | null;
};

export type ChunkLocation = {
  id: number;
  page: number | null;
  char_start: number | null;
  char_end: number | null;
  bbox: [number, number, number, number][] | null;
  t_start: number | null;
  t_end: number | null;
  text: string;
};

export function passageHref(fileId: string, p: Pick<Passage, "chunk_id" | "page" | "t_start">, q: string) {
  const params = new URLSearchParams({ chunk: String(p.chunk_id) });
  if (p.page) params.set("page", String(p.page));
  if (p.t_start != null) params.set("t", String(Math.floor(p.t_start)));
  if (q) params.set("q", q);
  return `/files/${fileId}?${params}`;
}
