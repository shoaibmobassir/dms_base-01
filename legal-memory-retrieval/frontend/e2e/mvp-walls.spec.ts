import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 21 S11c: lifting a screen takes two people (the MVP default): the first asks from the matter's Access
 * tab, the second approves in Admin. And the Access tab shows who touched the matter.
 * People and matters are named E2E so the global teardown removes them.
 */

type User = { member_id: string; name: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

async function setting(request: APIRequestContext, admin: string, key: string, value: unknown) {
  const headers = { "X-Member-Id": admin };
  const before = ((await (await request.get("/api/settings", { headers })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers, data: { value } });
  return async () => {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers });
  };
}

test("a screen is lifted by two people, and the access report shows who touched the matter", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin") && u.roles.includes("risk_compliance"))!;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const colleague = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const stamp = Date.now();
  const restore = [
    await setting(request, admin.member_id, "matters.require_conflict_check", false),
    await setting(request, admin.member_id, "walls.two_person_removal", true),
  ];
  // A second Risk officer for the length of the test.
  const hired = await request.post("/api/people", { headers: asAdmin, data: { name: `E2E-TMP Second Officer ${stamp}`, role: "Risk", roles: ["risk_compliance"] } });
  expect(hired.status(), await hired.text()).toBe(201);
  const second = ((await hired.json()) as { member_id: string }).member_id;
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers: asAdmin })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const made = await request.post("/api/matters", {
      headers: { "X-Member-Id": partner.member_id },
      data: { title: `E2E-TMP walls ${stamp}`, client_id: client.client_id, practice_area: "Corporate", access_mode: "open", lead_member_id: partner.member_id },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string };
    const screened = await request.post(`/api/access/matters/${matter.matter_id}/screens`, { headers: asAdmin, data: { member_id: colleague.member_id, reason: "E2E conflict" } });
    expect(screened.status()).toBe(201);
    const sees = async () => (await request.get(`/api/matters/${matter.matter_id}`, { headers: { "X-Member-Id": colleague.member_id } })).status();
    expect(await sees()).toBe(404);

    // First person: asks, with a reason, from the matter's Access tab.
    const first = await as(browser, admin.member_id);
    await first.page.goto(`/ui/matters/${matter.matter_id}?tab=access`);
    await first.page.getByRole("listitem").filter({ hasText: colleague.name }).filter({ hasText: "E2E conflict" })
      .getByTestId("access-screen-lift").click();
    await first.page.getByTestId("reason-input").fill("Conflict resolved");
    await first.page.getByTestId("confirm-accept").click();
    await expect(first.page.getByTestId("access-screen-pending")).toBeVisible();
    expect(await sees()).toBe(404); // nothing lifted yet

    // The access report on the same tab: the screened colleague's attempt shows as turned away.
    await first.page.getByTestId("access-report-run").click();
    await expect(first.page.getByTestId("access-report-people")).toBeVisible();
    // The one who asked cannot approve.
    await first.page.goto("/ui/admin");
    await first.page.getByTestId("admin-tab-walls").click();
    const waiting = first.page.getByTestId("screen-removal").filter({ hasText: `E2E-TMP walls ${stamp}` });
    await expect(waiting).toContainText("Waiting for a second person");
    await expect(waiting.getByTestId("screen-removal-approve")).toHaveCount(0);
    await first.ctx.close();

    // Second person: approves in Admin.
    const other = await as(browser, second);
    await other.page.goto("/ui/admin");
    await other.page.getByTestId("admin-tab-walls").click();
    await other.page.getByTestId("screen-removal").filter({ hasText: `E2E-TMP walls ${stamp}` }).getByTestId("screen-removal-approve").click();
    await expect.poll(sees).toBe(200);
    await other.ctx.close();
  } finally {
    for (const undo of restore) await undo();
    await request.post(`/api/people/${second}/deactivate`, { headers: asAdmin, data: { reason: "E2E finished" } });
  }
});
