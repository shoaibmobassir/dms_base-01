import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/**
 * Plan 21 S7: a document carries a profile (class, status, date, the firm's fields): set when it is uploaded,
 * edited on its page, and changed for many documents at once from the list.
 */

type User = { member_id: string; roles: string[]; active: boolean };

async function setup(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  // Prefer the named E2E caller when it is a partner; each browser page also names
  // its own persona explicitly, so access checks are representative.
  const partner = users.find((u) => u.member_id === process.env.E2E_DEV_MEMBER && u.roles.includes("partner"))
    ?? users.find((u) => u.roles.includes("partner"))!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const asPartner = { "X-Member-Id": partner.member_id };
  const setting = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as {
    items: { key: string; value: unknown; changed: boolean }[];
  }).items.find((s) => s.key === "matters.require_conflict_check")!;
  await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: false } });
  const client = ((await (await request.get("/api/clients?limit=50", { headers: asPartner })).json()) as {
    items: { client_id: string; status?: string }[];
  }).items.find((c) => !c.status || c.status === "active")!;
  const stamp = Date.now();
  const created = await request.post("/api/matters", {
    headers: asPartner,
    data: { title: `E2E-TMP documents matter ${stamp}`, client_id: client.client_id, practice_area: "Disputes", matter_type: "Litigation" },
  });
  expect(created.status()).toBe(201);
  const matter = (await created.json()) as { matter_id: string };
  const restore = async () => {
    if (setting.changed) await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: setting.value } });
    else await request.delete("/api/settings/matters.require_conflict_check", { headers: asAdmin });
  };
  return { partner: partner.member_id, asPartner, matter, stamp, restore };
}

async function upload(request: APIRequestContext, headers: Record<string, string>, matterId: string, names: string[], profile?: object, folder = "") {
  const made = await request.post("/api/uploads/batches", {
    headers,
    multipart: {
      matter_id: matterId,
      folder_prefix: folder,
      ...(profile ? { profile: JSON.stringify(profile) } : {}),
      // Playwright sends one part per key, so one file per batch.
      files: { name: names[0], mimeType: "text/plain", buffer: Buffer.from(`E2E ${names[0]} ${Date.now()} ${Math.random()}`) },
    },
  });
  expect(made.status(), await made.text()).toBe(200);
  const batch = (await made.json()) as { batch_id: string };
  const ran = await request.post(`/api/uploads/batches/${batch.batch_id}/run`, { headers });
  expect([200, 202]).toContain(ran.status());
  let id: string | null = null;
  await expect.poll(async () => {
    const b = (await (await request.get(`/api/uploads/batches/${batch.batch_id}`, { headers })).json()) as { batch: { files: { document_id: string | null; status: string }[] } };
    id = b.batch.files[0]?.status === "indexed" ? b.batch.files[0].document_id : null;
    return id;
  }, { timeout: 60_000 }).not.toBeNull();
  return id!;
}

test("a document's details are set at upload and edited on its page", async ({ page, request }) => {
  const s = await setup(request);
  try {
    const doc = await upload(request, s.asPartner, s.matter.matter_id, [`e2e-plaint-${s.stamp}.txt`],
      { document_type: "Pleading", status: "Draft", doc_date: "2026-03-14", profile: { court_filing_ref: `DIARY ${s.stamp}` } }, "Pleadings/Ours");
    await page.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    await page.goto(`/ui/documents/${doc}`);
    await page.getByRole("tab", { name: "Details", exact: true }).click();
    const panel = page.getByTestId("document-profile");
    await expect(panel.getByTestId("document-class")).toHaveText("Pleading");
    await expect(panel.getByTestId("document-status")).toHaveText("Draft");
    await expect(panel.getByTestId("profile-value-court_filing_ref")).toContainText(`DIARY ${s.stamp}`);

    await page.getByTestId("document-profile-edit").click();
    await page.getByTestId("doc-profile-status").selectOption({ label: "Filed" });
    await page.getByTestId("profile-filed_on").fill("2026-03-15");
    await page.getByTestId("profile-confidentiality").selectOption({ label: "Confidential" });
    await page.getByTestId("doc-profile-save").click();
    await expect(page.getByTestId("document-profile-dialog")).toHaveCount(0);
    await expect(panel.getByTestId("document-status")).toHaveText("Filed");
    await expect(panel.getByTestId("profile-value-confidentiality")).toContainText("Confidential");

    const saved = (await (await request.get(`/api/documents/${doc}/profile`, { headers: s.asPartner })).json()) as { status: string; profile: Record<string, unknown> };
    expect(saved.status).toBe("Filed");
    expect(saved.profile).toMatchObject({ filed_on: "2026-03-15", confidentiality: "confidential", court_filing_ref: `DIARY ${s.stamp}` });
  } finally {
    await s.restore();
  }
});

