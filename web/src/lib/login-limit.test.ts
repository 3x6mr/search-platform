import { describe, expect, it } from "vitest";
import { clearLoginFailures, loginBlockedFor, recordLoginFailure } from "./login-limit";

describe("login limit", () => {
  it("blocks after 5 failures and reopens after the window", () => {
    const keys = ["ip:1.2.3.4", "email:a@b.c"];
    const t0 = 1_000_000;
    for (let i = 0; i < 4; i++) recordLoginFailure(keys, t0 + i);
    expect(loginBlockedFor(keys, t0 + 10)).toBe(0);
    recordLoginFailure(keys, t0 + 20);
    expect(loginBlockedFor(keys, t0 + 30)).toBeGreaterThan(500);
    expect(loginBlockedFor(["email:a@b.c"], t0 + 10 * 60 * 1000 + 1)).toBe(0);
    clearLoginFailures(keys);
  });

  it("a success clears the count", () => {
    const keys = ["ip:5.6.7.8"];
    for (let i = 0; i < 5; i++) recordLoginFailure(keys, 1);
    clearLoginFailures(keys);
    expect(loginBlockedFor(keys, 2)).toBe(0);
  });
});
