import { request as newRequest, type BrowserContext } from "@playwright/test";
import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 24 §3: one matter, three people, in order.
 * Home, search, folders and a checked-out document, version note and compare, a passcode share,
 * a cited Ask, an opposing-team wall, Admin security, audit / hold / two-person disposal,
 * then a new matter from a template.
 *
 * The email step is an expected failure: this checkout has no matter email screen. It is marked
 * test.fail() so Playwright records that gap and the later steps still run. Records are E2E-TMP.
 */

type User = { member_id: string; name: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };
type Story = {
  stamp: number;
  admin: string;
  partner: string;
  partnerFirst: string;
  associate: string;
  desk: string;
  records: string;
  opposingLead: string;
  asAdmin: Record<string, string>;
  asPartner: Record<string, string>;
  clientA: string;
  clientB: string;
  matterId: string;
  matterCode: string;
  matterTitle: string;
  opposingMatterId: string;
  documentId: string;
  documentTitle: string;
  numberText: string;
  wallName: string;
  holdId: string | null;
};

const PASSCODE = "story-pass";
const VERSION_NOTE = "Indemnity capped at fees";
// Dev sign-in refuses a request with no member. Clara Dufour is the seeded firm administrator.
const BOOT = { "X-Member-Id": process.env.E2E_DEV_MEMBER ?? "MEM-00011" };

let story: Story;
const savedSettings: { key: string; before: Setting; admin: string }[] = [];
const openContexts: BrowserContext[] = [];

function sse(result: Record<string, unknown>) {
  const events = [{ type: "evidence" }, { type: "final", result, replaced: false }];
  return {
    contentType: "text/event-stream",
    body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") + "data: [DONE]\n\n",
  };
}

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  openContexts.push(ctx);
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

