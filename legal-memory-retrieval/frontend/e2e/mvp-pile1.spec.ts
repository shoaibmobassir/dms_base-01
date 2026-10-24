import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 23, pile 1, as the screens show it: notes on a matter and its documents as one zip; a client's
 * contacts and a duplicate record merged into the real one; an opposing-team wall put up and ended.
 * Records are named E2E-TMP so the global teardown removes what is left.
 */

type User = { member_id: string; name: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

async function cast(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin") && u.roles.includes("risk_compliance"));
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner");
  const colleague = users.find((u) => u.roles.length === 1 && u.roles[0] === "fee_earner");
  if (!admin || !partner || !colleague) throw new Error("the seeded firm needs an administrator who is also Risk, a partner and a fee earner");
  return { admin: admin.member_id, partner: partner.member_id, colleague: colleague.member_id };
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

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

async function newClient(request: APIRequestContext, partner: string, admin: string, name: string) {
  const headers = { "X-Member-Id": partner };
  const check = await request.post("/api/conflicts/check", { headers, data: { names: [name], purpose: "new client" } });
  expect(check.status(), await check.text()).toBe(201);
  const checkId = ((await check.json()) as { check_id: string }).check_id;
  const made = await request.post("/api/clients", { headers, data: { name, check_id: checkId, confirm_not_duplicate: true } });
  expect(made.status(), await made.text()).toBe(201);
  const client = (await made.json()) as { client_id: string; client_number: string; status: string };
  if (client.status === "prospective") {
    const cleared = await request.post(`/api/conflicts/${checkId}/decision`, { headers: { "X-Member-Id": admin }, data: { decision: "clear", notes: "E2E" } });
    expect(cleared.status(), await cleared.text()).toBe(200);
  }
  return client;
}

async function newMatter(request: APIRequestContext, lead: string, clientId: string, label: string, team: string[] = []) {
  const made = await request.post("/api/matters", {
    headers: { "X-Member-Id": lead },
    data: { title: `E2E-TMP ${label} ${Date.now()}`, client_id: clientId, practice_area: "Corporate", access_mode: "open", lead_member_id: lead,
            team: team.map((member_id) => ({ member_id, role: "Associate" })) },
  });
  expect(made.status(), await made.text()).toBe(201);
  return (await made.json()) as { matter_id: string; title: string };
}

test("a matter carries notes for the team, and its documents come down as one zip", async ({ browser, request }) => {
  const { admin, partner } = await cast(request);
  const restore = await setting(request, admin, "matters.require_conflict_check", false);
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers: { "X-Member-Id": partner } })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const matter = await newMatter(request, partner, client.client_id, "notes");
    const up = await request.post("/api/uploads/batches", {
      headers: { "X-Member-Id": partner },
      multipart: { matter_id: matter.matter_id, files: { name: "e2e-note-attachment.txt", mimeType: "text/plain", buffer: Buffer.from(`Term sheet ${Date.now()}: the price is fixed.`) } },
    });
    expect(up.status(), await up.text()).toBe(200);
    expect((await request.post(`/api/uploads/batches/${((await up.json()) as { batch_id: string }).batch_id}/run`, { headers: { "X-Member-Id": partner } })).status()).toBe(200);

    const lead = await as(browser, partner);
    await lead.page.goto(`/ui/matters/${matter.matter_id}?tab=notes`);
    await lead.page.getByTestId("matter-note-text").fill("Client prefers calls after 4 pm. Board meets on the 20th.");
    await lead.page.getByTestId("matter-note-add").click();
    await expect(lead.page.getByTestId("matter-note").first()).toContainText("Board meets on the 20th");
    await lead.page.reload();
    await expect(lead.page.getByTestId("matter-note").first()).toContainText("Client prefers calls after 4 pm");

    await lead.page.goto(`/ui/matters/${matter.matter_id}?tab=documents`);
    const download = lead.page.waitForEvent("download");
    await lead.page.getByTestId("matter-documents-zip").click();
    expect((await download).suggestedFilename()).toMatch(/\.zip$/);
    await lead.ctx.close();
  } finally {
    await restore();
  }
});

test("a client has contacts, and a duplicate record is merged into the real one", async ({ browser, request }) => {
  const { admin, partner } = await cast(request);
  const stamp = Date.now();
  const real = await newClient(request, partner, admin, `E2E-TMP Halden Freight ${stamp}`);
  const twin = await newClient(request, partner, admin, `E2E-TMP Halden Freight Ltd ${stamp}`);

  const lead = await as(browser, partner);
  await lead.page.goto(`/ui/clients/${twin.client_id}`);
  await expect(lead.page.getByTestId("client-number")).toContainText(twin.client_number);
  await lead.page.getByTestId("client-contact-add").click();
  await lead.page.getByTestId("client-contact-name").fill("Meera Iyer");
  await lead.page.getByTestId("client-contact-email").fill("meera@halden.example");
  await lead.page.getByTestId("client-contact-save").click();
  await expect(lead.page.getByTestId("client-contacts")).toContainText("Meera Iyer");

  await lead.page.getByTestId("client-merge").click();
  await lead.page.getByTestId("merge-client-search").fill(`Halden Freight ${stamp}`);
  await lead.page.getByTestId("merge-client-option").filter({ hasText: real.client_number }).click();
  await expect(lead.page.getByTestId("merge-client-plan")).toContainText("1 contacts");
  await lead.page.getByTestId("merge-client-reason").fill("Entered twice at intake");
  await lead.page.getByTestId("merge-client-confirm").click();

  // The page moves to the client that stays: it has the contact, and answers to the old number.
  await expect(lead.page).toHaveURL(new RegExp(`/clients/${real.client_id}$`));
  await expect(lead.page.getByTestId("client-contacts")).toContainText("Meera Iyer");
  await expect(lead.page.getByText(`formerly ${twin.client_number}`)).toBeVisible();
  await lead.page.goto(`/ui/clients/${twin.client_id}`);
  await expect(lead.page.getByTestId("client-merged")).toContainText("merged into");
  await expect(lead.page.getByTestId("client-merge")).toHaveCount(0);
  await lead.ctx.close();
});

