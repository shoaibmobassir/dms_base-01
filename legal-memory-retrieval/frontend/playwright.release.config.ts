import { defineConfig } from "@playwright/test";

/**
 * Release check for the Ask judgment path. Runs against a server you started yourself on a private
 * database (E2E_RELEASE_URL); it starts nothing, so it cannot touch the shared development database.
 *
 *   E2E_RELEASE_CASES=cases.json E2E_RELEASE_OUT=out npx playwright test -c playwright.release.config.ts
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: /ask-release-judgment\.spec\.ts$/,
  timeout: 240_000,
  expect: { timeout: 30_000 },
  workers: Number(process.env.E2E_RELEASE_WORKERS ?? 3),
  fullyParallel: true,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_RELEASE_URL ?? "http://127.0.0.1:8021",
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    trace: "off",
    screenshot: "off",
  },
});
