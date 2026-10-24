import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/** Plan 21 S5: a matter carries profile fields (ours and the firm's own), edited on the matter page and defined in Admin. */

type User = { member_id: string; roles: string[]; active: boolean };

async function people(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"));
  const partner = users.find((u) => u.roles.includes("partner"));
  if (!admin || !partner) throw new Error("the seeded firm needs a firm administrator and a partner");
  return { admin: admin.member_id, partner: partner.member_id };
}

test("the firm defines a field; a lawyer fills matter details and sees them on the matter", async ({ page, request }) => {
  const { admin, partner } = await people(request);
  const asAdmin = { "X-Member-Id": admin };
  const asPartner = { "X-Member-Id": partner };
  const stamp = Date.now();
  const fieldLabel = `E2E funding ${stamp}`;
  let fieldKey: string | null = null;
  const setting = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as {
    items: { key: string; value: unknown; changed: boolean }[];
  }).items.find((s) => s.key === "matters.require_conflict_check")!;
  await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: false } });
  try {
    // The administrator adds a field in Admin → Fields.
    await page.setExtraHTTPHeaders({ "X-Member-Id": admin });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin);
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-fields").click();
    await expect(page.getByTestId("field-case_number")).toBeVisible();
    await page.getByTestId("field-new-label").fill(fieldLabel);
    await page.getByTestId("field-add").click();
    const fields = ((await (await request.get("/api/profile-fields?scope=matter", { headers: asAdmin })).json()) as {
      items: { field_key: string; label: string }[];
    }).items;
    await expect.poll(async () => {
      const now = ((await (await request.get("/api/profile-fields?scope=matter", { headers: asAdmin })).json()) as { items: { field_key: string; label: string }[] }).items;
      fieldKey = now.find((f) => f.label === fieldLabel)?.field_key ?? null;
      return fieldKey;
    }).not.toBeNull();
    expect(fields.length).toBeGreaterThan(10);

    // A partner opens a matter and records its details.
    const client = ((await (await request.get("/api/clients?limit=50", { headers: asPartner })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const created = await request.post("/api/matters", {
      headers: asPartner,
      data: { title: `E2E-TMP details matter ${stamp}`, client_id: client.client_id, practice_area: "Disputes", matter_type: "Litigation" },
    });
    expect(created.status()).toBe(201);
    const matter = (await created.json()) as { matter_id: string };

    const lawyer = await page.context().browser()!.newContext({ baseURL: new URL(page.url()).origin });
    const p = await lawyer.newPage();
    await p.setExtraHTTPHeaders({ "X-Member-Id": partner });
    await p.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner);
    await p.goto(`/ui/matters/${matter.matter_id}`);
    await p.getByTestId("matter-details-edit").click();
    await p.getByTestId("profile-case_number").fill(`CS(COMM) ${stamp}/2026`);
    await p.getByTestId("profile-stage").selectOption({ label: "Pleadings" });
    await p.getByTestId("profile-next_hearing_date").fill("2026-12-01");
    await p.getByTestId(`profile-${fieldKey}`).fill("Fixed fee");
    await p.getByTestId("profile-save").click();
    await expect(p.getByTestId("profile-dialog")).toHaveCount(0);

    const card = p.getByTestId("matter-details");
    await expect(card.getByTestId("profile-value-case_number")).toContainText(`CS(COMM) ${stamp}/2026`);
    await expect(card.getByTestId("profile-value-stage")).toContainText("Pleadings");
    await expect(card.getByTestId(`profile-value-${fieldKey}`)).toContainText("Fixed fee");

    // The case number finds the matter in the list.
    await p.goto(`/ui/matters?q=${encodeURIComponent(`CS(COMM) ${stamp}/2026`)}&status=all`);
    await expect(p.getByText(`E2E-TMP details matter ${stamp}`)).toBeVisible();
    await lawyer.close();
  } finally {
    if (fieldKey) {
      // The matter (removed by the global teardown) holds a value, so the field is retired here rather than deleted.
      await request.patch(`/api/profile-fields/matter/${fieldKey}`, { headers: asAdmin, data: { active: false } });
    }
    if (setting.changed) await request.put("/api/settings/matters.require_conflict_check", { headers: asAdmin, data: { value: setting.value } });
    else await request.delete("/api/settings/matters.require_conflict_check", { headers: asAdmin });
  }
});
