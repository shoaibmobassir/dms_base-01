import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 21 S8b: who can do what to a matter, as the page shows it. A colleague who can only read sees no
 * controls; a closed matter is read-only for its own lead until reopened; an administrator deletes a
 * matter opened by mistake. Records are named E2E-TMP so the global teardown removes what is left.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function cast(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"));
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner");
  const colleague = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner");
  if (!admin || !partner || !colleague) throw new Error("the seeded firm needs an administrator, a partner and a fee earner");
  return { admin: admin.member_id, partner: partner.member_id, colleague: colleague.member_id };
}

/**
 * Settings these specs depend on, put where the product's own rules need them for the length of a test (matters open
 * at once, a closed matter read-only); each is put back afterwards, whatever the database held before.
 */
async function openAtOnce(request: APIRequestContext, admin: string) {
  const headers = { "X-Member-Id": admin };
  const wanted: Record<string, boolean> = { "matters.require_conflict_check": false, "matters.closed_read_only": true };
  const all = ((await (await request.get("/api/settings", { headers })).json()) as { items: Setting[] }).items;
  const before = Object.keys(wanted).map((key) => all.find((s) => s.key === key)!);
  for (const [key, value] of Object.entries(wanted)) await request.put(`/api/settings/${key}`, { headers, data: { value } });
  return async () => {
    for (const b of before) {
      if (b.changed) await request.put(`/api/settings/${b.key}`, { headers, data: { value: b.value } });
      else await request.delete(`/api/settings/${b.key}`, { headers });
    }
  };
}

async function newMatter(request: APIRequestContext, partner: string, label: string) {
  const headers = { "X-Member-Id": partner };
  const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
    items: { client_id: string; status?: string }[];
  }).items.find((c) => !c.status || c.status === "active");
  if (!client) throw new Error("no active client in the seeded firm");
  const made = await request.post("/api/matters", {
    headers,
    data: { title: `E2E-TMP ${label} ${Date.now()}`, client_id: client.client_id, practice_area: "Corporate", access_mode: "open", lead_member_id: partner },
  });
  expect(made.status()).toBe(201);
  return (await made.json()) as { matter_id: string; matter_number: string; status: string };
}

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

test("a colleague who can only read a matter sees no way to change it; its lead does", async ({ browser, request }) => {
  const { admin, partner, colleague } = await cast(request);
  const restore = await openAtOnce(request, admin);
  try {
    const matter = await newMatter(request, partner, "read only for others");

    const reader = await as(browser, colleague);
    await reader.page.goto(`/ui/matters/${matter.matter_id}?tab=timeline`);
    await expect(reader.page.getByTestId("matter-number")).toHaveText(`No. ${matter.matter_number}`);
    // The menu holds "Open documents in tabs" for everyone; nothing that changes the matter is in it.
    await reader.page.getByTestId("matter-more").click();
    await expect(reader.page.getByTestId("matter-workbench")).toBeVisible();
    for (const id of ["matter-edit", "matter-close", "matter-delete", "matter-template"]) await expect(reader.page.getByTestId(id)).toHaveCount(0);
    await reader.page.keyboard.press("Escape");
    await expect(reader.page.getByTestId("timeline-add")).toHaveCount(0);
    await reader.ctx.close();
    // The server agrees with the page.
    const refused = await request.post(`/api/matters/${matter.matter_id}/events`, {
      headers: { "X-Member-Id": colleague }, data: { title: "Not mine to add", occurred_on: "2026-10-01" },
    });
    expect(refused.status()).toBe(403);

    const lead = await as(browser, partner);
    await lead.page.goto(`/ui/matters/${matter.matter_id}?tab=timeline`);
    await expect(lead.page.getByTestId("timeline-add")).toBeVisible();
    await lead.page.getByTestId("matter-more").click();
    await expect(lead.page.getByTestId("matter-edit")).toBeVisible();
    await expect(lead.page.getByTestId("matter-delete")).toHaveCount(0); // an open matter is not the lead's to delete
    await lead.ctx.close();
  } finally {
    await restore();
  }
});

test("a closed matter is read-only for its lead until it is reopened", async ({ browser, request }) => {
  const { admin, partner } = await cast(request);
  const restore = await openAtOnce(request, admin);
  try {
    const matter = await newMatter(request, partner, "closed is read only");
    const headers = { "X-Member-Id": partner };
    expect((await request.post(`/api/matters/${matter.matter_id}/close`, { headers, data: { outcome: "Settled" } })).status()).toBe(200);

    const { ctx, page } = await as(browser, partner);
    await page.goto(`/ui/matters/${matter.matter_id}?tab=timeline`);
    await expect(page.getByTestId("matter-read-only")).toContainText("read-only until it is reopened");
    await expect(page.getByTestId("timeline-add")).toHaveCount(0);
    const late = await request.post(`/api/matters/${matter.matter_id}/events`, { headers, data: { title: "Too late", occurred_on: "2026-10-02" } });
    expect(late.status()).toBe(409);

    await page.getByTestId("matter-reopen").click();
    await page.getByTestId("reopen-reason").fill("Appeal filed");
    await page.getByTestId("reopen-matter-submit").click();
    await expect(page.getByTestId("matter-closed-banner")).toHaveCount(0);
    await expect(page.getByTestId("timeline-add")).toBeVisible();
    await ctx.close();
  } finally {
    await restore();
  }
});

test("an administrator deletes a matter opened by mistake, with a reason", async ({ browser, request }) => {
  const { admin, partner } = await cast(request);
  const restore = await openAtOnce(request, admin);
  try {
    const matter = await newMatter(request, partner, "opened by mistake");
    const { ctx, page } = await as(browser, admin);
    await page.goto(`/ui/matters/${matter.matter_id}`);
    await page.getByTestId("matter-more").click();
    await page.getByTestId("matter-delete").click();
    const submit = page.getByTestId("delete-matter-submit");
    await expect(submit).toBeDisabled(); // a reason is required
    await page.getByTestId("delete-matter-reason").fill("Opened twice by mistake");
    await submit.click();
    await expect(page).toHaveURL(/\/ui\/matters\/?$/);
    await ctx.close();
    expect((await request.get(`/api/matters/${matter.matter_id}`, { headers: { "X-Member-Id": partner } })).status()).toBe(404);
  } finally {
    await restore();
  }
});
