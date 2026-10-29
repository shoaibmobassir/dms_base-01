import { expect, test } from "./mvp-fixtures";

/**
 * Plan 21 S11: an administrator sees what every role allows, adds a role of the firm's own, changes what
 * it allows and deletes it. The role is named "E2E …" and removed in the test itself.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Role = { role_key: string; name: string; permissions: string[]; is_system: boolean };

test("the roles screen: add a role, change what it allows, delete it", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const headers = { "X-Member-Id": admin.member_id };
  const name = `E2E Docketing ${Date.now()}`;
  const roles = async () => ((await (await request.get("/api/admin/roles", { headers })).json()) as { items: Role[] }).items;
  try {
    await page.setExtraHTTPHeaders({ "X-Member-Id": admin.member_id });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin.member_id);
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-roles").click();
    const screen = page.getByTestId("roles-admin");
    await expect(screen.getByTestId("permission-row-content.edit")).toContainText("Add and change content");
    // The shipped roles are there; Read-only lacks the one permission that lets a person change anything.
    // Read first: a plain table of what is allowed, no boxes to click until editing is asked for.
    await expect(screen.getByTestId("role-permission-read_only-content.edit")).toHaveAttribute("data-allowed", "false");
    await expect(screen.getByTestId("role-permission-partner-matters.create")).toHaveAttribute("data-allowed", "true");
    await expect(page.locator('input[type=checkbox]')).toHaveCount(0);

    await screen.getByTestId("roles-add").click();
    await page.getByTestId("role-new-name").fill(name);
    await page.getByTestId("step-confirm").click();
    await expect.poll(async () => (await roles()).some((r) => r.name === name)).toBe(true);
    const made = (await roles()).find((r) => r.name === name)!;
    expect(made.permissions).toEqual(["content.edit"]);
    expect(made.is_system).toBe(false);

    await screen.getByTestId("roles-edit").click();
    const box = screen.getByTestId(`role-permission-${made.role_key}-matters.create`);
    await expect(box).not.toBeChecked();
    await box.click(); // a draft only: nothing is saved yet
    expect((await roles()).find((r) => r.role_key === made.role_key)?.permissions).toEqual(["content.edit"]);
    await screen.getByTestId("roles-review").click();
    await expect(page.getByTestId("roles-review-list")).toContainText("Open new matters");
    await page.getByTestId("step-confirm").click();
    await expect.poll(async () => (await roles()).find((r) => r.role_key === made.role_key)?.permissions).toEqual(["content.edit", "matters.create"]);

    await screen.getByTestId("roles-edit").click();
    await screen.getByTestId(`role-delete-${made.role_key}`).click();
    await page.getByTestId("confirm-accept").click();
    await expect.poll(async () => (await roles()).some((r) => r.role_key === made.role_key)).toBe(false);
  } finally {
    for (const r of (await roles()).filter((x) => x.name === name)) await request.delete(`/api/admin/roles/${r.role_key}`, { headers });
  }
});
