import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, "..");
const PORT = Number(process.env.E2E_PORT ?? 8010);
// Second stack with firm sign-in on: API with AUTH_ENABLED + OIDC against scripts/fake_idp.py.
const AUTH_PORT = 8011;
const IDP_PORT = 8012;
const python = `"${path.join(backendDir, ".venv/bin/python")}"`;
// Third stack: the MVP build (plan 21), with every optional feature left at its default (off).
const MVP_PORT = 8013;
// Fourth stack: sign-in with a password and an authenticator code (no single sign-on), run by signin.spec.ts.
const SIGNIN_PORT = 8014;
// Point the mvp specs at a server you already have running (e.g. a Vite dev server) and skip starting any.
const MVP_URL = process.env.E2E_MVP_URL;
// The older specs cover features the MVP build switches off, so their server switches them back on.
const ALL_FEATURES = {
  FEATURE_MATTER_OPS: "false",
  FEATURE_ASSISTANT: "true",
  FEATURE_AI_REVIEW: "true",
  FEATURE_RESEARCH: "true",
  FEATURE_WORD_EDITOR: "true",
  FEATURE_PROJECTS: "true",
  FEATURE_KNOWLEDGE: "true",
  // …and assume a matter opens as soon as it is created (the MVP default asks for a conflict check first).
  FIRM_SETTING_DEFAULTS: JSON.stringify({ "matters.require_conflict_check": false, "matters.closed_read_only": false, "documents.require_version_comment": false, "walls.two_person_removal": false }),
};
// Four API processes × three DB logins must fit under Postgres's local max_connections (100).
const E2E_POOLS = { DB_POOL_MIN_SIZE: "1", DB_POOL_MAX_SIZE: "6" };
// Older projects still use the shared caller header. The MVP project uses its
// own API-only fixture and explicit browser personas so access tests stay valid.
const LEGACY_CALLER = process.env.E2E_DEV_MEMBER
  ? { extraHTTPHeaders: { "X-Member-Id": process.env.E2E_DEV_MEMBER } }
  : {};
// Anchored to the file name: a checkout's own folder may contain "mvp-".
const MVP_SPECS = /[\\/]mvp-[^\\/]*\.spec\.ts$/;
// ask-release-judgment.spec.ts runs only with playwright.release.config.ts (it needs E2E_RELEASE_CASES / E2E_RELEASE_OUT).
// The GenOffice editor spec runs only against a server you started (E2E_GENOFFICE_URL), on a private database.
const GENOFFICE_SPEC = /[\\/]genoffice\.spec\.ts$/;
const GENOFFICE_URL = process.env.E2E_GENOFFICE_URL;

/**
 * End-to-end tests drive the built SPA (`npm run build` → ../static) served by the
 * real API against the seeded Postgres. Expected values are read from the API at
 * test time — nothing in the UI or the tests is hard-coded demo data.
 *
 *   python scripts/migrate.py && python scripts/seed_demo.py   # once
 *   npm run build && npm run test:e2e
 */
