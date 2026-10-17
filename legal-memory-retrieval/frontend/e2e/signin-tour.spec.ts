import { execFileSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

// Runs on the "signin" project (password and authenticator code, no single sign-on). The three test accounts come
// from scripts/create_test_accounts.py, the same accounts people use to test by hand.

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const PASSWORD = "tour the harbour ledger 2026";

type Account = { name: string; email: string; secret: string };
let accounts: Record<string, Account> = {};

test.beforeAll(() => {
  execFileSync(path.join(backend, ".venv/bin/python"), ["scripts/create_test_accounts.py", "--password", PASSWORD], { cwd: backend, stdio: "pipe" });
  const text = readFileSync(path.join(backend, "var/test-accounts.txt"), "utf8");
  const blocks = text.split("\n\n");
  for (const b of blocks) {
    const head = /^(Test [A-Za-z-]+)\s+<([^>]+)>/m.exec(b);
    const secret = /authenticator secret: (\S+)/.exec(b);
    if (head && secret) accounts[head[1]] = { name: head[1], email: head[2], secret: secret[1] };
  }
});

function base32(secret: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}
function codeFor(secret: string, at = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const mac = createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = mac[mac.length - 1] & 0x0f;
  return String((mac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** Sign in through the real page: email, Continue, the organization's methods, password, code. */
async function signIn(page: Page, who: Account) {
  // Each code works once: wait for a fresh 30-second step so two sign-ins in a row never reuse one.
  const left = 30 - (Math.floor(Date.now() / 1000) % 30);
  if (left < 30) await page.waitForTimeout(left * 1000 + 200);
  await page.goto("/ui/login");
  await page.getByLabel("Work email").fill(who.email);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("sign-in-org")).toContainText("Harbour");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByTestId("sign-in-code").fill(codeFor(who.secret));
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("topbar")).toBeVisible();
}

function watchFor5xx(page: Page): string[] {
  const failures: string[] = [];
  page.on("response", (r) => {
    if (r.status() >= 500) failures.push(`${r.status()} ${r.url()}`);
  });
  return failures;
}

test("an email of an unknown organization is told so, and a known one shows its firm", async ({ page }) => {
  await page.goto("/ui/login");
  await page.getByLabel("Work email").fill("someone@no-such-firm.example");
  await page.getByRole("button", { name: "Continue" }).click();
  // On a one-firm server every address belongs to the firm; with several, an unknown domain is refused.
  const org = page.getByTestId("sign-in-org");
  const alert = page.getByRole("alert");
  await expect(org.or(alert)).toBeVisible();
  if (await alert.isVisible()) await expect(alert).toContainText("don't recognise that organization");

  await page.goto("/ui/login");
  await page.getByLabel("Work email").fill(accounts["Test Manager"].email);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("sign-in-org")).toContainText("Harbour");
  await page.getByTestId("sign-in-change-email").click();
  await expect(page.getByLabel("Work email")).toBeVisible();
});

test("the manager reaches every page and every Admin section without an error", async ({ page }) => {
  test.setTimeout(240_000);
  const failures = watchFor5xx(page);
  await signIn(page, accounts["Test Manager"]);
  const pages = ["/ui/", "/ui/updates", "/ui/matters", "/ui/calendar", "/ui/documents", "/ui/clients", "/ui/people", "/ui/search", "/ui/settings"];
  for (const p of pages) {
    await page.goto(p);
    await expect(page.getByTestId("topbar")).toBeVisible();
    await expect(page.getByTestId("error-boundary"), `error on ${p}`).toHaveCount(0);
  }
  // Settings: what the manager may do.
  await page.goto("/ui/settings");
  await expect(page.getByTestId("my-roles")).toContainText("Firm administrator");
  await expect(page.getByTestId("my-matters")).toBeVisible();

  // Every Admin section the manager holds a permission for.
  await page.goto("/ui/admin");
  const sections = await page.locator('a[href*="section="], button[data-section]').evaluateAll((els) =>
    els.map((e) => (e as HTMLAnchorElement).href || (e as HTMLElement).dataset.section || "").filter(Boolean));
  const keys = Array.from(new Set(sections.map((h) => new URL(h, "http://x").searchParams.get("section")).filter(Boolean))) as string[];
  const expected = ["organization", "users", "roles", "teams", "signin", "keys", "walls", "requests", "records", "audit", "settings"];
  for (const key of new Set([...keys, ...expected])) {
    await page.goto(`/ui/admin?section=${key}`);
    await expect(page.getByTestId("admin-section-header")).toBeVisible();
    await expect(page.getByTestId("error-boundary"), `error in admin section ${key}`).toHaveCount(0);
  }
  await page.goto("/ui/admin?section=organization");
  await expect(page.getByTestId("admin-organization")).toBeVisible();
  await expect(page.getByTestId("organization-domains")).toContainText("harbourchambers.int");

  // A person's page shows how they sign in.
  await page.goto("/ui/people");
  await page.goto(`/ui/admin?section=users`);
  await expect(page.getByTestId("admin-users")).toContainText("Test Employee");
  expect(failures, "server errors while touring").toEqual([]);
});

test("an employee sees no Admin and their own matters with their level", async ({ page }) => {
  const failures = watchFor5xx(page);
  await signIn(page, accounts["Test Employee"]);
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0);
  await page.goto("/ui/settings");
  await expect(page.getByTestId("my-roles")).toContainText("Fee earner");
  await expect(page.getByTestId("my-matters").locator('[data-testid^="my-level-"]').first()).toHaveText(/Edit|Manage/);
  expect((await page.request.get("/api/admin/organization")).status()).toBe(403);
  await page.goto("/ui/documents");
  await expect(page.getByTestId("add-documents")).toBeVisible(); // a fee earner may add documents
  expect(failures).toEqual([]);
});

test("a read-only person cannot add or create anything, and is told why", async ({ page }) => {
  const failures = watchFor5xx(page);
  await signIn(page, accounts["Test Read-only"]);
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0);
  await page.goto("/ui/documents");
  await expect(page.getByTestId("topbar")).toBeVisible();
  await expect(page.getByTestId("add-documents")).toHaveCount(0);
  await page.goto("/ui/matters");
  await expect(page.getByTestId("matters-new")).toHaveCount(0);
  await page.goto("/ui/settings");
  await expect(page.getByTestId("my-read-only")).toBeVisible();
  await expect(page.getByTestId("my-matters").locator('[data-testid^="my-level-"]').first()).toHaveText("Read");
  expect((await page.request.post("/api/matters", { data: { title: "x" } })).status()).toBeGreaterThanOrEqual(400);
  expect(failures).toEqual([]);
});
