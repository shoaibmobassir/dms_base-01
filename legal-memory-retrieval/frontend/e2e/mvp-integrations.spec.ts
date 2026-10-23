import { createHmac } from "node:crypto";
import { createServer, type IncomingMessage } from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test, type APIRequestContext } from "@playwright/test";

/**
 * Plan 23 pile 2: an administrator registers a webhook endpoint, tests it, and the endpoint is then told
 * when a matter opens, by a message signed with the secret the screen showed once. A small HTTP server in
 * this test stands in for the other system. Records are named E2E-TMP so the global teardown removes them.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };
type Got = { headers: IncomingMessage["headers"]; body: string };

async function setting(request: APIRequestContext, admin: string, key: string, value: unknown) {
  const headers = { "X-Member-Id": admin };
  const before = ((await (await request.get("/api/settings", { headers })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers, data: { value } });
  return async () => {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers });
  };
}

test("a webhook endpoint is added, tested, and told when a matter opens", async ({ browser, request }) => {
  test.setTimeout(120_000);
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!.member_id;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!.member_id;
  const asAdmin = { "X-Member-Id": admin };

  const got: Got[] = [];
  const receiver = createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => { got.push({ headers: req.headers, body }); res.writeHead(200).end("ok"); });
  });
  await new Promise<void>((resolve) => receiver.listen(0, "127.0.0.1", resolve));
  const url = `http://127.0.0.1:${(receiver.address() as AddressInfo).port}/hooks/e2e`;
  const name = `E2E-TMP billing ${Date.now()}`;
  const restore = await setting(request, admin, "matters.require_conflict_check", false);
  let endpointId: string | null = null;
  try {
    const ctx = await browser.newContext();
    await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin);
    const page = await ctx.newPage();
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-integrations").click();
    await page.getByTestId("webhook-new-open").click();
    await page.getByTestId("webhook-name").fill(name);
    await page.getByTestId("webhook-url").fill(url);
    await expect(page.getByTestId("webhook-event-matter")).toBeChecked();      // matters are the default
    await page.getByTestId("webhook-event-document").check();
    await page.getByTestId("webhook-create").click();

    // The secret is shown once.
    const secret = await page.getByTestId("webhook-secret-value").inputValue();
    expect(secret).toMatch(/^whsec_/);
    await page.getByRole("button", { name: "I have copied it" }).click();
    const row = page.getByTestId("webhook-endpoint").filter({ hasText: name });
    await expect(row).toContainText("matter.*, document.*");
    await expect(row).toContainText(`secret …${secret.slice(-4)}`);
    await expect(row).not.toContainText(secret);
    endpointId = ((await (await request.get("/api/integrations/webhooks", { headers: asAdmin })).json()) as {
      items: { endpoint_id: string; name: string }[];
    }).items.find((e) => e.name === name)!.endpoint_id;

    await row.getByTestId("webhook-test").click();
    await expect(page.getByText("The receiver answered 200")).toBeVisible();
    expect(JSON.parse(got[0].body).type).toBe("webhook.test");

    // A matter opens: the other system hears of it without asking, and can check the message is ours.
    const client = ((await (await request.get("/api/clients?limit=50", { headers: asAdmin })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const made = await request.post("/api/matters", {
      headers: { "X-Member-Id": partner },
      data: { title: `E2E-TMP webhook ${Date.now()}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matterId = ((await made.json()) as { matter_id: string }).matter_id;
    await expect.poll(() => got.some((g) => g.headers["x-precentis-event"] === "matter.create" && JSON.parse(g.body).matter_id === matterId),
      { timeout: 30_000 }).toBe(true);
    const message = got.find((g) => g.headers["x-precentis-event"] === "matter.create" && JSON.parse(g.body).matter_id === matterId)!;
    const [t, v1] = String(message.headers["x-precentis-signature"]).split(",").map((part) => part.split("=")[1]);
    expect(v1).toBe(createHmac("sha256", secret).update(`${t}.${message.body}`).digest("hex"));
    expect(JSON.parse(message.body).detail).toBeUndefined();       // thin by default

    // The log on the screen shows it delivered.
    await page.reload();
    await page.getByTestId("admin-tab-integrations").click();
    await page.getByTestId("webhook-endpoint").filter({ hasText: name }).getByTestId("webhook-log").click();
    await expect(page.getByTestId("webhook-delivery").filter({ hasText: "matter.create" }).first()).toContainText("Delivered (200)");

    await page.getByTestId("webhook-endpoint").filter({ hasText: name }).getByTestId("webhook-delete").click();
    await page.getByTestId("confirm-accept").click();
    await expect(page.getByTestId("webhook-endpoint").filter({ hasText: name })).toHaveCount(0);
    endpointId = null;
    await ctx.close();
  } finally {
    if (endpointId) await request.delete(`/api/integrations/webhooks/${endpointId}`, { headers: asAdmin });
    await restore();
    receiver.close();
  }
});
