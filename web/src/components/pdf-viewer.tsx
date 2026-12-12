"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";
import { markTerms, termsRegex } from "@/lib/highlight";

// Must be set in the same module that renders <Document> (see react-pdf docs).
pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();

type Rect = [number, number, number, number];

export function PdfViewer({
  url,
  page,
  highlight,
  terms,
  onPageChange,
}: {
  url: string;
  page: number;
  highlight: Rect[];
  terms: string[];
  onPageChange: (page: number) => void;
}) {
  const [numPages, setNumPages] = useState(0);
  const [width, setWidth] = useState(0);
  const [loadError, setLoadError] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const markRef = useRef<HTMLDivElement>(null);
  const current = numPages ? Math.min(Math.max(1, page), numPages) : page;

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Exact words get a strong mark in the text layer; the whole passage gets a soft tint.
  const re = useMemo(() => termsRegex(terms), [terms]);
  const renderText = useCallback(({ str }: { str: string }) => markTerms(str, re), [re]);

  const scrollToMark = () => markRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-center gap-3 text-sm">
        <button
          disabled={current <= 1}
          onClick={() => onPageChange(current - 1)}
          className="rounded-md border border-border px-2.5 py-1 hover:bg-border/50 disabled:opacity-40"
        >
          ← Page
        </button>
        <span className="text-muted tabular-nums">
          Page {current}
          {numPages ? ` of ${numPages}` : ""}
        </span>
        <button
          disabled={!numPages || current >= numPages}
          onClick={() => onPageChange(current + 1)}
          className="rounded-md border border-border px-2.5 py-1 hover:bg-border/50 disabled:opacity-40"
        >
          Page →
        </button>
      </div>

      <div ref={boxRef} className="w-full">
        {loadError ? (
          <p className="text-sm text-danger">{loadError}</p>
        ) : (
          <Document
            file={url}
            onLoadSuccess={(doc) => setNumPages(doc.numPages)}
            onLoadError={() => setLoadError("Could not load this PDF. The link may have expired: reload the page.")}
            loading={<div className="h-[70vh] animate-pulse rounded-lg bg-border" />}
          >
            {width > 0 && (
              <div className="relative mx-auto w-fit shadow-sm ring-1 ring-border">
                <Page
                  pageNumber={current}
                  width={Math.min(width, 900)}
                  renderAnnotationLayer={false}
                  customTextRenderer={re ? renderText : undefined}
                  onRenderSuccess={highlight.length ? scrollToMark : undefined}
                />
                {/* Rectangles are stored as fractions of the page, so they scale with it. */}
                <div className="pointer-events-none absolute inset-0" aria-hidden>
                  {highlight.map(([x0, y0, x1, y1], i) => (
                    <div
                      key={i}
                      ref={i === 0 ? markRef : undefined}
                      className="absolute rounded-sm bg-yellow-200/35 ring-1 ring-yellow-400/60 mix-blend-multiply"
                      style={{
                        left: `${x0 * 100}%`,
                        top: `${y0 * 100}%`,
                        width: `${(x1 - x0) * 100}%`,
                        height: `${(y1 - y0) * 100}%`,
                      }}
                    />
                  ))}
                </div>
              </div>
            )}
          </Document>
        )}
      </div>
    </div>
  );
}
