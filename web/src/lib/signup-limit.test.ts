import { describe, expect, it } from "vitest";
import { recordSignup, signupBlockedFor } from "./signup-limit";

describe("sign-up limit", () => {
  it("allows 3 sign-ups an hour per IP, then waits", () => {
    const t0 = 5_000_000;
    for (let i = 0; i < 3; i++) {
      expect(signupBlockedFor("9.9.9.9", t0 + i)).toBe(0);
      recordSignup("9.9.9.9", t0 + i);
    }
    expect(signupBlockedFor("9.9.9.9", t0 + 10)).toBeGreaterThan(3500);
    expect(signupBlockedFor("8.8.8.8", t0 + 10)).toBe(0); // other IPs unaffected
    expect(signupBlockedFor("9.9.9.9", t0 + 60 * 60 * 1000 + 1)).toBe(0); // reopens after an hour
  });
});
