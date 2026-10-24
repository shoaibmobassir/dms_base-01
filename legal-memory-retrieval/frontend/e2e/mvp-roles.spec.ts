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
    await expect(screen.getByTestId("role-permission-read_only-content.edit")).not.toBeChecked();
    await expect(screen.getByTestId("role-permission-partner-matters.create")).toBeChecked();

    await screen.getByTestId("role-new-name").fill(name);
    await screen.getByTestId("role-new-submit").click();
    await expect.poll(async () => (await roles()).some((r) => r.name === name)).toBe(true);
    const made = (await roles()).find((r) => r.name === name)!;
    expect(made.permissions).toEqual(["content.edit"]);
    expect(made.is_system).toBe(false);

    const box = screen.getByTestId(`role-permission-${made.role_key}-matters.create`);
    await expect(box).not.toBeChecked();
    await box.click(); // the box follows the server, so it ticks once the change is saved
    await expect(box).toBeChecked();
    await expect.poll(async () => (await roles()).find((r) => r.role_key === made.role_key)?.permissions).toEqual(["content.edit", "matters.create"]);

    await screen.getByTestId(`role-delete-${made.role_key}`).click();
    await expect.poll(async () => (await roles()).some((r) => r.role_key === made.role_key)).toBe(false);
  } finally {
    for (const r of (await roles()).filter((x) => x.name === name)) await request.delete(`/api/admin/roles/${r.role_key}`, { headers });
  }
});
