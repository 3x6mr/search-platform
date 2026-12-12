"use client";

import { useEffect, useRef, useState } from "react";
import type { ChunkLocation } from "@/lib/types";

/** Shows a text/markdown file as plain text with the matching passage highlighted. */
export function TextViewer({ url, location }: { url: string; location: ChunkLocation | null }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const markRef = useRef<HTMLElement>(null);

  useEffect(() => {
    let cancelled = false;
    fetch(url)
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((t) => !cancelled && setText(t))
      .catch(() => !cancelled && setError("Could not load this file. Reload the page to try again."));
    return () => {
      cancelled = true;
    };
  }, [url]);

  // Find the passage near its stored offset (offsets count code points; JS strings count UTF-16 units).
  let range: [number, number] | null = null;
  if (text && location?.text) {
    const from = Math.max(0, (location.char_start ?? 0) - 500);
    const at = text.indexOf(location.text, from);
    const found = at >= 0 ? at : text.indexOf(location.text);
    if (found >= 0) range = [found, found + location.text.length];
  }

  useEffect(() => {
    markRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [range?.[0]]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <p className="text-sm text-danger">{error}</p>;
  if (text === null) return <div className="h-[60vh] animate-pulse rounded-lg bg-border" />;

  return (
    <pre className="max-h-[75vh] overflow-auto rounded-lg border border-border p-5 font-sans text-sm leading-relaxed whitespace-pre-wrap">
      {range ? (
        <>
          {text.slice(0, range[0])}
          <mark ref={markRef} className="rounded-sm bg-yellow-200 text-inherit dark:bg-yellow-500/30">
            {text.slice(range[0], range[1])}
          </mark>
          {text.slice(range[1])}
        </>
      ) : (
        text
      )}
    </pre>
  );
}
