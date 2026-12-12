import { describe, expect, it } from "vitest";
import { ApiError, resumeKey, uploadFile, type UploadTransport } from "./engine";

const MB = 1024 * 1024;
const PART = 8 * MB;

function makeFile(size: number, name = "report.pdf") {
  return new File([new Uint8Array(size)], name, { lastModified: 1_700_000_000_000 });
}

function memoryStore() {
  const m = new Map<string, string>();
  return {
    m,
    get: (k: string) => m.get(k) ?? null,
    set: (k: string, v: string) => void m.set(k, v),
    remove: (k: string) => void m.delete(k),
  };
}

function fakeTransport(opts: { uploaded?: number[]; failTimes?: Record<number, number> } = {}) {
  const puts: number[] = [];
  const failures = { ...opts.failTimes };
  const calls = { init: 0, parts: 0, complete: 0 };
  const partsFor = (size: number) =>
    Array.from({ length: Math.ceil(size / PART) }, (_, i) => ({
      part_number: i + 1,
      url: `https://r2.test/p${i + 1}`,
    }));
  let size = 0;
  const t: UploadTransport = {
    async init(f) {
      calls.init++;
      size = f.size;
      return { file_id: "file-1", part_size: PART, parts: partsFor(f.size) };
    },
    async parts() {
      calls.parts++;
      return { part_size: PART, uploaded: opts.uploaded ?? [], parts: partsFor(size || 20 * MB) };
    },
    async complete() {
      calls.complete++;
    },
    async putPart(url, body, onProgress) {
      const n = Number(url.split("p").pop());
      if (failures[n]) {
        failures[n]--;
        throw new Error("network down");
      }
      onProgress(body.size);
      puts.push(n);
    },
  };
  return { t, puts, calls };
}

const noSleep = async () => {};

describe("uploadFile", () => {
  it("uploads every part, completes, and clears the resume entry", async () => {
    const file = makeFile(20 * MB);
    const store = memoryStore();
    const { t, puts, calls } = fakeTransport();
    const progress: number[] = [];

    const id = await uploadFile(file, { transport: t, store, sleep: noSleep, onProgress: (f) => progress.push(f) });

    expect(id).toBe("file-1");
    expect(puts.sort()).toEqual([1, 2, 3]);
    expect(calls.complete).toBe(1);
    expect(store.m.size).toBe(0);
    expect(progress.at(-1)).toBe(1);
  });

  it("resumes: skips parts the API says already arrived", async () => {
    const file = makeFile(20 * MB);
    const store = memoryStore();
    store.set(resumeKey(file), "file-1");
    const { t, puts, calls } = fakeTransport({ uploaded: [1, 2] });

    await uploadFile(file, { transport: t, store, sleep: noSleep });

    expect(calls.init).toBe(0);
    expect(puts).toEqual([3]);
  });

  it("starts over when the saved upload is gone", async () => {
    const file = makeFile(MB);
    const store = memoryStore();
    store.set(resumeKey(file), "stale");
    const { t, calls } = fakeTransport();
    t.parts = async () => {
      throw new ApiError(404, "File not found.");
    };

    await uploadFile(file, { transport: t, store, sleep: noSleep });
    expect(calls.init).toBe(1);
  });

  it("retries a failing part, then succeeds", async () => {
    const { t, puts } = fakeTransport({ failTimes: { 2: 2 } });
    await uploadFile(makeFile(20 * MB), { transport: t, store: memoryStore(), sleep: noSleep });
    expect(puts.sort()).toEqual([1, 2, 3]);
  });

  it("gives up after max attempts and keeps the resume entry", async () => {
    const file = makeFile(20 * MB);
    const store = memoryStore();
    const { t, calls } = fakeTransport({ failTimes: { 2: 99 } });

    await expect(uploadFile(file, { transport: t, store, sleep: noSleep, maxAttempts: 3 })).rejects.toThrow(
      /Retry to resume/,
    );
    expect(calls.complete).toBe(0);
    expect(store.get(resumeKey(file))).toBe("file-1");
  });

  it("rejects files over 50 MB and wrong types before calling the API", async () => {
    const { t, calls } = fakeTransport();
    await expect(uploadFile(makeFile(51 * MB), { transport: t, store: memoryStore() })).rejects.toThrow(/50 MB/);
    await expect(uploadFile(makeFile(MB, "x.exe"), { transport: t, store: memoryStore() })).rejects.toThrow(
      /Unsupported/,
    );
    expect(calls.init).toBe(0);
  });
});
