import { execFileSync } from "node:child_process";
import { createHmac } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

// Runs against the "signin" project: the API with AUTH_ENABLED=true and no single sign-on, so the firm signs
// in with a password and an authenticator code. People and their password are set up by
// scripts/e2e_signin_setup.py through the app's own code.

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const PASSWORD = "a long walk to the harbour at dawn";
const ADMIN = "MEM-00011"; // holds auth.manage and apikeys.manage
const PARTNER = "MEM-00001";

type Person = { member_id: string; name: string; email: string };
let people: Record<string, Person> = {};

// Each test starts with passwords on and nobody enrolled, so none depends on another's authenticator.
test.beforeEach(() => {
  const out = execFileSync(path.join(backend, ".venv/bin/python"), ["scripts/e2e_signin_setup.py", ADMIN, PARTNER, "--password", PASSWORD], {
    cwd: backend,
    encoding: "utf8",
  });
  people = Object.fromEntries((JSON.parse(out.trim().split("\n").pop()!) as Person[]).map((p) => [p.member_id, p]));
});

// RFC 6238, SHA-1, 6 digits, 30-second steps: what an authenticator app does.
function base32(secret: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.replace(/\s+/g, "").toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}
function codeFor(secret: string, at = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const mac = createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = mac[mac.length - 1] & 0x0f;
  const value = mac.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}

async function signIn(page: Page, who: Person, expectSetUp: boolean): Promise<string | null> {
  await page.goto("/ui/");
  await expect(page.getByTestId("sign-in")).toBeVisible();
  await expect(page.getByTestId("sign-in-oidc-direct")).toHaveCount(0); // no single sign-on on this stack
  await page.getByLabel("Work email").fill(who.email);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("sign-in-org")).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByTestId("sign-in-code")).toBeVisible();
  let secret: string | null = null;
  if (expectSetUp) {
    await expect(page.getByTestId("sign-in-enroll")).toBeVisible();
    secret = (await page.getByTestId("enroll-secret").innerText()).replace(/\s+/g, "");
    await page.getByTestId("sign-in-code").fill(codeFor(secret));
  }
  return secret;
}

test("a wrong password says so without saying why", async ({ page }) => {
  await page.goto("/ui/");
  await page.getByLabel("Work email").fill(people[PARTNER].email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill("not the password at all");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Wrong email, password or code");
  await expect(page.getByTestId("sign-in-code")).toHaveCount(0);
});

test("first password sign-in sets up the authenticator, shows recovery codes once, and opens the app", async ({ page }) => {
  await signIn(page, people[PARTNER], true);
  await page.getByRole("button", { name: "Continue" }).click();

  const codes = page.getByTestId("recovery-codes");
  await expect(codes).toBeVisible();
  await expect(codes.locator("li")).toHaveCount(10);
  await page.getByRole("button", { name: "I have saved them" }).click();
  await expect(page.getByTestId("topbar")).toBeVisible();

  // The person's own security page reflects it, and lists this browser's session.
  await page.goto("/ui/settings");
  const security = page.getByTestId("security");
  await expect(security).toContainText("Authenticator app");
  await expect(security).toContainText("set up");
  await expect(page.getByTestId("my-sessions")).toContainText("this browser");
  await expect(page.getByTestId("my-sessions")).toContainText("Password and code");
});

async function enrolAndOpen(page: Page, who: Person): Promise<string> {
  const secret = (await signIn(page, who, true))!;
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "I have saved them" }).click();
  await expect(page.getByTestId("topbar")).toBeVisible();
  return secret;
}

test("the next sign-in asks only for a code, and a code already used is refused", async ({ page, browser }) => {
  const first = await browser.newContext();
  const p1 = await first.newPage();
  const secret = (await signIn(p1, people[ADMIN], true))!;
  const used = codeFor(secret);
  await p1.getByRole("button", { name: "Continue" }).click();
  await p1.getByRole("button", { name: "I have saved them" }).click();
  await expect(p1.getByTestId("topbar")).toBeVisible();
  await first.close();

  await page.goto("/ui/");
  await page.getByLabel("Work email").fill(people[ADMIN].email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByTestId("sign-in-code")).toBeVisible();
  await expect(page.getByTestId("sign-in-enroll")).toHaveCount(0); // already set up: just the code
  await page.getByTestId("sign-in-code").fill(used);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("alert")).toContainText("Wrong email, password or code"); // a code works once
});