test("an opposing-team wall keeps two sides out of each other's matters until it is ended", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const { admin, partner, colleague } = await cast(request);
  const asAdmin = { "X-Member-Id": admin };
  const stamp = Date.now();
  const restore = [
    await setting(request, admin, "matters.require_conflict_check", false),
    await setting(request, admin, "walls.two_person_removal", false),
  ];
  try {
    // A second lead and a second associate, so each side has people of its own.
    const hire = async (name: string, role: string) => {
      const r = await request.post("/api/people", { headers: asAdmin, data: { name: `E2E-TMP ${name} ${stamp}`, role: "Associate", roles: [role] } });
      expect(r.status(), await r.text()).toBe(201);
      return ((await r.json()) as { member_id: string }).member_id;
    };
    const otherLead = await hire("Other Lead", "partner");
    const otherAssociate = await hire("Other Associate", "fee_earner");
    const sideA = await newClient(request, partner, admin, `E2E-TMP Kestrel Lines ${stamp}`);
    const sideB = await newClient(request, partner, admin, `E2E-TMP Orrin Docks ${stamp}`);
    const matterA = await newMatter(request, partner, sideA.client_id, "wall A", [colleague]);
    const matterB = await newMatter(request, otherLead, sideB.client_id, "wall B", [otherAssociate]);
    const sees = async (who: string, matterId: string) => (await request.get(`/api/matters/${matterId}`, { headers: { "X-Member-Id": who } })).status();
    expect(await sees(colleague, matterB.matter_id)).toBe(200);

    const risk = await as(browser, admin);
    await risk.page.goto("/ui/admin");
    await risk.page.getByTestId("admin-tab-walls").click();
    await risk.page.getByTestId("wall-new-open").click();
    const name = `E2E-TMP Kestrel v Orrin ${stamp}`;
    await risk.page.getByTestId("wall-name").fill(name);
    await risk.page.getByTestId("wall-reason").fill("Adverse parties in the harbour arbitration");
    await risk.page.getByTestId("wall-a-label").fill("Kestrel team");
    await risk.page.getByTestId("wall-b-label").fill("Orrin team");
    await risk.page.getByTestId("wall-a-client-search").fill(`Kestrel Lines ${stamp}`);
    await risk.page.getByTestId("wall-a-client").selectOption(sideA.client_id);
    await risk.page.getByTestId("wall-b-client-search").fill(`Orrin Docks ${stamp}`);
    await risk.page.getByTestId("wall-b-client").selectOption(sideB.client_id);
    await expect(risk.page.getByTestId("wall-a-chip")).toContainText("Kestrel Lines");
    await expect(risk.page.getByTestId("wall-create")).toBeDisabled();     // not before seeing who it affects
    await risk.page.getByTestId("wall-check").click();
    await expect(risk.page.getByTestId("wall-preview")).toContainText("Kestrel team: 2 people, 1 matter");
    await expect(risk.page.getByTestId("wall-preview")).toContainText("Orrin team: 2 people, 1 matter");
    await risk.page.getByTestId("wall-create").click();

    const card = risk.page.getByTestId("wall-card").filter({ hasText: name });
    await expect(card).toContainText("4 screens in place");
    await expect(card.getByTestId("wall-scope").first()).toContainText("Kestrel Lines");
    expect(await sees(colleague, matterB.matter_id)).toBe(404);
    expect(await sees(otherAssociate, matterA.matter_id)).toBe(404);
    expect(await sees(colleague, matterA.matter_id)).toBe(200);
    // Nobody is staffed across it.
    const across = await request.put(`/api/matters/${matterA.matter_id}/team/${otherAssociate}`, { headers: { "X-Member-Id": partner }, data: { role: "Associate" } });
    expect(across.status()).toBe(409);

    await card.getByTestId("wall-end").click();
    await risk.page.getByTestId("reason-input").fill("The arbitration settled");
    await risk.page.getByTestId("confirm-accept").click();
    await expect(risk.page.getByTestId("wall-card").filter({ hasText: name })).toHaveCount(0);
    expect(await sees(colleague, matterB.matter_id)).toBe(200);
    await risk.page.getByTestId("walls-show-ended").check();
    await expect(risk.page.getByTestId("wall-card").filter({ hasText: name })).toContainText("The arbitration settled");
    await risk.ctx.close();
  } finally {
    for (const undo of restore.reverse()) await undo();
  }
});
