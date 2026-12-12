"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, browserTransport, localResumeStore } from "@/lib/browser-api";
import { uploadFile } from "@/lib/upload/engine";
import { ACCEPT_ATTR, validateFile } from "@/lib/upload/rules";

type FileRow = {
  id: string;
  name: string;
  kind: string;
  status: "uploading" | "queued" | "processing" | "ready" | "failed";
  size_bytes: number;
  error: string | null;
  created_at: string;
};

type Transfer = {
  key: string;
  file: File;
  progress: number;
  state: "uploading" | "error" | "done";
  error?: string;
};

const ACTIVE = new Set(["uploading", "queued", "processing"]);

export function FileManager() {
  const [files, setFiles] = useState<FileRow[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [transfers, setTransfers] = useState<Transfer[]>([]);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // Bumping this asks the list effect to fetch again (after an upload finishes).
  const [reloadTick, setReloadTick] = useState(0);
  const refresh = useCallback(() => setReloadTick((n) => n + 1), []);

  const busy =
    transfers.some((t) => t.state === "uploading") || (files ?? []).some((f) => ACTIVE.has(f.status));

  // Load the list now, and every 2 s while anything is still uploading or processing.
  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const res = await api<{ files: FileRow[] }>("/files");
        if (cancelled) return;
        setFiles(res.files);
        setListError(null);
      } catch (e) {
        if (!cancelled) setListError(e instanceof Error ? e.message : "Could not load your files.");
      }
    };
    void load();
    const id = busy ? setInterval(load, 2000) : undefined;
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [busy, reloadTick]);

  const update = (key: string, patch: Partial<Transfer>) =>
    setTransfers((ts) => ts.map((t) => (t.key === key ? { ...t, ...patch } : t)));

  const start = useCallback(
    async (file: File, key: string) => {
      update(key, { state: "uploading", error: undefined });
      try {
        await uploadFile(file, {
          transport: browserTransport,
          store: localResumeStore,
          onProgress: (p) => update(key, { progress: p }),
        });
        update(key, { state: "done", progress: 1 });
        setTransfers((ts) => ts.filter((t) => t.key !== key));
      } catch (e) {
        update(key, { state: "error", error: e instanceof Error ? e.message : "Upload failed." });
      }
      void refresh();
    },
    [refresh],
  );

  async function remove(f: FileRow) {
    if (!window.confirm(`Delete “${f.name}”? This removes the file and its search results.`)) return;
    setFiles((fs) => fs?.filter((x) => x.id !== f.id) ?? fs);
    try {
      await api(`/files/${f.id}`, { method: "DELETE" });
    } catch (e) {
      setListError(e instanceof Error ? e.message : "Could not delete the file.");
    }
    refresh();
  }

  async function retry(f: FileRow) {
    try {
      await api(`/files/${f.id}/retry`, { method: "POST" });
    } catch (e) {
      setListError(e instanceof Error ? e.message : "Could not retry the file.");
    }
    refresh();
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    for (const file of Array.from(list)) {
      const key = `${file.name}:${file.size}:${file.lastModified}:${Math.random()}`;
      const invalid = validateFile(file);
      setTransfers((ts) => [
        ...ts,
        { key, file, progress: 0, state: invalid ? "error" : "uploading", error: invalid ?? undefined },
      ]);
      if (!invalid) void start(file, key);
    }
  }

  return (
    <div className="space-y-8">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          addFiles(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors ${
          dragging ? "border-accent bg-accent/5" : "border-border"
        }`}
      >
        <p className="text-sm font-medium">Drop files here</p>
        <p className="mt-1 text-xs text-muted">PDF, DOCX, TXT, MD, MP4, MOV, WEBM or MP3 · up to 50 MB each</p>
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="mt-4 h-9 rounded-md bg-foreground px-4 text-sm font-medium text-background hover:opacity-90"
        >
          Choose files
        </button>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT_ATTR}
          className="sr-only"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {transfers.length > 0 && (
        <ul className="space-y-3" aria-label="Uploads in progress">
          {transfers.map((t) => (
            <li key={t.key} className="rounded-lg border border-border p-3 text-sm">
              <div className="flex items-center justify-between gap-4">
                <span className="truncate font-medium">{t.file.name}</span>
                {t.state === "error" ? (
                  <span className="flex shrink-0 items-center gap-3">
                    {validateFile(t.file) === null && (
                      <button className="font-medium text-accent hover:underline" onClick={() => start(t.file, t.key)}>
                        Retry
                      </button>
                    )}
                    <button
                      className="text-muted hover:underline"
                      onClick={() => setTransfers((ts) => ts.filter((x) => x.key !== t.key))}
                    >
                      Dismiss
                    </button>
                  </span>
                ) : (
                  <span className="shrink-0 tabular-nums text-muted">{Math.round(t.progress * 100)}%</span>
                )}
              </div>
              {t.state === "error" ? (
                <p role="alert" className="mt-1 text-danger">
                  {t.error}
                </p>
              ) : (
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border" role="progressbar"
                  aria-valuenow={Math.round(t.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
                  <div className="h-full bg-accent transition-[width]" style={{ width: `${t.progress * 100}%` }} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      <section aria-label="Your files">
        {listError && <p className="text-sm text-danger">{listError}</p>}
        {files === null && !listError && <div className="h-24 animate-pulse rounded-lg bg-border" />}
        {files?.length === 0 && (
          <p className="text-sm text-muted">No files yet. Upload one to make it searchable.</p>
        )}
        {files && files.length > 0 && (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {files.map((f) => (
              <li key={f.id} className="flex items-center justify-between gap-4 px-4 py-3 text-sm">
                <div className="min-w-0">
                  {f.status === "ready" ? (
                    <Link href={`/files/${f.id}`} className="block truncate font-medium hover:underline">
                      {f.name}
                    </Link>
                  ) : (
                    <p className="truncate font-medium">{f.name}</p>
                  )}
                  <p className="text-xs text-muted">
                    {f.kind.toUpperCase()} · {formatBytes(f.size_bytes)}
                    {f.error ? ` · ${f.error}` : ""}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  <StatusChip status={f.status} />
                  {f.status === "failed" && (
                    <button
                      onClick={() => retry(f)}
                      className="text-xs text-muted hover:text-foreground"
                      aria-label={`Retry ${f.name}`}
                    >
                      Retry
                    </button>
                  )}
                  <button
                    onClick={() => remove(f)}
                    className="text-xs text-muted hover:text-danger"
                    aria-label={`Delete ${f.name}`}
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

const CHIP: Record<FileRow["status"], [string, string]> = {
  uploading: ["Uploading", "bg-border text-muted"],
  queued: ["Queued", "bg-border text-muted"],
  processing: ["Processing…", "bg-accent/15 text-accent"],
  ready: ["Ready", "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"],
  failed: ["Failed", "bg-danger/15 text-danger"],
};

function StatusChip({ status }: { status: FileRow["status"] }) {
  const [label, cls] = CHIP[status];
  return <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${cls}`}>{label}</span>;
}

function formatBytes(n: number) {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