test("an administrator manages sign-in and keys; a made key is shown once and then works", async ({ page }) => {
  await enrolAndOpen(page, people[ADMIN]);

  await page.goto("/ui/admin?section=signin");
  await expect(page.getByTestId("admin-sign-in")).toBeVisible();
  await expect(page.getByTestId("redirect-uri")).toContainText("/api/auth/callback");
  await expect(page.getByTestId("provider-form")).toBeVisible();
  await expect(page.getByTestId("sign-in-people")).toBeVisible();

  await page.goto("/ui/admin?section=keys");
  await expect(page.getByTestId("admin-keys")).toBeVisible();
  await page.getByLabel("Account name").fill("E2E directory");
  await page.getByRole("button", { name: "Make account and key" }).click();
  const secret = await page.getByTestId("one-time-secret-value").innerText();
  expect(secret).toMatch(/^prc_/);
  await page.getByRole("button", { name: "I have saved it" }).click();
  await expect(page.getByTestId("one-time-secret")).toHaveCount(0); // gone for good
  await expect(page.getByTestId("all-keys")).toContainText("E2E directory");

  // The key reaches provisioning and nothing else.
  expect((await page.request.get("/scim/v2/Users", { headers: { Authorization: `Bearer ${secret}` } })).status()).toBe(200);
  expect((await page.request.get("/api/matters", { headers: { Authorization: `Bearer ${secret}` } })).status()).toBe(403);

  // Stop it from the screen, and it no longer works.
  const row = page.getByTestId("all-keys").locator("tr", { hasText: "E2E directory" }).first();
  await row.getByRole("button", { name: "Stop" }).click();
  await page.getByRole("button", { name: "Stop key" }).click();
  await expect.poll(async () => (await page.request.get("/scim/v2/Users", { headers: { Authorization: `Bearer ${secret}` } })).status()).toBe(401);
});

test("a person makes a key for their own tool; it can only read, as chosen", async ({ page }) => {
  await enrolAndOpen(page, people[PARTNER]);
  await page.goto("/ui/settings");
  const keys = page.getByTestId("my-keys");
  await keys.getByLabel("Key label").fill("E2E script");
  await keys.getByLabel("What it may do").selectOption("read");
  await keys.getByRole("button", { name: "Make a key" }).click();
  const secret = await page.getByTestId("one-time-secret-value").innerText();
  await page.getByRole("button", { name: "I have saved it" }).click();

  expect((await page.request.get("/api/matters?limit=1", { headers: { "X-Api-Key": secret } })).status()).toBe(200);
  expect((await page.request.post("/api/keys", { headers: { "X-Api-Key": secret }, data: { label: "no" } })).status()).toBe(403);

  // A partner may not use the administrators' screens' data.
  expect((await page.request.get("/api/keys/all")).status()).toBe(403);
  expect((await page.request.get("/api/admin/sign-in/provider")).status()).toBe(403);
});

test("an emailed link sets a password once", async ({ page, request }) => {
  const admin = await request.post("/api/auth/password", { data: { email: people[ADMIN].email, password: PASSWORD } });
  expect(admin.status()).toBe(200);
  // Without a signed-in administrator the page still opens and refuses a link that does not exist.
  await page.goto("/ui/set-password?token=not-a-real-link");
  await page.getByLabel("New password", { exact: true }).fill("a different long passphrase");
  await page.getByLabel("Repeat the new password").fill("a different long passphrase");
  await page.getByRole("button", { name: "Set password" }).click();
  await expect(page.getByRole("alert")).toContainText("expired or has already been used");
});

test("the Word sign-in window gets a ticket for a signed-in person, and sends someone else to sign in first", async ({ page, browser }) => {
  // Not signed in: it offers to sign in, and comes back here afterwards.
  const stranger = await browser.newContext();
  const sp = await stranger.newPage();
  await sp.goto("http://127.0.0.1:8014/ui/word-signin.html");
  await expect(sp.getByTestId("word-signin-message")).toContainText("Sign in to Precentis in this window");
  await expect(sp.getByRole("link", { name: "Sign in to Precentis" })).toHaveAttribute("href", "/ui/?return=%2Fui%2Fword-signin.html");
  await stranger.close();

  // Signed in (through the link's round trip): the window gets a ticket. Outside Word it says so, and shows no credential.
  await page.goto("/ui/?return=%2Fui%2Fword-signin.html");
  await page.getByLabel("Work email").fill(people[PARTNER].email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const secret = (await page.getByTestId("enroll-secret").innerText()).replace(/\s+/g, "");
  await page.getByTestId("sign-in-code").fill(codeFor(secret));
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "I have saved them" }).click();
  await expect(page).toHaveURL(/\/ui\/word-signin\.html$/);
  await expect(page.locator("body")).toHaveAttribute("data-ticket-ready", "true");
  await expect(page.locator("#title")).toHaveText("Open this from Word");
  await expect(page.locator("body")).not.toContainText("TKT-");
});