test("several documents are given the same class at once from the list", async ({ page, request }) => {
  const s = await setup(request);
  try {
    const a = await upload(request, s.asPartner, s.matter.matter_id, [`e2e-exhibit-a-${s.stamp}.txt`]);
    const b = await upload(request, s.asPartner, s.matter.matter_id, [`e2e-exhibit-b-${s.stamp}.txt`]);
    await page.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    await page.goto(`/ui/documents?q=${encodeURIComponent(`e2e-exhibit`)}`);
    await page.getByTestId(`select-${a}`).check();
    await page.getByTestId(`select-${b}`).check();
    await page.getByTestId("bulk-details").click();
    await page.getByTestId("bulk-class").selectOption({ label: "Evidence / exhibit" });
    await page.getByTestId("bulk-profile-save").click();
    await expect(page.getByTestId("bulk-profile-dialog")).toHaveCount(0);
    for (const id of [a, b]) {
      const p = (await (await request.get(`/api/documents/${id}/profile`, { headers: s.asPartner })).json()) as { document_type: string };
      expect(p.document_type).toBe("Evidence / exhibit");
    }
  } finally {
    await s.restore();
  }
});

test("a lawyer can add and remove a tag directly from document details", async ({ page, request }) => {
  const s = await setup(request);
  try {
    const doc = await upload(request, s.asPartner, s.matter.matter_id, [`e2e-tags-${s.stamp}.txt`]);
    await page.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    await page.goto(`/ui/documents/${doc}`);
    await page.getByRole("tab", { name: "Details", exact: true }).click();
    const tags = page.getByTestId("document-profile-tags");
    await expect(tags.getByTestId("document-profile-manage-tags")).toHaveText("Add tags");
    await tags.getByTestId("document-profile-manage-tags").click();
    const dialog = page.getByTestId("tags-dialog");
    await dialog.getByTestId("tag-input").fill(`closing-${s.stamp}`);
    await dialog.getByRole("button", { name: "Add", exact: true }).click();
    await expect(tags).toContainText(`#closing-${s.stamp}`);
    // Clicking the tag finds every document carrying it, firm-wide.
    await dialog.getByTestId("tags-done").click();
    await tags.getByTestId("document-profile-tag").click();
    await expect(page).toHaveURL(/\/documents\?q=tag%3Aclosing-/);
    await expect(page.getByTestId(`select-${doc}`)).toBeVisible();
    await page.goBack();
    await page.getByRole("tab", { name: "Details", exact: true }).click();
    await tags.getByTestId("document-profile-manage-tags").click();
    await dialog.getByRole("button", { name: `Remove tag closing-${s.stamp}` }).click();
    await expect(tags).toContainText("No custom tags yet.");
  } finally {
    await s.restore();
  }
});

test("a lawyer files a document from inside its matter", async ({ page, request }) => {
  const s = await setup(request);
  try {
    const title = `e2e-matter-filing-${s.stamp}.txt`;
    await page.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);
    await page.goto(`/ui/matters/${s.matter.matter_id}`);
    await page.getByTestId("matter-add-documents").click();
    const flow = page.getByTestId("upload-flow");
    await expect(flow).toContainText("Filing to");
    await flow.getByTestId("upload-input").setInputFiles({
      name: title, mimeType: "text/plain", buffer: Buffer.from(`Matter filing ${s.stamp}`),
    });
    await flow.getByTestId("upload-submit").click();
    await expect(flow.getByTestId("upload-results")).toContainText("Added and indexed", { timeout: 60_000 });
    await flow.getByRole("link", { name: "Open" }).click();
    await expect(page.getByTestId("document-title")).toHaveText(title);
    const listing = (await (await request.get(`/api/documents?matter_id=${s.matter.matter_id}`, { headers: s.asPartner })).json()) as {
      items: { title: string; matter_id: string }[];
    };
    expect(listing.items).toContainEqual(expect.objectContaining({ title, matter_id: s.matter.matter_id }));
  } finally {
    await s.restore();
  }
});

test("a Word file reports a rendition failure without silently reflowing its preview", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items;
  // A seeded partner who can open a seeded Word file; partners other specs create sit only on test matters.
  // Oldest numbers first: these are the firm's seeded files, not the plain-text ones other specs upload.
  let partner: User | undefined;
  let word: { document_id: string; title: string } | undefined;
  for (const u of users.filter((u) => u.active !== false && u.roles.length === 1 && u.roles[0] === "partner")) {
    const listing = (await (await request.get("/api/documents?limit=100&sort=number&dir=asc", { headers: { "X-Member-Id": u.member_id } })).json()) as {
      items: { document_id: string; title: string }[];
    };
    word = listing.items.find((item) => item.title.toLowerCase().endsWith(".docx"));
    if (word) { partner = u; break; }
  }
  expect(word, "the demo firm should have an accessible Word file").toBeDefined();
  if (!partner || !word) return;
  const rendition = await request.get(`/api/documents/${word.document_id}/render`, { headers: { "X-Member-Id": partner.member_id } });
  expect(rendition.status()).toBe(200);
  expect((await rendition.body()).subarray(0, 5).toString()).toBe("%PDF-");
  await page.setExtraHTTPHeaders({ "X-Member-Id": partner.member_id });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
  await page.route(`**/api/documents/${word.document_id}/render*`, (route) => route.fulfill({
    status: 415, contentType: "application/json", body: JSON.stringify({ detail: "Converter unavailable for test" }),
  }));
  await page.goto(`/ui/documents/${word.document_id}`);
  await expect(page.getByTestId("document-page-error")).toContainText("page-accurate preview is unavailable");
  await expect(page.getByTestId("document-page-error")).toContainText("Converter unavailable for test");
  await expect(page.getByTestId("document-canvas")).toBeVisible();
});
