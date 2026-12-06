import { expect, test, type Page } from "@playwright/test";

const partner = process.env.E2E_MATTER_OPS_PARTNER ?? "MEM-00007";
const restricted = process.env.E2E_MATTER_OPS_RESTRICTED ?? "MEM-00074";
const partnerHeaders = { "X-Member-Id": partner };

async function signInAs(page: Page, member: string) {
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
}

test("intake previews the server code, and the matter keeps institutional memory in context", async ({ page, request }) => {
  const records = await request.get("/api/ops/time/pickable", { headers: partnerHeaders });
  expect(records.ok()).toBe(true);
  const { items } = await records.json();
  const matter = items.find((item: { kind: string; client_name: string; status: string }) =>
    item.kind === "matter" && item.client_name && item.status === "Open");
  expect(matter).toBeTruthy();
  const detailResponse = await request.get(`/api/matters/${encodeURIComponent(matter.matter_id)}`, { headers: partnerHeaders });
  expect(detailResponse.ok()).toBe(true);
  const { matter: detail } = await detailResponse.json();

  await signInAs(page, partner);
  await page.goto("/ui/");
  await page.getByRole("button", { name: "New matter" }).first().click();
  await page.getByTestId("intake-client").click();
  await page.getByRole("textbox", { name: "Find a client by name" }).fill(matter.client_name);
  await page.getByRole("option").filter({ hasText: matter.client_name }).first().click();
  await page.getByLabel("Matter title").fill("Proposed follow-on mandate");
  const practice = detail.practice_area || "Corporate";
  const previewResponse = page.waitForResponse((res) => res.url().includes("/api/ops/codes/preview") && res.ok());
  await page.getByLabel("Practice area").fill(practice);
  const { code } = await (await previewResponse).json();
  await expect(page.getByText(code, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check and submit" })).toBeEnabled();

  await page.goto(`/ui/matters/${encodeURIComponent(matter.matter_id)}`);
  const knowledge = page.getByTestId("matter-previous-work");
  await expect(knowledge.getByRole("heading", { name: "Previous work" })).toBeVisible();
  await knowledge.getByRole("textbox").fill("Find similar opinions");
  await knowledge.getByRole("button", { name: "Ask the Firm" }).click();
  await expect(page).toHaveURL(/scopeType=client/);
  expect(new URL(page.url()).searchParams.get("scope")).toBe(matter.client_name);
});

test("global quick time saves a real entry and shows it in the weekly timesheet", async ({ page, request }) => {
  await signInAs(page, partner);
  await page.goto("/ui/");
  await page.getByTestId("quick-record-time").click();
  const dialog = page.getByRole("dialog", { name: "Record time" });
  await dialog.getByTestId("time-matter").click();
  const records = await request.get("/api/ops/time/pickable", { headers: partnerHeaders });
  const { items } = await records.json();
  const matter = items.find((item: { kind: string; status: string }) => item.kind === "matter" && item.status === "Open");
  expect(matter).toBeTruthy();
  await dialog.getByRole("option").filter({ hasText: matter.title }).first().click();
  await dialog.getByLabel("Minutes").fill("18");
  const narrative = `Browser test entry ${Date.now()}`;
  await dialog.getByLabel("Work description").fill(narrative);
  const savedResponse = page.waitForResponse((res) => res.url().endsWith("/api/ops/time") && res.request().method() === "POST");
  await dialog.getByRole("button", { name: "Save time" }).click();
  const saved = await savedResponse;
  expect(saved.status(), await saved.text()).toBe(201);
  const { entry_id } = await saved.json();
  try {
    await expect(dialog).toBeHidden();
    await page.goto("/ui/time");
    await expect(page.getByRole("row", { name: new RegExp(narrative) })).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("group", { name: "Filter entries by work day" }).getByRole("button")).toHaveCount(7);
    const widths = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(widths[0]).toBe(widths[1]);
  } finally {
    const removed = await request.delete(`/api/ops/time/${encodeURIComponent(entry_id)}`, { headers: partnerHeaders });
    expect(removed.status()).toBe(204);
  }
});

test("invoice actions follow the server grant and a restricted user cannot use intake", async ({ browser, page, request, baseURL }) => {
  const response = await request.get("/api/ops/invoices?stage=awaiting_me", { headers: partnerHeaders });
  expect(response.ok()).toBe(true);
  const { items } = await response.json();
  expect(items.length, "Seed an invoice awaiting this partner’s review").toBeGreaterThan(0);
  const id = items[0].invoice_id;
  const detail = await request.get(`/api/ops/invoices/${encodeURIComponent(id)}`, { headers: partnerHeaders });
  const invoice = await detail.json();
  await signInAs(page, partner);
  await page.goto(`/ui/billing/invoices/${encodeURIComponent(id)}`);
  await expect(page.getByRole("heading", { name: invoice.invoice_number })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(invoice.actions.includes("approve") ? 1 : 0);
  await expect(page.getByRole("button", { name: "Record payment", exact: true })).toHaveCount(invoice.actions.includes("record_payment") ? 1 : 0);

  const context = await browser.newContext({ baseURL });
  try {
    const other = await context.newPage();
    await signInAs(other, restricted);
    await other.goto("/ui/ops/new");
    await expect(other.getByText("You don’t have permission to open matters.")).toBeVisible();
    await other.goto(`/ui/billing/invoices/${encodeURIComponent(id)}`);
    await expect(other.getByRole("alert")).toContainText("Invoice not found");
    await expect(other.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
  } finally {
    await context.close();
  }
});
