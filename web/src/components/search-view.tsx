"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Snippet } from "@/components/snippet";
import { api } from "@/lib/browser-api";
import { passageHref, type Kind, type SearchResponse } from "@/lib/types";

const TYPES: { value: "" | Kind; label: string }[] = [
  { value: "", label: "All types" },
  { value: "pdf", label: "PDF" },
  { value: "doc", label: "Documents" },
  { value: "text", label: "Text" },
  { value: "video", label: "Video" },
  { value: "audio", label: "Audio" },
];

export function SearchView() {
  const router = useRouter();
  const params = useSearchParams();
  const urlQ = params.get("q") ?? "";
  const urlType = (params.get("type") ?? "") as "" | Kind;

  const [input, setInput] = useState(urlQ);
  const [data, setData] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // Typing updates the URL (debounced), so every search is a shareable link.
  useEffect(() => {
    if (input.trim() === urlQ) return;
    const id = setTimeout(() => {
      const next = new URLSearchParams();
      if (input.trim()) next.set("q", input.trim());
      if (urlType) next.set("type", urlType);
      router.replace(`/search${next.size ? `?${next}` : ""}`, { scroll: false });
    }, 250);
    return () => clearTimeout(id);
  }, [input, urlQ, urlType, router]);

  // The URL drives the request.
  useEffect(() => {
    if (!urlQ) return;
    let cancelled = false;
    const run = async () => {
      setLoading(true);
      try {
        const qs = new URLSearchParams({ q: urlQ });
        if (urlType) qs.set("type", urlType);
        const res = await api<SearchResponse>(`/search?${qs}`);
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Search failed.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [urlQ, urlType]);

  function setType(t: "" | Kind) {
    const next = new URLSearchParams(params);
    if (t) next.set("type", t);
    else next.delete("type");
    router.replace(`/search?${next}`, { scroll: false });
  }

  const results = urlQ ? data?.results : undefined;
  const passageCount = results?.reduce((n, r) => n + r.passages.length, 0) ?? 0;

  return (
    <section>
      <div className="flex flex-col gap-3 sm:flex-row">
        <label className="relative flex-1">
          <span className="sr-only">Search your files</span>
          <input
            id="search-input"
            ref={inputRef}
            autoFocus
            type="search"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder='Search inside your files, e.g. "exact phrase" or word -exclude'
            className="h-11 w-full rounded-lg border border-border bg-background px-4 pr-10 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent"
            maxLength={200}
          />
          <kbd className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 rounded border border-border px-1.5 text-xs text-muted">
            /
          </kbd>
        </label>
        <select
          aria-label="File type"
          value={urlType}
          onChange={(e) => setType(e.target.value as "" | Kind)}
          className="h-11 rounded-lg border border-border bg-background px-3 text-sm"
        >
          {TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </div>

      <div className="mt-3 h-5 text-xs text-muted" aria-live="polite">
        {loading && "Searching…"}
        {!loading && results && (
          <>
            {passageCount} {passageCount === 1 ? "passage" : "passages"} in {results.length}{" "}
            {results.length === 1 ? "file" : "files"} · {data!.took_ms} ms
            {data!.corrected && (
              <>
                {" · showing results for "}
                <span className="font-medium text-foreground">{data!.corrected}</span>
              </>
            )}
          </>
        )}
      </div>

      {error && <p className="mt-4 text-sm text-danger">{error}</p>}

      {!urlQ && (
        <p className="mt-8 text-sm text-muted">
          Search finds the exact passage, then opens the file right there. Use quotes for an exact phrase,{" "}
          <code>or</code> for either word, and <code>-word</code> to exclude.
        </p>
      )}

      {results && results.length === 0 && !loading && (
        <div className="mt-8 rounded-lg border border-border p-5 text-sm">
          <p className="font-medium">No matches for “{urlQ}”{urlType && " in this file type"}.</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
            {urlType && (
              <li>
                <Link href={`/search?${new URLSearchParams({ q: urlQ })}`} className="underline">
                  Search all file types
                </Link>
              </li>
            )}
            {urlQ.includes('"') && <li>Remove the quotes to match the words anywhere, not only as a phrase.</li>}
            {urlQ.trim().split(/\s+/).length > 2 && <li>Try fewer words — every word must appear.</li>}
            <li>Files still being processed become searchable once they show “Ready”.</li>
          </ul>
        </div>
      )}

      <ol className="mt-4 space-y-4">
        {results?.map((r) => (
          <li key={r.file.id} className="rounded-lg border border-border">
            <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-2.5">
              <span className="truncate text-sm font-medium">{r.file.name}</span>
              <span className="shrink-0 rounded bg-border px-1.5 py-0.5 text-[11px] font-medium text-muted uppercase">
                {r.file.kind}
              </span>
            </div>
            <ul className="divide-y divide-border">
              {r.passages.map((p) => (
                <li key={p.chunk_id}>
                  <Link
                    href={passageHref(r.file.id, p, data?.corrected ?? urlQ)}
                    className="flex gap-4 px-4 py-3 text-sm transition-colors hover:bg-border/40 focus-visible:bg-border/40 focus-visible:outline-none"
                  >
                    <span className="w-16 shrink-0 pt-px text-xs font-medium text-muted tabular-nums">
                      {p.t_start != null ? formatTime(p.t_start) : `Page ${p.page}`}
                    </span>
                    <span className="leading-relaxed">
                      <Snippet segments={p.snippet} />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function formatTime(s: number) {
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}
