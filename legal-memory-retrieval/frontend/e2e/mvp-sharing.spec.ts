import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/**
 * Plan 21 S15: a lawyer shares a document through a link; someone with no account opens it and can read but
 * not download; the link is withdrawn and stops working. Then the lawyer requests files, and the outsider
 * sends one in, which lands in the matter. Records are named E2E-TMP / e2e-.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function setup(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const headers = { "X-Member-Id": partner.member_id };
  const key = "matters.require_conflict_check";
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: false } });
  const restore = async () => {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
  };
  const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
    items: { client_id: string; status?: string }[];
  }).items.find((c) => !c.status || c.status === "active")!;
  const stamp = Date.now();
  const made = await request.post("/api/matters", {
    headers, data: { title: `E2E-TMP sharing matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner.member_id },
  });
  expect(made.status(), await made.text()).toBe(201);
  const matter = (await made.json()) as { matter_id: string };
  const name = `e2e-shared-${stamp}.txt`;
  const batch = await request.post("/api/uploads/batches", {
    headers, multipart: { matter_id: matter.matter_id, files: { name, mimeType: "text/plain", buffer: Buffer.from(`E2E shared words ${stamp}`) } },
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
  return { partner: partner.member_id, headers, matter, documentId: documentId!, name, stamp, restore };
}

test("a document is shared by link, read by someone with no account, and the link is withdrawn", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const s = await setup(request);
  try {
    const mine = await browser.newContext();
    await mine.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await mine.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    const page = await mine.newPage();
    await page.goto(`/ui/documents/${s.documentId}`);
    await page.getByTestId("document-share").click();
    await page.getByTestId("share-recipient").fill("E2E Client");
    await page.getByTestId("share-note").fill("For your review");
    await page.getByTestId("share-submit").click();
    const url = await page.getByTestId("share-url").inputValue();
    expect(url).toMatch(/\/s\/[\w-]{40,}$/);
    await page.getByRole("button", { name: "Done" }).click();
    await expect(page.getByTestId("shared-outside-badge")).toContainText("Shared outside (1)");

    // Someone with no account and no sign-in opens the address.
    const outside = await browser.newContext();
    const visitor = await outside.newPage();
    await visitor.goto(url);
    await expect(visitor.getByRole("heading")).toHaveText(s.name);
    await expect(visitor.getByText("For your review")).toBeVisible();
    await expect(visitor.getByTestId("shared-read")).toBeVisible();
    await expect(visitor.getByTestId("shared-download")).toHaveCount(0);       // read only, as made
    await expect(visitor.getByText("they cannot be downloaded")).toBeVisible();
    const token = url.split("/").pop()!;
    const read = await outside.request.get(`/api/share/${token}/documents/${s.documentId}/view`);
    expect(read.status()).toBe(200);
    expect(await read.text()).toContain(`E2E shared words ${s.stamp}`);
    expect((await outside.request.get(`/api/share/${token}/documents/${s.documentId}/download`)).status()).toBe(403);

    // Withdrawn from the matter's Access tab: the address stops working at once.
    await page.goto(`/ui/matters/${s.matter.matter_id}?tab=access`);
    const row = page.getByTestId("share-link").filter({ hasText: s.name });
    await expect(row).toContainText("for E2E Client");
    await expect(row).toContainText("read only");
    await row.getByTestId("share-withdraw").click();
    await expect(row).toContainText("withdrawn");
    await visitor.reload();
    await expect(visitor.getByRole("heading")).toHaveText("This link is not available");
    await outside.close();
    await mine.close();
  } finally {
    await s.restore();
  }
});

test("files requested from outside the firm arrive in the matter", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const s = await setup(request);
  try {
    const mine = await browser.newContext();
    await mine.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await mine.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    const page = await mine.newPage();
    await page.goto(`/ui/matters/${s.matter.matter_id}?tab=access`);
    await page.getByTestId("request-files").click();
    await page.getByTestId("request-recipient").fill("E2E Client");
    await page.getByTestId("request-note").fill("Proof of address");
    await page.getByTestId("request-folder").fill("From client");
    await page.getByTestId("request-max-files").fill("2");
    await page.getByTestId("request-submit").click();
    const url = await page.getByTestId("share-url").inputValue();
    await mine.close();

    const outside = await browser.newContext();
    const visitor = await outside.newPage();
    await visitor.goto(url);
    await expect(visitor.getByText("Proof of address")).toBeVisible();
    await visitor.getByLabel("Your name").fill("E2E Client");
    const sent = `e2e-received-${s.stamp}.txt`;
    await visitor.locator('input[type="file"]').setInputFiles({ name: sent, mimeType: "text/plain", buffer: Buffer.from(`E2E proof ${s.stamp}`) });
    await visitor.getByRole("button", { name: "Send files" }).click();
    await expect(visitor.getByRole("status")).toContainText(`Received: ${sent}`);
    await outside.close();

    await expect.poll(async () => {
      const docs = (await (await request.get(`/api/documents?matter_id=${s.matter.matter_id}`, { headers: s.headers })).json()) as {
        items: { title: string; author_name: string | null; folder_path: string }[];
      };
      const got = docs.items.find((d) => d.title === sent);
      return got ? `${got.author_name} / ${got.folder_path}` : null;
    }, { timeout: 60_000 }).toBe("E2E Client / From client");
  } finally {
    await s.restore();
  }
});
