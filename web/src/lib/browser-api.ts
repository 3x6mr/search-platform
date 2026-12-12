"use client";

import { env } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";
import { ApiError, type UploadTransport } from "@/lib/upload/engine";

async function token(): Promise<string> {
  const { data } = await createClient().auth.getSession();
  const t = data.session?.access_token;
  if (!t) throw new ApiError(401, "Your session expired. Sign in again.");
  return t;
}

/** Calls the FastAPI backend from the browser with the user's access token. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${env.apiUrl}${path}`, {
      ...init,
      headers: {
        ...init.headers,
        Authorization: `Bearer ${await token()}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      },
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and retry.");
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status}).`;
    let ref = res.headers.get("X-Request-ID");
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      if (typeof body.request_id === "string") ref = body.request_id;
    } catch {}
    if (res.status === 429) {
      const wait = Number(res.headers.get("Retry-After"));
      if (wait > 0) detail = `${detail} (about ${wait}s)`;
    }
    // Server-side failures carry a reference that matches the server logs.
    if (res.status >= 500 && ref) detail = `${detail} Reference: ${ref}`;
    throw new ApiError(res.status, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** PUT with upload progress (fetch can't report upload progress; XHR can). */
function putWithProgress(
  url: string,
  body: Blob,
  onProgress: (sent: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ApiError(xhr.status, `Storage answered ${xhr.status}`));
    xhr.onerror = () => reject(new ApiError(0, "Network error"));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(body);
  });
}

export const browserTransport: UploadTransport = {
  init: (f) =>
    api("/uploads/init", { method: "POST", body: JSON.stringify({ name: f.name, size: f.size, mime: f.type }) }),
  parts: (id) => api(`/uploads/${id}/parts`),
  complete: (id) => api(`/uploads/${id}/complete`, { method: "POST" }),
  putPart: putWithProgress,
};

export const localResumeStore = {
  get: (k: string) => window.localStorage.getItem(k),
  set: (k: string, v: string) => window.localStorage.setItem(k, v),
  remove: (k: string) => window.localStorage.removeItem(k),
};
