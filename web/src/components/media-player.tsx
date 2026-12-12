"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Highlighted } from "@/components/highlighted";
import { formatTime } from "@/components/search-view";
import { api } from "@/lib/browser-api";
import { termsRegex } from "@/lib/highlight";

type Line = { id: number; t_start: number; t_end: number; text: string };

export function MediaPlayer({
  fileId,
  kind,
  url,
  start,
  activeChunk,
  terms,
  onRefreshUrl,
}: {
  fileId: string;
  kind: "video" | "audio";
  url: string;
  start: number | null;
  activeChunk: number | null;
  terms: string[];
  onRefreshUrl: () => Promise<void>;
}) {
  const mediaRef = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const listRef = useRef<HTMLOListElement>(null);
  const resumeAt = useRef<number | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [now, setNow] = useState(0);
  const [follow, setFollow] = useState(true);
  const re = useMemo(() => termsRegex(terms), [terms]);

  useEffect(() => {
    let cancelled = false;
    api<{ lines: Line[] }>(`/files/${fileId}/transcript`)
      .then((r) => !cancelled && setLines(r.lines))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [fileId]);

  // Jump to the passage we came for (and again whenever a different match is chosen).
  useEffect(() => {
    const el = mediaRef.current;
    if (!el || start == null) return;
    const seek = () => {
      el.currentTime = start;
      void el.play().catch(() => {}); // autoplay may be blocked; the position is still set
    };
    if (el.readyState >= 1) seek();
    else el.addEventListener("loadedmetadata", seek, { once: true });
    setFollow(true);
    return () => el.removeEventListener("loadedmetadata", seek);
  }, [start, activeChunk]);

  // The signed link changed (renewed after expiry): continue where playback was.
  useEffect(() => {
    const el = mediaRef.current;
    const at = resumeAt.current;
    if (!el || at == null) return;
    const restore = () => {
      el.currentTime = at;
      void el.play().catch(() => {});
      resumeAt.current = null;
    };
    el.addEventListener("loadedmetadata", restore, { once: true });
    return () => el.removeEventListener("loadedmetadata", restore);
  }, [url]);

  const current = useMemo(() => {
    let found = -1;
    for (let i = 0; i < lines.length && lines[i].t_start <= now + 0.05; i++) found = i;
    return found;
  }, [lines, now]);

  useEffect(() => {
    if (!follow || current < 0) return;
    listRef.current
      ?.querySelector<HTMLElement>(`[data-index="${current}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [current, follow]);

  function seekTo(t: number) {
    const el = mediaRef.current;
    if (!el) return;
    el.currentTime = t;
    void el.play().catch(() => {});
    setFollow(true);
  }

  async function onError() {
    // Most likely the 5-minute signed link expired mid-playback: renew it once.
    const el = mediaRef.current;
    if (resumeAt.current != null) return;
    resumeAt.current = el?.currentTime ?? now;
    await onRefreshUrl();
  }

  const common = {
    ref: mediaRef,
    src: url,
    controls: true,
    preload: "metadata" as const,
    onTimeUpdate: () => setNow(mediaRef.current?.currentTime ?? 0),
    onError,
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="min-w-0">
        {kind === "video" ? (
          <video {...common} playsInline className="aspect-video w-full rounded-lg bg-black" />
        ) : (
          <div className="rounded-lg border border-border p-6">
            <audio {...common} className="w-full" />
          </div>
        )}
      </div>

      <section aria-label="Transcript" className="min-w-0 rounded-lg border border-border">
        <header className="flex items-center justify-between border-b border-border px-3 py-2 text-xs text-muted">
          <span>Transcript</span>
          {!follow && (
            <button onClick={() => setFollow(true)} className="hover:underline">
              Follow playback
            </button>
          )}
        </header>
        {lines.length === 0 ? (
          <p className="p-3 text-sm text-muted">No speech was found in this recording.</p>
        ) : (
          <ol
            ref={listRef}
            onWheel={() => setFollow(false)}
            onTouchMove={() => setFollow(false)}
            className="max-h-[60vh] overflow-y-auto p-1 text-sm leading-relaxed"
          >
            {lines.map((line, i) => {
              const isMatch = line.id === activeChunk;
              return (
                <li key={line.id} data-index={i}>
                  <button
                    onClick={() => seekTo(line.t_start)}
                    aria-current={i === current ? "true" : undefined}
                    className={[
                      "flex w-full gap-3 rounded-md px-2 py-1.5 text-left hover:bg-border/40",
                      i === current ? "bg-border/60" : "",
                      isMatch ? "ring-1 ring-yellow-400/70" : "",
                    ].join(" ")}
                  >
                    <span className="w-12 shrink-0 pt-px font-mono text-xs text-muted tabular-nums">
                      {formatTime(line.t_start)}
                    </span>
                    <span>
                      <Highlighted text={line.text} re={re} />
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </div>
  );
}
