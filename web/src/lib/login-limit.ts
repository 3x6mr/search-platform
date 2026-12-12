/**
 * Sign-in attempt limit per IP and per email (in memory, per server instance):
 * 5 failed attempts in 10 minutes locks that key until the window passes.
 * Supabase Auth adds its own limits behind this.
 */
const WINDOW_MS = 10 * 60 * 1000;
const MAX_FAILURES = 5;
const failures = new Map<string, number[]>();

function recent(key: string, now: number) {
  const list = (failures.get(key) ?? []).filter((t) => now - t < WINDOW_MS);
  failures.set(key, list);
  return list;
}

/** Seconds to wait before another attempt is allowed, or 0. */
export function loginBlockedFor(keys: string[], now = Date.now()): number {
  let wait = 0;
  for (const key of keys) {
    const list = recent(key, now);
    if (list.length >= MAX_FAILURES) wait = Math.max(wait, Math.ceil((list[0] + WINDOW_MS - now) / 1000));
  }
  return wait;
}

export function recordLoginFailure(keys: string[], now = Date.now()) {
  for (const key of keys) recent(key, now).push(now);
  if (failures.size > 10_000) {
    for (const [k, v] of failures) if (!v.some((t) => now - t < WINDOW_MS)) failures.delete(k);
  }
}

export function clearLoginFailures(keys: string[]) {
  for (const key of keys) failures.delete(key);
}
