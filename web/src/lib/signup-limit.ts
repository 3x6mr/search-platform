/**
 * Sign-up limit per IP (in memory, per server instance): 3 attempts an hour.
 * Supabase Auth applies its own project-wide limits behind this.
 */
const WINDOW_MS = 60 * 60 * 1000;
const MAX_ATTEMPTS = 3;
const attempts = new Map<string, number[]>();

/** Seconds to wait before another sign-up is allowed from this IP, or 0. */
export function signupBlockedFor(ip: string, now = Date.now()): number {
  const list = (attempts.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  attempts.set(ip, list);
  return list.length >= MAX_ATTEMPTS
    ? Math.ceil((list[0] + WINDOW_MS - now) / 1000)
    : 0;
}

export function recordSignup(ip: string, now = Date.now()) {
  attempts.set(ip, [
    ...(attempts.get(ip) ?? []).filter((t) => now - t < WINDOW_MS),
    now,
  ]);
  if (attempts.size > 10_000) {
    for (const [k, v] of attempts)
      if (!v.some((t) => now - t < WINDOW_MS)) attempts.delete(k);
  }
}
