import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/**
 * Plan 21 S10: a document you open shows under "Recently opened"; a star makes it a favourite; the filters on
 * the documents list can be saved under a name and put back; two documents can be linked as related.
 * Records are named E2E-TMP / e2e- so the global teardown removes them.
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
    headers, data: { title: `E2E-TMP personal lists ${stamp}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner.member_id },
  });
  expect(made.status(), await made.text()).toBe(201);
  const matter = (await made.json()) as { matter_id: string };

  const upload = async (label: string) => {
    const name = `e2e-${label}-${stamp}.txt`;
    const batch = await request.post("/api/uploads/batches", {
      headers, multipart: { matter_id: matter.matter_id, files: { name, mimeType: "text/plain", buffer: Buffer.from(`E2E ${label} ${stamp}`) } },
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
    const doc = (await (await request.get(`/api/documents/${id}?lean=true&track=false`, { headers })).json()) as { doc_number?: number; document?: { doc_number: number } };
    return { id: id!, name, number: doc.doc_number ?? doc.document?.doc_number };
  };
  const lease = await upload("lease");
  const notice = await upload("notice");
  return { partner: partner.member_id, headers, lease, notice, stamp, restore };
}

test("recently opened, favourites, a saved search and a related document", async ({ page, request }) => {
  test.setTimeout(150_000);
  const s = await setup(request);
  const searchName = `E2E search ${s.stamp}`;
  try {
    await page.setExtraHTTPHeaders({ "X-Member-Id": s.partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), s.partner);

    // Opening the lease puts it on Home under "Recently opened".
    await page.goto(`/ui/documents/${s.lease.id}`);
    await expect(page.getByTestId("favourite-star")).toHaveAttribute("aria-pressed", "false");
    await page.getByTestId("favourite-star").click();
    await expect(page.getByTestId("favourite-star")).toHaveAttribute("aria-pressed", "true");

    // Link the notice to it by number, from the Info panel.
    await page.getByRole("tab", { name: "Details", exact: true }).click();
    await page.getByTestId("related-add").click();
    await page.getByTestId("related-relation").selectOption("has_attachment");
    await page.getByTestId("related-ref").fill(String(s.notice.number));
    await page.getByTestId("related-submit").click();
    await expect(page.getByTestId("related-row")).toContainText("Has attachment");
    const seenFromOther = (await (await request.get(`/api/documents/${s.notice.id}/related`, { headers: s.headers })).json()) as { items: { document_id: string; relation: string }[] };
    expect(seenFromOther.items.map((i) => [i.document_id, i.relation])).toEqual([[s.lease.id, "attachment_of"]]);

    await page.goto("/ui/");
    await expect(page.getByTestId("home-recent-documents")).toContainText(`e2e-lease-${s.stamp}`);

    // Favourites: only the starred one.
    await page.goto("/ui/documents?view=favourites");
    const table = page.getByTestId("documents-table");
    await expect(table).toContainText(`e2e-lease-${s.stamp}`);
    await expect(table).not.toContainText(`e2e-notice-${s.stamp}`);

    // Save the filters now showing, clear them, and put them back from the saved search.
    await page.getByTestId("documents-view-all").click();
    await page.getByTestId("documents-search").fill(`e2e-notice-${s.stamp}`);
    await expect(table).toContainText(`e2e-notice-${s.stamp}`);
    await expect(table).not.toContainText(`e2e-lease-${s.stamp}`);
    await page.getByTestId("save-search").click();
    await page.getByTestId("save-search-name").fill(searchName);
    await page.getByTestId("save-search-submit").click();
    const chip = page.getByTestId("saved-search").filter({ hasText: searchName });
    await expect(chip).toBeVisible();
    await page.getByTestId("documents-search").fill("");
    await chip.getByTestId("saved-search-apply").click();
    await expect(page.getByTestId("documents-search")).toHaveValue(`e2e-notice-${s.stamp}`);
    await chip.getByTestId("saved-search-remove").click();
    await expect(chip).toHaveCount(0);
  } finally {
    const mine = ((await (await request.get("/api/me/saved-searches", { headers: s.headers })).json()) as { items: { search_id: string; name: string }[] }).items;
    for (const x of mine.filter((m) => m.name === searchName)) await request.delete(`/api/me/saved-searches/${x.search_id}`, { headers: s.headers });
    await request.delete(`/api/me/favourites/document/${s.lease.id}`, { headers: s.headers });
    await s.restore();
  }
});
