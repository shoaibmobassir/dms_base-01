import { expect, test, type Page } from "./mvp-fixtures";

/**
 * Plan 21: the MVP build shows the DMS and Ask the Firm only, and firm administrators
 * manage settings and pick-lists in the app. These run against a server started with the
 * MVP defaults (no FEATURE_* overrides); skip themselves when the Assistant is switched on.
 */

async function as(page: Page, memberId: string) {
  await page.setExtraHTTPHeaders({ "X-Member-Id": memberId });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), memberId);
}

async function settingsManager(page: Page): Promise<string> {
  const users = (await (await page.request.get("/api/admin/users", {
    headers: { "X-Member-Id": process.env.E2E_DEV_MEMBER ?? "MEM-00011" },
  })).json()) as {
    items: { member_id: string; roles: string[]; active: boolean }[];
  };
  const admin = users.items.find((u) => u.roles.includes("firm_admin") && u.active !== false);
  if (!admin) throw new Error("the seeded firm has no firm administrator");
  return admin.member_id;
}

test.beforeEach(async ({ page }) => {
  const info = (await (await page.request.get("/api/system/info")).json()) as { surface?: Record<string, boolean> };
  test.skip(!info.surface || info.surface.assistant, "server is not running the MVP surface");
});

test("the navigation has no Assistant, projects, library, templates or arguments", async ({ page }) => {
  await as(page, await settingsManager(page));
  await page.goto("/ui/");
  const nav = page.getByTestId("sidebar");
  await expect(nav.getByTestId("nav-matters")).toBeVisible();
  await expect(nav.getByTestId("nav-ask-the-firm")).toBeVisible();
  await expect(nav.getByTestId("nav-documents")).toBeVisible();
  for (const gone of ["nav-assistant", "nav-projects", "nav-my-library", "nav-templates", "nav-arguments"]) {
    await expect(nav.getByTestId(gone)).toHaveCount(0);
  }
  await expect(page.getByTestId("sidebar-recent")).toHaveCount(0);
  // Home's ask box offers Ask the Firm only (no Assistant mode switch) when the Assistant is off.
  await expect(page.getByTestId("ask")).toBeVisible();
  await expect(page.getByTestId("ask").getByRole("radio", { name: "Assistant" })).toHaveCount(0);
});

test("no screen in the MVP build calls a service that is switched off", async ({ page }) => {
  const member = await settingsManager(page);
  const h = { "X-Member-Id": member };
  await as(page, member);
  const get = async <T,>(path: string) => (await (await page.request.get(path, { headers: h })).json()) as T;
  const matter = (await get<{ items: { matter_id: string }[] }>("/api/matters?limit=1&status=all")).items[0];
  const doc = (await get<{ items: { document_id: string }[] }>("/api/documents?limit=1")).items[0];
  const client = (await get<{ items: { client_id: string }[] }>("/api/clients?limit=1")).items[0];
  const person = (await get<{ items: { member_id: string }[] }>("/api/people?limit=1")).items[0];

  const failed: string[] = [];
  page.on("response", (res) => {
    const url = new URL(res.url());
    // A call to a service this build does not have, or a crash. (A 404 for one record, e.g. a text file
    // with no PDF rendition, is ordinary.)
    const service = url.pathname.split("/")[2] ?? "";
    const off = ["chat", "drafting", "workflows", "word", "playbooks", "reviews", "tabular", "caselaw", "projects", "knowledge"];
    if (url.pathname.startsWith("/api/") && ((res.status() === 404 && off.includes(service)) || res.status() >= 500))
      failed.push(`${res.status()} ${url.pathname}`);
  });
  const screens = [
    "/ui/", "/ui/ask", "/ui/matters", `/ui/matters/${matter.matter_id}`, `/ui/work/matter/${matter.matter_id}`,
    "/ui/documents", `/ui/documents/${doc.document_id}`, "/ui/clients", `/ui/clients/${client.client_id}`,
    "/ui/people", `/ui/people/${person.member_id}`, "/ui/calendar", "/ui/settings", "/ui/admin",
  ];
  for (const screen of screens) {
    await page.goto(screen);
    await page.waitForTimeout(1500); // the live-updates stream keeps the network busy, so wait a fixed moment
  }
  expect(failed, "screens must only call services this build serves").toEqual([]);
});

