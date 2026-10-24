import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 21 S9: check a document out, see that a colleague can only read it meanwhile, check it in as the
 * next version (a note is required), and mark that version official. Records are named E2E-TMP.
 */

type User = { member_id: string; name?: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function setup(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const colleague = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const asPartner = { "X-Member-Id": partner.member_id };
  // Put the settings this test depends on where its steps need them (no conflict check; a note with every version),
  // and back afterwards, whatever the database held before.
  const wanted: Record<string, boolean> = { "matters.require_conflict_check": false, "documents.require_version_comment": true };
  const all = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items;
  const before = Object.keys(wanted).map((key) => all.find((s) => s.key === key)!);
  for (const [key, value] of Object.entries(wanted)) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value } });
  const restore = async () => {
    for (const b of before) {
      if (b.changed) await request.put(`/api/settings/${b.key}`, { headers: asAdmin, data: { value: b.value } });
      else await request.delete(`/api/settings/${b.key}`, { headers: asAdmin });
    }
  };
  const client = ((await (await request.get("/api/clients?limit=50", { headers: asPartner })).json()) as {
    items: { client_id: string; status?: string }[];
  }).items.find((c) => !c.status || c.status === "active")!;
  const stamp = Date.now();
  const made = await request.post("/api/matters", {
    headers: asPartner,
    data: {
      title: `E2E-TMP checkout matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", access_mode: "team",
      lead_member_id: partner.member_id, team: [{ member_id: colleague.member_id, role: "Associate" }],
    },
  });
  expect(made.status(), await made.text()).toBe(201);
  const matter = (await made.json()) as { matter_id: string };

  const name = `e2e-checkout-${stamp}.txt`;
  const batch = await request.post("/api/uploads/batches", {
    headers: asPartner,
    multipart: { matter_id: matter.matter_id, files: { name, mimeType: "text/plain", buffer: Buffer.from(`E2E first draft ${stamp}`) } },
  });
  expect(batch.status(), await batch.text()).toBe(200);
  const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
  expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers: asPartner })).status());
  let documentId: string | null = null;
  await expect.poll(async () => {
    const b = (await (await request.get(`/api/uploads/batches/${batchId}`, { headers: asPartner })).json()) as { batch: { files: { document_id: string | null; status: string }[] } };
    documentId = b.batch.files[0]?.status === "indexed" ? b.batch.files[0].document_id : null;
    return documentId;
  }, { timeout: 60_000 }).not.toBeNull();
  return { partner, colleague, asPartner, documentId: documentId!, stamp, restore };
}

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

test("check a document out, check it in as the next version, and mark it official", async ({ browser, request }) => {
  test.setTimeout(120_000);
  const s = await setup(request);
  try {
    const mine = await as(browser, s.partner.member_id);
    await mine.page.goto(`/ui/documents/${s.documentId}`);
    await mine.page.getByTestId("document-check-out").click();
    await expect(mine.page.getByTestId("checkout-badge")).toContainText("Checked out to you");
    await expect(mine.page.getByTestId("document-check-in")).toBeVisible();

    // A colleague on the same matter sees who has it and cannot save over it.
    const other = await as(browser, s.colleague.member_id);
    await other.page.goto(`/ui/documents/${s.documentId}`);
    await expect(other.page.getByTestId("checkout-badge")).toContainText("has it checked out");
    await expect(other.page.getByTestId("document-check-in")).toHaveCount(0);
    await expect(other.page.getByTestId("document-new-version")).toHaveCount(0);
    await expect(other.page.getByTestId("document-check-out")).toHaveCount(0);
    await other.ctx.close();
    const refused = await request.post(`/api/editor/documents/${s.documentId}/versions`, {
      headers: { "X-Member-Id": s.colleague.member_id },
      multipart: { note: "mine instead", file: { name: "other.txt", mimeType: "text/plain", buffer: Buffer.from("someone else's edit") } },
    });
    expect(refused.status()).toBe(409);

    // It shows in "Checked out to me" on the documents list.
    await mine.page.goto("/ui/documents?checked_out=mine");
    await expect(mine.page.getByTestId("doc-checked-out").first()).toBeVisible();

    // Check in: the firm requires a note, so the button waits for one.
    await mine.page.goto(`/ui/documents/${s.documentId}`);
    await mine.page.getByTestId("document-check-in").click();
    await mine.page.getByTestId("send-version-file").setInputFiles({ name: "edited.txt", mimeType: "text/plain", buffer: Buffer.from(`E2E second draft ${s.stamp}`) });
    await expect(mine.page.getByTestId("send-version-submit")).toBeDisabled();
    await mine.page.getByTestId("send-version-note").fill("Indemnity capped at fees");
    await mine.page.getByTestId("send-version-submit").click();
    await expect(mine.page.getByTestId("send-version-dialog")).toHaveCount(0);
    await expect(mine.page.getByTestId("checkout-badge")).toHaveCount(0);
    await expect(mine.page.getByTestId("document-check-out")).toBeVisible();

    await mine.page.getByRole("tab", { name: "History", exact: true }).click();
    const newest = mine.page.getByTestId("commit").first();
    await expect(newest).toHaveAttribute("data-version", "2");
    await expect(newest.getByTestId("commit-message")).toHaveText("Indemnity capped at fees");
    await newest.getByTestId("commit-more").click();
    await mine.page.getByTestId("commit-official-toggle").click();
    await expect(newest.getByTestId("commit-official")).toBeVisible();
    // The first menu closes as it is used; open the next one only once it is gone, or the second click closes it again.
    await expect(mine.page.getByRole("menu")).toHaveCount(0);
    await newest.getByTestId("commit-more").click();
    await expect(mine.page.getByTestId("commit-lock-toggle")).toBeVisible();
    await mine.page.getByTestId("commit-lock-toggle").click();
    await expect(newest.getByTestId("commit-locked")).toBeVisible();
    await mine.ctx.close();
  } finally {
    await s.restore();
  }
});
