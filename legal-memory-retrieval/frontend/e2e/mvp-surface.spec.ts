import { expect, test, type Page } from "@playwright/test";

/**
 * Plan 21: the MVP build shows the DMS and Ask the Firm only, and firm administrators
 * manage settings and pick-lists in the app. These run against a server started with the
 * MVP defaults (no FEATURE_* overrides); skip themselves when the Assistant is switched on.
 */

async function as(page: Page, memberId: string) {
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), memberId);
}

async function settingsManager(page: Page): Promise<string> {
  const users = (await (await page.request.get("/api/admin/users")).json()) as {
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
  await expect(page.getByTestId("home-assistant")).toHaveCount(0);
  await expect(page.getByTestId("home-ask")).toBeVisible();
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
    await row.locator("input").fill("Project");
    await row.locator("input").blur();
    await expect.poll(async () => (await (await page.request.get("/api/settings/values", { headers })).json())["captions.matter"]).toBe("Project");
    await expect(row.getByRole("button", { name: "Reset" })).toBeVisible();
    await row.getByRole("button", { name: "Reset" }).click();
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
