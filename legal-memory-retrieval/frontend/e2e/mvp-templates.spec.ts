import { expect, test, type APIRequestContext } from "./mvp-fixtures";

/** Plan 21 S6: a new matter gets its folders from the template for its type; more can be added later; Admin edits templates. */

type User = { member_id: string; roles: string[]; active: boolean };

async function people(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"));
  const partner = users.find((u) => u.roles.includes("partner"));
  if (!admin || !partner) throw new Error("the seeded firm needs a firm administrator and a partner");
  return { admin: admin.member_id, partner: partner.member_id };
}

test("a matter opened as Litigation gets the litigation folders, and optional ones can be added later", async ({ page, request }) => {
  const { partner } = await people(request);
  const templates = ((await (await request.get("/api/matter-templates", { headers: { "X-Member-Id": partner } })).json()) as {
    items: { template_id: string; name: string }[];
  }).items;
  const litigation = templates.find((item) => item.name === "Litigation")!;
  expect(litigation, "the firm should seed a Litigation template").toBeDefined();
  const title = `E2E-TMP template matter ${Date.now()}`;
  await page.setExtraHTTPHeaders({ "X-Member-Id": partner });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner);

  await page.goto("/ui/matters");
  await page.getByTestId("matters-new").click();
  await page.getByTestId("new-matter-title").fill(title);
  await page.getByTestId("new-matter-client").click();
  await page.getByTestId("new-matter-client-option").first().click();
  await (async () => { const el = page.getByTestId("new-matter-practice"); if ((await el.evaluate((e) => e.tagName)) === "SELECT") { await el.selectOption({ label: "Disputes" }).catch(async () => el.selectOption({ index: 1 })); } else { await el.fill("Disputes"); } })();
  await page.getByTestId("new-matter-type").fill("Litigation");
  // The template for the type is suggested without being asked for.
  await expect(page.getByTestId("new-matter-template")).toHaveValue(litigation.template_id);
  await page.getByTestId("new-matter-submit").click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  const matterId = decodeURIComponent(page.url().split("/matters/")[1].split("?")[0]);

  const state = (await (await request.get(`/api/matters/${matterId}/template`, { headers: { "X-Member-Id": partner } })).json()) as {
    template: { template_id: string } | null; optional: string[];
  };
  expect(state.template?.template_id).toBe(litigation.template_id);
  expect(state.optional).toContain("Appeal");

  // Later the matter goes on appeal: the lead adds that folder from the template.
  await page.getByTestId("matter-more").click();
  await page.getByTestId("matter-template").click();
  await expect(page.getByTestId("matter-template-dialog")).toContainText("Litigation");
  await page.getByTestId("matter-template-optional-Appeal").check();
  await page.getByTestId("matter-template-apply").click();
  await expect(page.getByTestId("matter-template-dialog")).toHaveCount(0);
  await expect.poll(async () => ((await (await request.get(`/api/matters/${matterId}/template`, { headers: { "X-Member-Id": partner } })).json()) as { optional: string[] }).optional)
    .not.toContain("Appeal");
});

test("an administrator builds a template", async ({ page, request }) => {
  const { admin } = await people(request);
  const headers = { "X-Member-Id": admin };
  const templates = ((await (await request.get("/api/matter-templates", { headers })).json()) as {
    items: { template_id: string; name: string }[];
  }).items;
  const litigation = templates.find((item) => item.name === "Litigation")!;
  expect(litigation, "the firm should seed a Litigation template").toBeDefined();
  const name = `E2E template ${Date.now()}`;
  await page.setExtraHTTPHeaders({ "X-Member-Id": admin });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin);
  let id: string | null = null;
  try {
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-templates").click();
    await expect(page.getByTestId(`template-${litigation.template_id}`)).toBeVisible();
    await page.getByTestId("template-new-name").fill(name);
    await page.getByTestId("template-create").click();
    await expect(page.getByTestId("template-name")).toHaveValue(name);

    await page.getByTestId("template-folder-add").click();
    await page.getByTestId("template-folder-1").fill("Documents/Signed");
    await page.getByTestId("template-save").click();
    await expect.poll(async () => {
      const all = ((await (await request.get("/api/matter-templates", { headers })).json()) as { items: { template_id: string; name: string; folders: { path: string }[] }[] }).items;
      const mine = all.find((t) => t.name === name);
      id = mine?.template_id ?? null;
      return mine?.folders.map((f) => f.path) ?? [];
    }).toEqual(["Documents", "Documents/Signed"]);
  } finally {
    if (id) await request.delete(`/api/matter-templates/${id}`, { headers });
  }
});
