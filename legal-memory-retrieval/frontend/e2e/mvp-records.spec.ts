import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 21 S14: a document declared a record cannot be changed; a matter under a legal hold says so and refuses
 * deletions; a closed matter past its retention date is destroyed only after a second person approves.
 * People and matters are named E2E so the global teardown removes what is left.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  const page = await ctx.newPage();
  return { ctx, page };
}

async function upload(request: APIRequestContext, headers: Record<string, string>, matterId: string, name: string) {
  const batch = await request.post("/api/uploads/batches", {
    headers, multipart: { matter_id: matterId, files: { name, mimeType: "text/plain", buffer: Buffer.from(`E2E ${name} ${Math.random()}`) } },
  });
  expect(batch.status(), await batch.text()).toBe(200);
  const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
  expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers })).status());
  let id: string | null = null;
  await expect.poll(async () => {
    const b = (await (await request.get(`/api/uploads/batches/${batchId}`, { headers })).json()) as { batch: { files: { document_id: string | null; status: string }[] } };
    id = b.batch.files[0]?.status === "indexed" ? b.batch.files[0].document_id : null;
    return id;
  }, { timeout: 60_000 }).not.toBeNull();
  return id!;
}

test("a record is kept as it is, a hold stops deletion, and disposal takes two people", async ({ browser, request }) => {
  test.setTimeout(180_000);
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin") && u.roles.includes("risk_compliance"))!;   // also manages records
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const headers = { "X-Member-Id": partner.member_id };
  const stamp = Date.now();
  const key = "matters.require_conflict_check";
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: false } });
  const hired = await request.post("/api/people", { headers: asAdmin, data: { name: `E2E-TMP Records Officer ${stamp}`, role: "Records", roles: ["records_manager"] } });
  expect(hired.status(), await hired.text()).toBe(201);
  const second = ((await hired.json()) as { member_id: string }).member_id;
  let holdId: string | null = null;
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const made = await request.post("/api/matters", {
      headers, data: { title: `E2E-TMP records matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", access_mode: "open", lead_member_id: partner.member_id },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string };
    const documentId = await upload(request, headers, matter.matter_id, `e2e-record-${stamp}.txt`);

    // Declare the document a record from its page: the badge shows, and there is nothing left to check out.
    const lead = await as(browser, partner.member_id);
    await lead.page.goto(`/ui/documents/${documentId}`);
    await expect(lead.page.getByTestId("document-check-out")).toBeVisible();
    await lead.page.getByTestId("document-more").click();
    await lead.page.getByTestId("document-declare-record").click();
    await lead.page.getByTestId("confirm-accept").click();
    await expect(lead.page.getByTestId("record-badge")).toBeVisible();
    await expect(lead.page.getByTestId("document-check-out")).toHaveCount(0);
    await expect(lead.page.getByTestId("document-new-version")).toHaveCount(0);
    const refused = await request.post(`/api/editor/documents/${documentId}/versions`, {
      headers, multipart: { note: "tidy", file: { name: "x.txt", mimeType: "text/plain", buffer: Buffer.from("changed") } },
    });
    expect(refused.status()).toBe(409);

    // A legal hold: the matter says so, and its documents cannot be archived.
    const hold = await request.post("/api/records/holds", { headers: asAdmin, data: { name: `E2E-TMP hold ${stamp}`, reason: "E2E inquiry", matter_ids: [matter.matter_id] } });
    expect(hold.status(), await hold.text()).toBe(201);
    holdId = ((await hold.json()) as { hold_id: string }).hold_id;
    await lead.page.goto(`/ui/matters/${matter.matter_id}`);
    await expect(lead.page.getByTestId("matter-on-hold")).toContainText(`E2E-TMP hold ${stamp}`);
    const other = await upload(request, headers, matter.matter_id, `e2e-working-${stamp}.txt`);   // work goes on under a hold
    expect((await request.post(`/api/documents/${other}/archive`, { headers, data: { reason: "not needed" } })).status()).toBe(409);
    expect((await request.post(`/api/records/holds/${holdId}/release`, { headers: asAdmin, data: { reason: "E2E inquiry closed" } })).status()).toBe(200);
    holdId = null;

    // Close it; records management says its period has ended; the first person proposes destroying it.
    expect((await request.post(`/api/matters/${matter.matter_id}/close`, { headers, data: { outcome: "Completed" } })).status()).toBe(200);
    const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);
    expect((await request.put(`/api/records/matters/${matter.matter_id}/retention`, { headers: asAdmin, data: { due: yesterday, reason: "E2E: period ended" } })).status()).toBe(200);
    await lead.page.reload();
    await expect(lead.page.getByTestId("matter-retention")).toContainText("due for a decision");
    await lead.ctx.close();

    const first = await as(browser, admin.member_id);
    await first.page.goto("/ui/admin");
    await first.page.getByTestId("admin-tab-records").click();
    const row = first.page.getByTestId("records-due-row").filter({ hasText: `E2E-TMP records matter ${stamp}` });
    await row.getByTestId("records-propose-destroy").click();
    await first.page.getByTestId("confirm-accept").click();
    const proposal = first.page.getByTestId("records-proposal").filter({ hasText: `E2E-TMP records matter ${stamp}` });
    await expect(proposal).toContainText("Waiting for a second person");
    await expect(proposal.getByTestId("records-approve")).toHaveCount(0);
    await first.ctx.close();
    const count = async () => ((await (await request.get(`/api/documents?matter_id=${matter.matter_id}`, { headers })).json()) as { total: number }).total;
    expect(await count()).toBe(2);

    // The second person approves: the documents are gone for good, the matter's shell says so.
    const approver = await as(browser, second);
    await approver.page.goto("/ui/admin");
    await approver.page.getByTestId("admin-tab-records").click();
    await approver.page.getByTestId("records-proposal").filter({ hasText: `E2E-TMP records matter ${stamp}` }).getByTestId("records-approve").click();
    await approver.page.getByTestId("confirm-accept").click();
    await expect.poll(count).toBe(0);
    await approver.ctx.close();
    const shell = await as(browser, partner.member_id);
    await shell.page.goto(`/ui/matters/${matter.matter_id}`);
    await expect(shell.page.getByTestId("matter-destroyed")).toBeVisible();
    await shell.ctx.close();
  } finally {
    if (holdId) await request.post(`/api/records/holds/${holdId}/release`, { headers: asAdmin, data: { reason: "E2E cleanup" } });
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
    await request.post(`/api/people/${second}/deactivate`, { headers: asAdmin, data: { reason: "E2E finished" } });
  }
});