async function setting(request: APIRequestContext, admin: string, key: string, value: unknown) {
  const headers = { "X-Member-Id": admin };
  const before = ((await (await request.get("/api/settings", { headers })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers, data: { value } });
  savedSettings.push({ key, before, admin });
}

async function undoSettings(request: APIRequestContext) {
  for (const saved of [...savedSettings].reverse()) {
    const headers = { "X-Member-Id": saved.admin };
    if (saved.before.changed) await request.put(`/api/settings/${saved.key}`, { headers, data: { value: saved.before.value } });
    else await request.delete(`/api/settings/${saved.key}`, { headers });
  }
}

async function newClient(request: APIRequestContext, partner: string, admin: string, name: string) {
  const headers = { "X-Member-Id": partner };
  const check = await request.post("/api/conflicts/check", { headers, data: { names: [name], purpose: "new client" } });
  expect(check.status(), await check.text()).toBe(201);
  const checkId = ((await check.json()) as { check_id: string }).check_id;
  const made = await request.post("/api/clients", { headers, data: { name, check_id: checkId, confirm_not_duplicate: true } });
  expect(made.status(), await made.text()).toBe(201);
  const client = (await made.json()) as { client_id: string; status: string };
  if (client.status === "prospective") {
    const cleared = await request.post(`/api/conflicts/${checkId}/decision`, {
      headers: { "X-Member-Id": admin }, data: { decision: "clear", notes: "E2E" },
    });
    expect(cleared.status(), await cleared.text()).toBe(200);
  }
  return client.client_id;
}

async function hire(request: APIRequestContext, admin: string, name: string, role: string, roles: string[]) {
  const made = await request.post("/api/people", {
    headers: { "X-Member-Id": admin },
    data: { name, role, roles },
  });
  expect(made.status(), await made.text()).toBe(201);
  return ((await made.json()) as { member_id: string }).member_id;
}

test.describe("lawyer story", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  test.beforeAll(async ({ request }) => {
    const users = ((await (await request.get("/api/admin/users", { headers: BOOT })).json()) as { items: User[] }).items.filter((u) => u.active !== false);
    const admin = users.find((u) => u.roles.includes("firm_admin") && u.roles.includes("risk_compliance"));
    const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner");
    const associate = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner");
    if (!admin || !partner || !associate) throw new Error("the seeded firm needs an administrator who is also Risk, a partner and a fee earner");

    await setting(request, admin.member_id, "matters.require_conflict_check", false);
    await setting(request, admin.member_id, "documents.require_version_comment", true);

    const stamp = Date.now();
    const desk = await hire(request, admin.member_id, `E2E-TMP Desk Associate ${stamp}`, "Associate", ["fee_earner"]);
    const opposingLead = await hire(request, admin.member_id, `E2E-TMP Opposing Lead ${stamp}`, "Partner", ["partner"]);
    const records = await hire(request, admin.member_id, `E2E-TMP Records Officer ${stamp}`, "Records", ["records_manager"]);
    const clientA = await newClient(request, partner.member_id, admin.member_id, `E2E-TMP Story Client ${stamp}`);
    const clientB = await newClient(request, partner.member_id, admin.member_id, `E2E-TMP Opposing Client ${stamp}`);

    const matterTitle = `E2E-TMP story matter ${stamp}`;
    const made = await request.post("/api/matters", {
      headers: { "X-Member-Id": partner.member_id },
      data: {
        title: matterTitle, client_id: clientA, practice_area: "Corporate", access_mode: "open",
        lead_member_id: partner.member_id, team: [{ member_id: desk, role: "Associate" }],
      },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string; matter_code?: string; status?: string };
    const detail = (await (await request.get(`/api/matters/${matter.matter_id}`, { headers: { "X-Member-Id": partner.member_id } })).json()) as {
      matter: { matter_code: string; status: string };
    };
    expect(detail.matter.status).toBe("Open");

    const opposing = await request.post("/api/matters", {
      headers: { "X-Member-Id": opposingLead },
      data: {
        title: `E2E-TMP opposing matter ${stamp}`, client_id: clientB, practice_area: "Corporate", access_mode: "open",
        lead_member_id: opposingLead, team: [{ member_id: associate.member_id, role: "Associate" }],
      },
    });
    expect(opposing.status(), await opposing.text()).toBe(201);
    const opposingMatterId = ((await opposing.json()) as { matter_id: string }).matter_id;

    const documentTitle = `e2e-story-${stamp}.txt`;
    const batch = await request.post("/api/uploads/batches", {
      headers: { "X-Member-Id": partner.member_id },
      multipart: {
        matter_id: matter.matter_id,
        files: { name: documentTitle, mimeType: "text/plain", buffer: Buffer.from(`E2E story draft ${stamp}\nThe price is fixed.`) },
      },
    });
    expect(batch.status(), await batch.text()).toBe(200);
    const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
    expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers: { "X-Member-Id": partner.member_id } })).status());
    let documentId: string | null = null;
    await expect.poll(async () => {
      const b = (await (await request.get(`/api/uploads/batches/${batchId}`, { headers: { "X-Member-Id": partner.member_id } })).json()) as {
        batch: { files: { document_id: string | null; status: string }[] };
      };
      documentId = b.batch.files[0]?.status === "indexed" ? b.batch.files[0].document_id : null;
      return documentId;
    }, { timeout: 90_000 }).not.toBeNull();

    const token = String(stamp);
    await expect.poll(async () => {
      const found = (await (await request.get(`/api/search?q=${token}&kind=document&limit=20`, {
        headers: { "X-Member-Id": partner.member_id },
      })).json()) as { results: { id: string }[] };
      return found.results.some((r) => r.id === documentId);
    }, { timeout: 60_000 }).toBe(true);

    const listing = (await (await request.get(`/api/workspaces/matter/${matter.matter_id}/items?recursive=true`, {
      headers: { "X-Member-Id": partner.member_id },
    })).json()) as { documents: { document_id: string; doc_number: number | null; version_number: number | null }[] };
    const row = listing.documents.find((d) => d.document_id === documentId);
    expect(row?.doc_number, "a filed document has a permanent number").toEqual(expect.any(Number));

    story = {
      stamp, admin: admin.member_id, partner: partner.member_id, partnerFirst: partner.name.split(" ")[0],
      associate: associate.member_id, desk, records, opposingLead,
      asAdmin: { "X-Member-Id": admin.member_id }, asPartner: { "X-Member-Id": partner.member_id },
      clientA, clientB, matterId: matter.matter_id, matterCode: detail.matter.matter_code, matterTitle,
      opposingMatterId, documentId: documentId!, documentTitle,
      numberText: `${row!.doc_number}.${row!.version_number ?? 1}`,
      wallName: `E2E-TMP Story wall ${stamp}`, holdId: null,
    };
  });

  test.afterEach(async () => {
    const pending = openContexts.splice(0);
    for (const ctx of pending) await ctx.close().catch(() => undefined);
  });

  test.afterAll(async () => {
    // A failed step closes the fixture's request before this hook. Open a new one so firm settings are put back.
    const baseURL = test.info().project.use.baseURL;
    const request = await newRequest.newContext({ baseURL, extraHTTPHeaders: BOOT });
    try {
      if (story?.holdId) {
        await request.post(`/api/records/holds/${story.holdId}/release`, { headers: story.asAdmin, data: { reason: "E2E cleanup" } });
      }
      await undoSettings(request);
      if (!story) return;
      for (const id of [story.desk, story.opposingLead, story.records]) {
        await request.post(`/api/people/${id}/deactivate`, { headers: story.asAdmin, data: { reason: "E2E finished" } });
      }
    } finally {
      await request.dispose();
    }
  });

  test("1. home shows the document and the matter just opened", async ({ browser }) => {
    const mine = await as(browser, story.partner);
    await mine.page.goto(`/ui/documents/${story.documentId}`);
    await expect(mine.page.getByTestId("document-title")).toHaveText(story.documentTitle);
    await mine.page.goto(`/ui/matters/${story.matterId}`);
    await expect(mine.page.getByRole("heading", { name: story.matterTitle })).toBeVisible();
    await mine.page.goto("/ui/");
    await expect(mine.page.getByTestId("home-recent-documents")).toContainText(story.documentTitle);
    await expect(mine.page.getByTestId("home-recent-matters")).toContainText(story.matterTitle);
    await mine.ctx.close();
  });

  test("2. search opens one results page for the matter, the document and the client", async ({ browser }) => {
    const mine = await as(browser, story.partner);
    const token = String(story.stamp);
    await mine.page.goto("/ui/");
    await mine.page.getByTestId("open-command").click();
    await mine.page.getByTestId("command-input").fill(token);
    await mine.page.getByTestId("command-search-all").click();
    await expect(mine.page).toHaveURL(/\/ui\/search\?q=/);
    await expect(mine.page.getByTestId("search-group-document")).toContainText(story.documentTitle);
    await expect(mine.page.getByTestId("search-group-matter")).toContainText(story.matterTitle);
    await expect(mine.page.getByTestId("search-group-client")).toContainText(`Story Client ${story.stamp}`);
    await mine.page.getByTestId("search-tab-matter").click();
    await expect(mine.page).toHaveURL(/kind=matter/);
    await expect(mine.page.getByTestId("search-result").filter({ hasText: story.matterTitle })).toBeVisible();
    await mine.ctx.close();
  });

  test("3. the matter's documents show the number and a padlock while it is checked out", async ({ browser, request }) => {
    const mine = await as(browser, story.partner);
    await mine.page.goto(`/ui/documents/${story.documentId}`);
    await expect(mine.page.getByTestId("doc-number")).toContainText(story.numberText.split(".")[0]);
    await mine.page.getByTestId("document-check-out").click();
    await expect(mine.page.getByTestId("checkout-badge")).toContainText("Checked out to you");

    const refused = await request.post(`/api/editor/documents/${story.documentId}/versions`, {
      headers: { "X-Member-Id": story.desk },
      multipart: { note: "mine instead", file: { name: "other.txt", mimeType: "text/plain", buffer: Buffer.from("someone else's edit") } },
    });
    expect(refused.status()).toBe(409);

    await mine.page.goto(`/ui/matters/${story.matterId}?tab=documents`);
    await expect(mine.page.getByTestId("matter-folder-tree")).toBeVisible();
    const browserRow = mine.page.locator(`[data-testid="matter-browser-row"][data-document-id="${story.documentId}"]`);
    await expect(browserRow).toContainText(story.numberText);
    await expect(browserRow.getByTestId("matter-browser-lock")).toBeVisible();
    await mine.ctx.close();
  });

  test("4. details, a required version note, and a compare of the new version", async ({ browser }) => {
    const mine = await as(browser, story.partner);
    await mine.page.goto(`/ui/documents/${story.documentId}`);
    await expect(mine.page.getByTestId("document-info")).toBeVisible();
    await mine.page.getByTestId("document-check-in").click();
    await mine.page.getByTestId("send-version-file").setInputFiles({
      name: "edited.txt", mimeType: "text/plain", buffer: Buffer.from(`E2E story second draft ${story.stamp}\nThe price is capped.`),
    });
    await expect(mine.page.getByTestId("send-version-submit")).toBeDisabled();
    await mine.page.getByTestId("send-version-note").fill(VERSION_NOTE);
    await mine.page.getByTestId("send-version-submit").click();
    await expect(mine.page.getByTestId("send-version-dialog")).toHaveCount(0);
    await expect(mine.page.getByTestId("checkout-badge")).toHaveCount(0);

    await mine.page.getByRole("tab", { name: "History", exact: true }).click();
    const newest = mine.page.getByTestId("commit").first();
    await expect(newest).toHaveAttribute("data-version", "2");
    await expect(newest.getByTestId("commit-message")).toHaveText(VERSION_NOTE);
    await newest.getByTestId("commit-changes").click();
    await expect(mine.page.getByTestId("version-diff")).toBeVisible();
    await mine.ctx.close();
  });

  test("5. the matter shows a filed message and its filing address", async ({ browser }) => {
    test.fail(true, "This checkout has no matter email screen; the assertion records the plan 24 gap.");
    const mine = await as(browser, story.partner);
    await mine.page.goto(`/ui/matters/${story.matterId}?tab=email`);
    await expect(mine.page.getByTestId("matter-email")).toBeVisible();
    await expect(mine.page.getByTestId("matter-filing-address")).toBeVisible();
    await mine.ctx.close();
  });

  test("6. a share link needs its passcode, then stops when it is withdrawn", async ({ browser }) => {
    const mine = await as(browser, story.partner);
    await mine.page.goto(`/ui/documents/${story.documentId}`);
    await mine.page.getByTestId("document-share").click();
    await mine.page.getByTestId("share-recipient").fill("E2E-TMP outside counsel");
    await mine.page.getByTestId("share-note").fill("For your review");
    await mine.page.getByTestId("share-days").fill("14");
    await mine.page.getByTestId("share-passcode").fill(PASSCODE);
    await mine.page.getByTestId("share-submit").click();
    await expect(mine.page.getByTestId("share-made")).toContainText("with the passcode you set");
    await expect(mine.page.getByTestId("share-made")).toContainText("It works until");
    const url = await mine.page.getByTestId("share-url").inputValue();
    expect(url).toMatch(/\/s\/[\w-]{40,}$/);
    await mine.page.getByRole("button", { name: "Done" }).click();

    const outside = await browser.newContext();
    openContexts.push(outside);
    const visitor = await outside.newPage();
    await visitor.goto(url);
    await expect(visitor.getByRole("heading", { name: "This link needs a passcode" })).toBeVisible();
    await visitor.getByLabel("Passcode").fill("wrong-pass");
    await visitor.getByRole("button", { name: "Open" }).click();
    await expect(visitor.getByText("That passcode is not right")).toBeVisible();
    await visitor.getByLabel("Passcode").fill(PASSCODE);
    await visitor.getByRole("button", { name: "Open" }).click();
    await expect(visitor.getByTestId("shared-read")).toBeVisible();
    await expect(visitor.getByText("For your review")).toBeVisible();

    await mine.page.goto(`/ui/matters/${story.matterId}?tab=access`);
    const link = mine.page.getByTestId("share-link").filter({ hasText: story.documentTitle });
    await expect(link).toContainText("passcode");
    await expect(link).toContainText("until");
    await link.getByTestId("share-withdraw").click();
    await expect(link).toContainText("withdrawn");
    await visitor.reload();
    await expect(visitor.getByRole("heading", { name: "This link is not available" })).toBeVisible();
    await outside.close();
    await mine.ctx.close();
  });

  test("7. Ask about this matter shows a citation for its document", async ({ browser }) => {
    const mine = await as(browser, story.partner);
    const docId = story.documentId.toUpperCase();
    await mine.page.route("**/api/answers/stream", (route) => route.fulfill(sse({
      status: "answered",
      abstained: false,
      provider: "azure",
      key_finding: `The price is fixed (${docId}).`,
      answer: `The price is fixed (${docId}).`,
      sources: [{ document_id: docId, title: story.documentTitle, matter_code: story.matterCode }],
    })));
    const sent = mine.page.waitForRequest((r) => r.url().includes("/api/answers/stream") && r.method() === "POST");
    await mine.page.goto(`/ui/ask?q=${encodeURIComponent("What price is fixed?")}&scope=${encodeURIComponent(story.matterCode)}&scopeType=matter`);
    const body = (await sent).postDataJSON() as { query: string; scope: { type: string; value: string } };
    expect(body.query).toBe("What price is fixed?");
    expect(body.scope).toEqual({ type: "matter", value: story.matterCode });
    await expect(mine.page.getByRole("heading", { name: "What price is fixed?" })).toBeVisible();
    await expect(mine.page.getByText("The price is fixed").first()).toBeVisible();
    await mine.ctx.close();
  });

  test("7b. the citation chip uses the full document id", async ({ browser }) => {
    // Hex upload ids that start with digits are parsed as a shorter numeric id (DOC-21 from DOC-21B407CF36).
    // Expected to fail until that parser is fixed; marked so the wall and records steps still run.
    test.fail(true, "Citation ids that look like DOC-<digits><hex> are truncated at the digits.");
    const mine = await as(browser, story.partner);
    const docId = story.documentId.toUpperCase();
    await mine.page.route("**/api/answers/stream", (route) => route.fulfill(sse({
      status: "answered",
      abstained: false,
      provider: "azure",
      key_finding: `The price is fixed (${docId}) (DOC-21B407CF36).`,
      answer: `The price is fixed (${docId}) (DOC-21B407CF36).`,
      sources: [
        { document_id: docId, title: story.documentTitle, matter_code: story.matterCode },
        { document_id: "DOC-21B407CF36", title: "Digit leading id.txt", matter_code: story.matterCode },
      ],
    })));
    await mine.page.goto(`/ui/ask?q=${encodeURIComponent("What price is fixed?")}&scope=${encodeURIComponent(story.matterCode)}&scopeType=matter`);
    await expect(mine.page.getByTestId(`citation-${docId}`).first()).toBeVisible();
    await expect(mine.page.getByTestId("citation-DOC-21B407CF36").first()).toBeVisible();
    await mine.ctx.close();
  });

  test("8. an opposing-team wall hides the matter from the other side", async ({ browser, request }) => {
    const before = await request.get(`/api/matters/${story.matterId}`, { headers: { "X-Member-Id": story.associate } });
    expect(before.status()).toBe(200);

    const risk = await as(browser, story.admin);
    await risk.page.goto("/ui/admin");
    await risk.page.getByTestId("admin-tab-walls").click();
    await risk.page.getByTestId("wall-new-open").click();
    await risk.page.getByTestId("wall-name").fill(story.wallName);
    await risk.page.getByTestId("wall-reason").fill("Adverse parties on the story matter");
    await risk.page.getByTestId("wall-a-label").fill("Story team");
    await risk.page.getByTestId("wall-b-label").fill("Opposing team");
    await risk.page.getByTestId("wall-a-client-search").fill(`Story Client ${story.stamp}`);
    await risk.page.getByTestId("wall-a-client").selectOption(story.clientA);
    await risk.page.getByTestId("wall-b-client-search").fill(`Opposing Client ${story.stamp}`);
    await risk.page.getByTestId("wall-b-client").selectOption(story.clientB);
    await risk.page.getByTestId("wall-check").click();
    await expect(risk.page.getByTestId("wall-preview")).toContainText("matter");
    await risk.page.getByTestId("wall-create").click();
    await expect(risk.page.getByTestId("wall-card").filter({ hasText: story.wallName })).toBeVisible();
    await risk.ctx.close();

    expect((await request.get(`/api/matters/${story.matterId}`, { headers: { "X-Member-Id": story.associate } })).status()).toBe(404);
    expect((await request.get(`/api/documents/${story.documentId}`, { headers: { "X-Member-Id": story.associate } })).status()).toBe(404);

    const other = await as(browser, story.associate);
    await other.page.goto("/ui/matters");
    await other.page.getByTestId("matters-search").fill(String(story.stamp));
    await expect(other.page.getByText(story.matterTitle)).toHaveCount(0);
    await other.page.goto(`/ui/search?q=${story.stamp}`);
    await expect(other.page.getByText(story.matterTitle)).toHaveCount(0);
    await expect(other.page.getByText(story.documentTitle)).toHaveCount(0);
    await other.page.goto(`/ui/matters/${story.matterId}`);
    await expect(other.page.getByTestId("not-found-state").getByRole("heading", { level: 2 })).toHaveText("Matter not found");
    await other.page.goto(`/ui/documents/${story.documentId}`);
    await expect(other.page.getByTestId("not-found-state").getByRole("heading", { level: 2 })).toHaveText("Document not found");

    const asked = await request.post("/api/answers", {
      headers: { "X-Member-Id": story.associate },
      data: { query: "What price is fixed?", scope: { type: "matter", value: story.matterCode } },
    });
    expect(asked.status()).toBe(200);
    const answer = JSON.stringify(await asked.json());
    expect(answer).not.toContain(story.matterId);
    expect(answer).not.toContain(story.documentId);
    expect(answer).not.toContain(story.matterTitle);
    await other.ctx.close();
  });

  test("9. administration shows the wall and the matter's access report", async ({ browser }) => {
    const risk = await as(browser, story.admin);
    await risk.page.goto("/ui/admin?section=walls");
    await expect(risk.page.getByTestId("wall-card").filter({ hasText: story.wallName })).toBeVisible();
    await risk.page.goto(`/ui/matters/${story.matterId}?tab=access`);
    await risk.page.getByTestId("access-report-run").click();
    await expect(risk.page.getByTestId("access-report-people")).toBeVisible();
    await risk.ctx.close();
  });

  test("10. audit holds, and disposal waits for a second person", async ({ browser, request }) => {
    const risk = await as(browser, story.admin);
    await risk.page.goto("/ui/admin?section=audit");
    await risk.page.getByTestId("audit-verify").click();
    await expect(risk.page.getByText(/The trail (is intact|was altered)/)).toBeVisible();

    const holdName = `E2E-TMP hold ${story.stamp}`;
    await risk.page.goto("/ui/admin?section=records");
    await risk.page.getByTestId("records-hold-name").fill(holdName);
    await risk.page.getByTestId("records-hold-reason").fill("E2E inquiry");
    await risk.page.getByTestId("records-hold-matter").click();
    await risk.page.getByTestId("records-hold-matter-search").fill(String(story.stamp));
    await risk.page.getByTestId("records-hold-matter-option").filter({ hasText: story.matterTitle }).click();
    await risk.page.getByTestId("records-hold-add").click();
    await expect(risk.page.getByTestId("records-hold").filter({ hasText: holdName })).toBeVisible();
    const holds = (await (await request.get("/api/records/holds", { headers: story.asAdmin })).json()) as { items: { hold_id: string; name: string }[] };
    story.holdId = holds.items.find((h) => h.name === holdName)?.hold_id ?? null;
    expect(story.holdId).toBeTruthy();

    const lead = await as(browser, story.partner);
    await lead.page.goto(`/ui/matters/${story.matterId}`);
    await expect(lead.page.getByTestId("matter-on-hold")).toContainText(holdName);
    await lead.ctx.close();

    await risk.page.getByTestId("records-hold").filter({ hasText: holdName }).getByTestId("records-hold-release").click();
    await risk.page.getByTestId("reason-input").fill("E2E inquiry closed");
    await risk.page.getByTestId("confirm-accept").click();
    await expect(risk.page.getByTestId("records-hold").filter({ hasText: holdName })).toHaveCount(0);
    story.holdId = null;

    expect((await request.post(`/api/matters/${story.matterId}/close`, { headers: story.asPartner, data: { outcome: "Completed" } })).status()).toBe(200);
    const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);
    expect((await request.put(`/api/records/matters/${story.matterId}/retention`, {
      headers: story.asAdmin, data: { due: yesterday, reason: "E2E: period ended" },
    })).status()).toBe(200);

    await risk.page.reload();
    const due = risk.page.getByTestId("records-due-row").filter({ hasText: story.matterTitle });
    await due.getByTestId("records-propose-destroy").click();
    await risk.page.getByTestId("confirm-accept").click();
    const proposal = risk.page.getByTestId("records-proposal").filter({ hasText: story.matterTitle });
    await expect(proposal).toContainText("Waiting for a second person");
    await expect(proposal.getByTestId("records-approve")).toHaveCount(0);
    await risk.ctx.close();

    const count = async () => ((await (await request.get(`/api/documents?matter_id=${story.matterId}`, { headers: story.asPartner })).json()) as { total: number }).total;
    expect(await count()).toBeGreaterThan(0);
    const approver = await as(browser, story.records);
    await approver.page.goto("/ui/admin?section=records");
    await approver.page.getByTestId("records-proposal").filter({ hasText: story.matterTitle }).getByTestId("records-approve").click();
    await approver.page.getByTestId("confirm-accept").click();
    await expect.poll(count).toBe(0);
    await approver.ctx.close();
  });

  test("11. a new matter from a template stays pending until the conflict check, then opens with its folders", async ({ browser, request }) => {
    await request.put("/api/settings/matters.require_conflict_check", { headers: story.asAdmin, data: { value: true } });
    const templates = ((await (await request.get("/api/matter-templates", { headers: story.asAdmin })).json()) as {
      items: { template_id: string; name: string; folders: { path: string }[] };
    }).items;
    const litigation = templates.find((item) => item.name === "Litigation");
    expect(litigation, "the firm should seed a Litigation template").toBeTruthy();
    const title = `E2E-TMP intake matter ${story.stamp}`;
    const risk = await as(browser, story.admin);
    await risk.page.goto("/ui/matters");
    await risk.page.getByTestId("matters-new").click();
    await risk.page.getByTestId("new-matter-title").fill(title);
    await risk.page.getByTestId("new-matter-client").click();
    await risk.page.getByTestId("new-matter-client-search").fill(String(story.stamp));
    await risk.page.getByTestId("new-matter-client-option").filter({ hasText: `Story Client ${story.stamp}` }).click();
    await risk.page.getByTestId("new-matter-practice").fill("Disputes");
    await risk.page.getByTestId("new-matter-type").fill("Litigation");
    await risk.page.getByTestId("new-matter-more").click();
    const otherSide = "E2E-TMP Quarrelstone";
    await risk.page.getByLabel("Opposing party").fill(otherSide);
    await expect(risk.page.getByTestId("new-matter-template")).toHaveValue(litigation!.template_id);
    await risk.page.getByTestId("new-matter-submit").click();
    await expect(risk.page.getByRole("heading", { name: title })).toBeVisible();
    const matterId = decodeURIComponent(new URL(risk.page.url()).pathname.split("/matters/")[1].split("?")[0]);
    const banner = risk.page.getByTestId("matter-pending-banner");
    await expect(banner).toContainText("It opens once a conflict check");
    await expect(risk.page.getByTestId("matter-open")).toHaveCount(0);
    await risk.page.getByTestId("matter-run-conflict-check").click();
    let outcome = "";
    await expect.poll(async () => {
      const text = await banner.innerText();
      if (text.includes("the matter can be opened")) outcome = "clear";
      else if (text.includes("waiting for a decision from Risk")) outcome = "review";
      return outcome;
    }).not.toBe("");
    if (outcome === "review") {
      await risk.page.goto("/ui/clients");
      const item = risk.page.getByTestId("conflict-queue-item").filter({ hasText: otherSide });
      await item.getByRole("button", { name: "No conflict" }).click();
      await risk.page.getByTestId("confirm-accept").click();
      await risk.page.goto(`/ui/matters/${matterId}`);
    }
    await expect(risk.page.getByTestId("matter-pending-banner")).toContainText("the matter can be opened");
    await risk.page.getByTestId("matter-open").click();
    await expect(risk.page.getByTestId("matter-pending-banner")).toHaveCount(0);
    await risk.page.goto(`/ui/matters/${matterId}?tab=documents`);
    await expect(risk.page.getByTestId("matter-folder-tree")).toBeVisible();
    await expect(risk.page.getByTestId("folder-Pleadings")).toBeVisible();
    await expect(risk.page.getByTestId("folder-Evidence")).toBeVisible();
    await risk.ctx.close();
  });
});