export default defineConfig({
  testDir: "./e2e",
  globalTeardown: "./e2e/global-teardown.ts",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  // Specs share one seeded database and some change access or pins; run them one at a time.
  workers: 1,
  reporter: [["list"]],
  use: {
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    trace: "retain-on-failure",
  },
  projects: [
    ...(GENOFFICE_URL ? [{ name: "genoffice", testMatch: GENOFFICE_SPEC, use: { baseURL: GENOFFICE_URL } }] : []),
    { name: "app", testIgnore: [/matter-ops\.spec\.ts/, /ask-release-judgment\.spec\.ts/, /auth\.spec\.ts/, /signin(-[a-z]+)?\.spec\.ts/, MVP_SPECS, GENOFFICE_SPEC], use: { baseURL: `http://127.0.0.1:${PORT}`, ...LEGACY_CALLER } },
    { name: "signin", testMatch: /signin(-[a-z]+)?\.spec\.ts/, use: { baseURL: `http://127.0.0.1:${SIGNIN_PORT}`, ...LEGACY_CALLER } },
    { name: "auth", testMatch: /auth\.spec\.ts/, use: { baseURL: `http://127.0.0.1:${AUTH_PORT}`, ...LEGACY_CALLER } },
    { name: "mvp", testMatch: MVP_SPECS, use: { baseURL: MVP_URL ?? `http://127.0.0.1:${MVP_PORT}` } },
  ],
  webServer: MVP_URL || GENOFFICE_URL ? [] : [
    {
      command: `${python} -m uvicorn app.api.main:app --port ${PORT}`,
      cwd: backendDir,
      url: `http://127.0.0.1:${PORT}/api/system/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      // Models are cached locally; offline mode stops a flaky network from stalling their load.
      env: { AUTH_ENABLED: "false", HF_HUB_OFFLINE: "1", TRANSFORMERS_OFFLINE: "1", ...ALL_FEATURES, ...E2E_POOLS, WEBHOOKS_ALLOW_PRIVATE: "true" },
    },
    {
      command: `${python} -m uvicorn app.api.main:app --port ${MVP_PORT}`,
      cwd: backendDir,
      url: `http://127.0.0.1:${MVP_PORT}/api/system/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        AUTH_ENABLED: "false", HF_HUB_OFFLINE: "1", TRANSFORMERS_OFFLINE: "1",
        ...Object.fromEntries(Object.keys(ALL_FEATURES).filter((k) => k.startsWith("FEATURE_")).map((k) => [k, "false"])),
        FIRM_SETTING_DEFAULTS: "",
        // The webhook spec's receiver listens on this machine, over plain http.
        WEBHOOKS_ALLOW_PRIVATE: "true",
        ...E2E_POOLS,
      },
    },
    {
      command: `${python} -m uvicorn app.api.main:app --port ${SIGNIN_PORT}`,
      cwd: backendDir,
      url: `http://127.0.0.1:${SIGNIN_PORT}/api/system/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        AUTH_ENABLED: "true", SESSION_COOKIE_SECURE: "false", ALLOW_API_KEY_BROWSER_LOGIN: "false",
        HF_HUB_OFFLINE: "1", TRANSFORMERS_OFFLINE: "1", WEBHOOKS_ALLOW_PRIVATE: "true", OIDC_ISSUER: "",
        FEATURE_ASSISTANT: "true", // the Word add-in's API
        PUBLIC_BASE_URL: `http://127.0.0.1:${SIGNIN_PORT}`,
        ...E2E_POOLS,
      },
    },
    {
      command: `${python} scripts/fake_idp.py --port ${IDP_PORT}`,
      cwd: backendDir,
      // The member the fake IdP signs in as (must exist in the seeded database).
      env: { FAKE_IDP_EMAIL: process.env.E2E_SIGNIN_EMAIL ?? "helena.voss@harbourchambers.int" },
      url: `http://127.0.0.1:${IDP_PORT}/.well-known/openid-configuration`,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: `${python} -m uvicorn app.api.main:app --port ${AUTH_PORT}`,
      cwd: backendDir,
      url: `http://127.0.0.1:${AUTH_PORT}/api/system/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        AUTH_ENABLED: "true",
        OIDC_ISSUER: `http://127.0.0.1:${IDP_PORT}`,
        OIDC_CLIENT_ID: "precentis-e2e",
        OIDC_CLIENT_SECRET: "e2e-secret",
        OIDC_REDIRECT_URI: `http://127.0.0.1:${AUTH_PORT}/api/auth/callback`,
        SESSION_COOKIE_SECURE: "false",
        ALLOW_API_KEY_BROWSER_LOGIN: "false",
        WEBHOOKS_ALLOW_PRIVATE: "true",
        ...E2E_POOLS,
      },
    },
  ],
});
