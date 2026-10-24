import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/**
 * Plan 21 S4: a new matter is Pending until a conflict check covering the other side is on record and
 * clear; then the lead opens it. Records are named E2E-TMP so the global teardown removes them.
 */

type User = { member_id: string; roles: string[]; active: boolean };

async function people(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"));
  const partner = users.find((u) => u.roles.includes("partner"));
  if (!admin || !partner) throw new Error("the seeded firm needs a firm administrator and a partner");
  return { admin: admin.member_id, partner: partner.member_id };
}

test("a pending matter is cleared by a conflict check and then opened", async ({ page, request }) => {
  const { admin, partner } = await people(request);
  const asAdmin = { "X-Member-Id": admin };
  const asPartner = { "X-Member-Id": partner };
  // Remember exactly what the firm had: a stored value, or nothing stored (the default applies).
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as {
    items: { key: string; value: unknown; changed: boolean }[];
  }).items.find((s) => s.key === "matters.require_conflict_check")!;
  await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: true } });
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers: asPartner })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active");
    if (!client) throw new Error("no active client in the seeded firm");
    const stamp = Date.now();
    const created = await request.post("/api/matters", {
      headers: asPartner,
      data: { title: `E2E-TMP pending matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", opposing_party: `E2E-TMP Otherside ${stamp} Ltd` },
    });
    expect(created.status()).toBe(201);
    const matter = (await created.json()) as { matter_id: string; matter_number: string; status: string };
    expect(matter.status).toBe("Pending");

    await page.setExtraHTTPHeaders({ "X-Member-Id": partner });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner);
    await page.goto(`/ui/matters/${matter.matter_id}`);
    await expect(page.getByTestId("matter-number")).toHaveText(`No. ${matter.matter_number}`);
    const banner = page.getByTestId("matter-pending-banner");
    await expect(banner).toContainText("It opens once a conflict check");
    await expect(page.getByTestId("matter-open")).toHaveCount(0);

    await page.getByTestId("matter-run-conflict-check").click();
    await expect(banner).toContainText("the matter can be opened");
    await page.getByTestId("matter-open").click();
    await expect(page.getByTestId("matter-pending-banner")).toHaveCount(0);
    const after = (await (await request.get(`/api/matters/${matter.matter_id}`, { headers: asPartner })).json()) as { matter: { status: string } };
    expect(after.matter.status).toBe("Open");
  } finally {
    if (before.changed) await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: before.value } });
    else await request.delete("/api/settings/matters.require_conflict_check", { headers: asAdmin });
  }
});
