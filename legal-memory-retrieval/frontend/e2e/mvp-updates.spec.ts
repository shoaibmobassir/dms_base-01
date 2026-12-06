import { expect, test } from "./mvp-fixtures";

/**
 * Plan 21 S14: follow a matter; when a colleague adds a document there it shows under Updates with a count
 * in the navigation, and the count clears once the page has been opened. Records are named E2E-TMP / e2e-.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

test("following a matter brings its news to Updates", async ({ page, request }) => {
  test.setTimeout(150_000);
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const colleague = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const headers = { "X-Member-Id": partner.member_id };
  const key = "matters.require_conflict_check";
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: false } });
  let matterId = "";
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const stamp = Date.now();
    const made = await request.post("/api/matters", {
      headers,
      data: { title: `E2E-TMP followed matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner.member_id,
        team: [{ member_id: colleague.member_id, role: "Associate" }] },
    });
    expect(made.status(), await made.text()).toBe(201);
    matterId = ((await made.json()) as { matter_id: string }).matter_id;
    const countBefore = ((await (await request.get("/api/me/feed/summary", { headers })).json()) as { new: number; waiting: number });

    await page.setExtraHTTPHeaders({ "X-Member-Id": partner.member_id });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
    await page.goto(`/ui/matters/${matterId}`);
    await page.getByTestId("follow-matter").click();
    await expect(page.getByTestId("follow-matter")).toHaveAttribute("aria-pressed", "true");

    // A colleague on the matter adds a document.
    const name = `e2e-followed-${stamp}.txt`;
    const batch = await request.post("/api/uploads/batches", {
      headers: { "X-Member-Id": colleague.member_id },
      multipart: { matter_id: matterId, files: { name, mimeType: "text/plain", buffer: Buffer.from(`E2E followed ${stamp}`) } },
    });
    expect(batch.status(), await batch.text()).toBe(200);
    const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
    expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers: { "X-Member-Id": colleague.member_id } })).status());
    await expect.poll(async () =>
      ((await (await request.get("/api/me/feed/summary", { headers })).json()) as { new: number }).new, { timeout: 60_000 }).toBe(countBefore.new + 1);

    await page.reload();
    // The Inbox (Updates tab) carries the news; its count in the sidebar includes it.
    await expect(page.getByTestId("inbox-count")).toBeVisible();
    await page.goto("/ui/inbox?tab=updates");
    const item = page.getByTestId("news-item").filter({ hasText: name });
    await expect(item).toContainText("added");
    await expect(item).toContainText(`E2E-TMP followed matter ${stamp}`);
    // Seen: the summary no longer counts it.
    await expect.poll(async () => ((await (await request.get("/api/me/feed/summary", { headers })).json()) as { new: number }).new).toBe(0);
    await item.click();
    await expect(page).toHaveURL(/\/documents\//);
  } finally {
    if (matterId) await request.delete(`/api/me/follows/matter/${matterId}`, { headers });
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
  }
});
