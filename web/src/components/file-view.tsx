"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { MediaPlayer } from "@/components/media-player";
import { TextViewer } from "@/components/text-viewer";
import { api } from "@/lib/browser-api";
import { queryTerms } from "@/lib/highlight";
import type { ChunkLocation, FileDetail, Passage, SearchResponse } from "@/lib/types";

// pdf.js needs the browser (canvas, workers): never render it on the server.
const PdfViewer = dynamic(() => import("@/components/pdf-viewer").then((m) => m.PdfViewer), {
  ssr: false,
  loading: () => <div className="h-[70vh] animate-pulse rounded-lg bg-border" />,
});

export function FileView() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const router = useRouter();
  const q = params.get("q") ?? "";
  const chunkId = params.get("chunk");
  const pageParam = Number(params.get("page")) || 1;
  const tParam = params.get("t") != null ? Number(params.get("t")) : null;

  const [file, setFile] = useState<FileDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [location, setLocation] = useState<ChunkLocation | null>(null);
  const [matches, setMatches] = useState<Passage[]>([]);

  async function refreshUrl() {
    try {
      setFile(await api<FileDetail>(`/files/${id}`));
    } catch {
      /* keep the old link; the player shows its own error */
    }
  }

  useEffect(() => {
    let cancelled = false;
    api<FileDetail>(`/files/${id}`)
      .then((f) => !cancelled && setFile(f))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Could not open this file."));
    return () => {
      cancelled = true;
    };
  }, [id]);

  // Every match in this file, in document order, for next / previous.
  useEffect(() => {
    if (!q) return;
    let cancelled = false;
    api<SearchResponse>(`/search?${new URLSearchParams({ q, file_id: id })}`)
      .then((r) => !cancelled && setMatches(r.results[0]?.passages ?? []))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [q, id]);

  // Exact position of the passage we came for.
  useEffect(() => {
    if (!chunkId) return;
    let cancelled = false;
    api<ChunkLocation>(`/files/${id}/chunks/${chunkId}`)
      .then((c) => !cancelled && setLocation(c))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [chunkId, id]);

  const terms = useMemo(() => queryTerms(q), [q]);
  const index = useMemo(() => matches.findIndex((m) => String(m.chunk_id) === chunkId), [matches, chunkId]);
  const activeLocation = location && String(location.id) === chunkId ? location : null;

  function go(p: { page?: number | null; chunk?: number | null; t?: number | null }) {
    const next = new URLSearchParams(params);
    if (p.page) next.set("page", String(p.page));
    if (p.t != null) next.set("t", String(Math.floor(p.t)));
    if (p.chunk !== undefined) {
      if (p.chunk === null) next.delete("chunk");
      else next.set("chunk", String(p.chunk));
    }
    router.replace(`/files/${id}?${next}`, { scroll: false });
  }

  function step(delta: number) {
    if (!matches.length) return;
    const i = index < 0 ? (delta > 0 ? 0 : matches.length - 1) : (index + delta + matches.length) % matches.length;
    go({ page: matches[i].page, chunk: matches[i].chunk_id, t: matches[i].t_start });
  }

  if (error) return <p className="text-sm text-danger">{error}</p>;
  if (!file) return <div className="h-[70vh] animate-pulse rounded-lg bg-border" />;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          {q && (
            <Link href={`/search?${new URLSearchParams({ q })}`} className="text-xs text-muted hover:underline">
              ← Results for {q.includes('"') ? q : `“${q}”`}
            </Link>
          )}
          <h1 className="truncate text-lg font-semibold tracking-tight">{file.name}</h1>
        </div>
        {q && matches.length > 0 && (
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted tabular-nums">
              {index >= 0 ? `Match ${index + 1} of ${matches.length}` : `${matches.length} matches`}
            </span>
            <button onClick={() => step(-1)} className="rounded-md border border-border px-2.5 py-1 hover:bg-border/50">
              ↑ Prev
            </button>
            <button onClick={() => step(1)} className="rounded-md border border-border px-2.5 py-1 hover:bg-border/50">
              Next ↓
            </button>
          </div>
        )}
      </div>

      {file.status !== "ready" && (
        <p className="rounded-lg border border-border p-3 text-sm text-muted">
          {file.status === "failed" ? `Processing failed: ${file.error}` : "This file is still being processed."}
        </p>
      )}

      {file.url && (file.kind === "pdf" || file.kind === "doc") && (
        <PdfViewer
          url={file.url}
          page={activeLocation?.page ?? pageParam}
          highlight={activeLocation?.bbox ?? []}
          terms={terms}
          onPageChange={(page) => go({ page, chunk: null })}
        />
      )}
      {file.url && file.kind === "text" && <TextViewer url={file.url} location={activeLocation} />}
      {file.url && (file.kind === "video" || file.kind === "audio") && (
        <MediaPlayer
          fileId={id}
          kind={file.kind}
          url={file.url}
          start={activeLocation?.t_start ?? tParam}
          activeChunk={chunkId ? Number(chunkId) : null}
          terms={terms}
          onRefreshUrl={refreshUrl}
        />
      )}
    </section>
  );
}
