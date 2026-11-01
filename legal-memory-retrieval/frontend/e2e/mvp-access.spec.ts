import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 21 S11b: a matter made view-only takes Download away from people who can only read it; and Risk can
 * see what handing one person's matters to another would change. Records are named E2E-TMP / e2e-.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

async function people(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  return {
    admin: users.find((u) => u.roles.includes("firm_admin") && u.roles.includes("risk_compliance")) ?? users.find((u) => u.roles.includes("risk_compliance"))!,
    partner: users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!,
    colleague: users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner")!,
  };
}

test("a view-only matter takes Download away from people who can only read it", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const { admin, partner, colleague } = await people(request);
  const asAdmin = { "X-Member-Id": admin.member_id };
  const headers = { "X-Member-Id": partner.member_id };
  const key = "matters.require_conflict_check";
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: false } });
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const stamp = Date.now();
    const made = await request.post("/api/matters", {
      headers, data: { title: `E2E-TMP view only ${stamp}`, client_id: client.client_id, practice_area: "Corporate", access_mode: "open", lead_member_id: partner.member_id },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string };
    const batch = await request.post("/api/uploads/batches", {
      headers, multipart: { matter_id: matter.matter_id, files: { name: `e2e-viewonly-${stamp}.txt`, mimeType: "text/plain", buffer: Buffer.from(`E2E view only ${stamp}`) } },
    });
    expect(batch.status(), await batch.text()).toBe(200);
    const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
    expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers })).status());
    let documentId: string | null = null;
    await expect.poll(async () => {
      const b = (await (await request.get(`/api/uploads/batches/${batchId}`, { headers })).json()) as { batch: { files: { document_id: string | null; status: string }[] } };
      documentId = b.batch.files[0]?.status === "indexed" ? b.batch.files[0].document_id : null;
      return documentId;
    }, { timeout: 60_000 }).not.toBeNull();

    const reader = await as(browser, colleague.member_id);
    await reader.page.goto(`/ui/documents/${documentId}`);
    await expect(reader.page.getByTestId("document-download")).toBeVisible();

    const lead = await as(browser, partner.member_id);
    await lead.page.goto(`/ui/matters/${matter.matter_id}?tab=access`);
    await lead.page.getByTestId("access-change").click();
    await lead.page.getByTestId("step-next").click();
    await lead.page.getByTestId("access-view-only").click();
    await lead.page.getByTestId("step-next").click();
    await lead.page.getByTestId("step-confirm").click();
    await expect.poll(async () =>
      ((await (await request.get(`/api/access/matters/${matter.matter_id}`, { headers })).json()) as { readers_view_only: boolean }).readers_view_only).toBe(true);
    await lead.ctx.close();

    await reader.page.reload();
    await expect(reader.page.getByTestId("document-info").or(reader.page.getByText("Info", { exact: true })).first()).toBeVisible();
    await expect(reader.page.getByTestId("document-download")).toHaveCount(0);
    await reader.ctx.close();
    expect((await request.get(`/api/documents/${documentId}/download`, { headers: { "X-Member-Id": colleague.member_id } })).status()).toBe(403);
    expect((await request.get(`/api/documents/${documentId}/download`, { headers })).status()).toBe(200);
  } finally {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
  }
});

test("Risk sees what handing one person's matters to another would change", async ({ browser, request }) => {
  const { admin, partner, colleague } = await people(request);
  const { ctx, page } = await as(browser, admin.member_id);
  await page.goto("/ui/admin");
  await page.getByTestId("admin-tab-walls").click();
  const box = page.getByTestId("handover");
  await box.getByTestId("handover-from").selectOption(partner.member_id);
  await box.getByTestId("handover-to").selectOption(colleague.member_id);
  await box.getByTestId("handover-preview").click();
  // A seeded partner leads matters, so there is something to hand over; nothing is changed by looking.
  await expect(box.getByTestId("handover-plan")).toBeVisible();
  await expect(box.getByTestId("handover-confirm")).toBeDisabled();
  await ctx.close();
});
