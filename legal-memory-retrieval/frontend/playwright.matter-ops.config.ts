import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  testMatch: /matter-ops\.spec\.ts$/,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_MATTER_OPS_URL ?? "http://127.0.0.1:5188",
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    trace: "retain-on-failure",
  },
});