test("Ask the Firm offers question ideas from the member's open matters", async ({ page }) => {
  const users = (await (await page.request.get("/api/admin/users", {
    headers: { "X-Member-Id": process.env.E2E_DEV_MEMBER ?? "MEM-00011" },
  })).json()) as { items: { member_id: string }[] };
  for (const u of users.items) {
    const ideas = (await (await page.request.get("/api/answers/suggestions", { headers: { "X-Member-Id": u.member_id } })).json()) as {
      suggestions: string[];
    };
    if (!ideas.suggestions.length) continue;
    await as(page, u.member_id);
    await page.goto("/ui/ask");
    await expect(page.getByText(ideas.suggestions[0])).toBeVisible();
    return;
  }
  test.skip(true, "no seeded member has an open matter");
});

test("old links to switched-off screens land somewhere useful", async ({ page }) => {
  await as(page, await settingsManager(page));
  await page.goto("/ui/chat");
  await expect(page).toHaveURL(/\/ui\/?$/);
  await page.goto("/ui/projects");
  await expect(page).toHaveURL(/\/ui\/?$/);
  await page.goto("/ui/work/library/me");
  await expect(page).toHaveURL(/\/ui\/matters$/);
});

test("a firm administrator changes a setting and edits a pick-list", async ({ page }) => {
  const admin = await settingsManager(page);
  const headers = { "X-Member-Id": admin };
  await as(page, admin);
  const listKey = `e2e_${Date.now()}`;
  try {
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-settings").click();
    const row = page.getByTestId("setting-captions.matter");
    // Read first; editing is asked for, then reviewed, then saved.
    await expect(row.locator("input")).toHaveCount(0);
    await page.getByTestId("settings-edit").click();
    await row.locator("input").fill("Project");
    expect((await (await page.request.get("/api/settings/values", { headers })).json())["captions.matter"]).toBe("Matter"); // a draft only
    await page.getByTestId("settings-review").click();
    await expect(page.getByTestId("settings-review-list")).toContainText("Project");
    await page.getByTestId("step-confirm").click();
    await expect.poll(async () => (await (await page.request.get("/api/settings/values", { headers })).json())["captions.matter"]).toBe("Project");
    await expect(row.getByTestId("setting-captions.matter-value")).toContainText("Project");
    await page.getByTestId("settings-edit").click();
    await row.getByRole("button", { name: "Reset" }).click();
    await page.getByTestId("settings-review").click();
    await page.getByTestId("step-confirm").click();
    await expect.poll(async () => (await (await page.request.get("/api/settings/values", { headers })).json())["captions.matter"]).toBe("Matter");

    await page.getByTestId("admin-tab-lists").click();
    await expect(page.getByTestId("list-document_class")).toBeVisible();
    // The matter lifecycle is fixed: reword only.
    await page.getByTestId("list-matter_status").click();
    await expect(page.getByTestId("value-new")).toHaveCount(0);

    await page.request.post("/api/lookups", { headers, data: { list_key: listKey, name: `E2E list ${listKey}` } });
    await page.reload();
    await page.getByTestId("admin-tab-lists").click();
    await page.getByTestId(`list-${listKey}`).click();
    await page.getByTestId("value-new").fill("Term sheet");
    await page.getByTestId("value-add").click();
    await expect(page.getByTestId("value-term_sheet")).toBeVisible();
    await page.getByTestId("value-toggle-term_sheet").click();
    await expect(page.getByText("Retired (kept for old records)")).toBeVisible();
    const list = (await (await page.request.get(`/api/lookups/${listKey}`, { headers })).json()) as { values: unknown[] };
    expect(list.values).toHaveLength(0); // retired values leave the pickers
  } finally {
    await page.request.delete("/api/settings/captions.matter", { headers });
    await page.request.delete(`/api/lookups/${listKey}`, { headers });
  }
});
