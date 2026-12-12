import { existsSync } from "node:fs";
import { defineConfig, devices } from "@playwright/test";

// Demo-account sign-in for the end-to-end test lives in web/.env.e2e (gitignored).
if (existsSync(".env.e2e")) process.loadEnvFile(".env.e2e");

// Runs against an app that is already up (web + API + worker), locally or deployed:
//   npm run e2e   (reads E2E_EMAIL / E2E_PASSWORD from .env.e2e, or the environment)
export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 15_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
