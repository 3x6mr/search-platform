/**
 * Resumable multipart upload, straight from the browser to object storage.
 *
 * Parts go up 3 at a time, each retried with exponential backoff. Progress is
 * saved in localStorage, so after a reload or network drop the same file picks
 * up where it stopped: the API reports which parts already arrived.
 */
import { validateFile } from "./rules";

export type PartUrl = { part_number: number; url: string };
export type InitResponse = { file_id: string; part_size: number; parts: PartUrl[] };
export type PartsResponse = { part_size: number; uploaded: number[]; parts: PartUrl[] };

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface UploadTransport {
  init(file: { name: string; size: number; type: string }): Promise<InitResponse>;
  parts(fileId: string): Promise<PartsResponse>;
  complete(fileId: string): Promise<void>;
  /** PUT one part; resolves when stored. Reports bytes sent for this part. */
  putPart(url: string, body: Blob, onProgress: (sent: number) => void, signal?: AbortSignal): Promise<void>;
}

export interface ResumeStore {
  get(key: string): string | null;
  set(key: string, value: string): void;
  remove(key: string): void;
}

export type UploadOptions = {
  transport: UploadTransport;
  store: ResumeStore;
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
  concurrency?: number;
  maxAttempts?: number;
  sleep?: (ms: number) => Promise<void>;
};

export function resumeKey(file: File): string {
  return `upload:v1:${file.name}:${file.size}:${file.lastModified}`;
}

const defaultSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export async function uploadFile(file: File, opts: UploadOptions): Promise<string> {
  const invalid = validateFile(file);
  if (invalid) throw new ApiError(400, invalid);

  const { transport, store, signal } = opts;
  const concurrency = opts.concurrency ?? 3;
  const maxAttempts = opts.maxAttempts ?? 5;
  const sleep = opts.sleep ?? defaultSleep;
  const key = resumeKey(file);

  // 1. Resume an earlier attempt if the API still knows it, else start fresh.
  let fileId = store.get(key);
  let partSize: number;
  let urls: PartUrl[];
  let done = new Set<number>();
  if (fileId) {
    try {
      const res = await transport.parts(fileId);
      partSize = res.part_size;
      urls = res.parts;
      done = new Set(res.uploaded);
    } catch (err) {
      if (!(err instanceof ApiError) || (err.status !== 404 && err.status !== 409)) throw err;
      fileId = null;
    }
  }
  if (!fileId) {
    const res = await transport.init({ name: file.name, size: file.size, type: file.type });
    fileId = res.file_id;
    partSize = res.part_size;
    urls = res.parts;
    store.set(key, fileId);
  }
  const id = fileId;

  // 2. Upload the missing parts.
  const sent = new Map<number, number>();
  for (const n of done) sent.set(n, Math.min(partSize!, file.size - (n - 1) * partSize!));
  const report = () => {
    let total = 0;
    for (const v of sent.values()) total += v;
    opts.onProgress?.(Math.min(1, total / file.size));
  };
  report();

  const urlFor = new Map(urls!.map((p) => [p.part_number, p.url]));
  const queue = urls!.map((p) => p.part_number).filter((n) => !done.has(n));

  async function refreshUrls() {
    const res = await transport.parts(id);
    for (const p of res.parts) urlFor.set(p.part_number, p.url);
  }

  async function sendPart(n: number) {
    const start = (n - 1) * partSize!;
    const blob = file.slice(start, Math.min(start + partSize!, file.size));
    for (let attempt = 1; ; attempt++) {
      signal?.throwIfAborted();
      try {
        await transport.putPart(urlFor.get(n)!, blob, (b) => {
          sent.set(n, b);
          report();
        }, signal);
        sent.set(n, blob.size);
        report();
        return;
      } catch (err) {
        if (signal?.aborted) throw err;
        sent.set(n, 0);
        report();
        if (attempt >= maxAttempts) throw new ApiError(0, "Network problem: upload paused. Retry to resume.");
        // A 403 usually means the presigned URL expired: get fresh ones.
        if (err instanceof ApiError && err.status === 403) await refreshUrls();
        await sleep(Math.min(30_000, 1000 * 2 ** (attempt - 1)) * (0.5 + Math.random() / 2));
      }
    }
  }

  const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
    for (let n = queue.shift(); n !== undefined; n = queue.shift()) await sendPart(n);
  });
  await Promise.all(workers);

  // 3. Assemble and queue for processing.
  await transport.complete(id);
  store.remove(key);
  opts.onProgress?.(1);
  return id;
}
