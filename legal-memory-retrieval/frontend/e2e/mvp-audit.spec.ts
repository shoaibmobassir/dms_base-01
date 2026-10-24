import { expect, test } from "./mvp-fixtures";

/**
 * Plan 21 S16: the audit trail on screen. An administrator sees the newest entries with names, narrows them to
 * what was refused, sees who did how much, and checks the trail was not altered. Read-only: nothing is created.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Log = { items: { seq: number; outcome: string; member_name: string | null }[] };

test("the audit trail can be read, narrowed and checked from Admin", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const headers = { "X-Member-Id": admin.member_id };
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  // Someone without the permission is refused, and that refusal is on the trail.
  expect((await request.get("/api/audit/log", { headers: { "X-Member-Id": partner.member_id } })).status()).toBe(403);
  const refused = (await (await request.get("/api/audit/log?outcome=denied&limit=5", { headers })).json()) as Log;

  await page.setExtraHTTPHeaders({ "X-Member-Id": admin.member_id });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin.member_id);
  await page.goto("/ui/admin");
  await page.getByTestId("admin-tab-audit").click();
  const screen = page.getByTestId("audit-admin");
  await expect(screen.getByTestId("audit-row").first()).toBeVisible();

  await screen.getByTestId("audit-outcome").selectOption("denied");
  await screen.getByTestId("audit-apply").click();
  if (refused.items.length) {
    await expect(screen.getByTestId("audit-row").first()).toContainText("(refused)");
    const shown = await screen.getByTestId("audit-row").count();
    expect(shown).toBeGreaterThan(0);
  } else {
    await expect(screen.getByText("Nothing recorded matches")).toBeVisible();
  }

  await screen.getByTestId("audit-view-usage").click();
  await expect(screen.getByTestId("audit-usage")).toBeVisible();
  await screen.getByTestId("audit-verify").click();
  await expect(page.getByText(/The trail (is intact|was altered)/)).toBeVisible();
});
