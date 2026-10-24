import { expect, test } from "./mvp-fixtures";

/**
 * Plan 21 S12: the search box on Documents and Matters reads filters as well as words, shows how it read
 * them, says what it could not use, and offers help with examples. Read-only: nothing is created.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Listing = { total: number; items: { document_type?: string; status?: string | null }[]; search: { filters: unknown[]; problems: string[] } };

test("the documents search box reads filters, shows them, and explains itself", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const partner = users.find((u) => u.roles.includes("partner"))!;
  const headers = { "X-Member-Id": partner.member_id };
  // Pick a class that exists in what this person can see, so the filter has something to find.
  const all = (await (await request.get("/api/documents?limit=50", { headers })).json()) as Listing;
  const type = all.items.map((d) => d.document_type).find((t) => t && !/\s/.test(t))!;
  const narrowed = (await (await request.get(`/api/documents?limit=50&q=${encodeURIComponent(`type:${type.toLowerCase()}`)}`, { headers })).json()) as Listing;
  expect(narrowed.total).toBeGreaterThan(0);
  expect(narrowed.total).toBeLessThanOrEqual(all.total);
  expect(narrowed.items.every((d) => (d.document_type ?? "").toLowerCase().includes(type.toLowerCase()))).toBe(true);

  await page.setExtraHTTPHeaders({ "X-Member-Id": partner.member_id });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
  await page.goto("/ui/documents");
  await page.getByTestId("documents-search").fill(`type:${type.toLowerCase()} is:purple`);
  const readout = page.getByTestId("search-readout");
  await expect(readout.getByTestId("search-filter")).toContainText(type.toLowerCase());
  await expect(readout.getByTestId("search-problem")).toContainText("is:purple");

  // Help: the operators with examples; clicking one adds it to the box.
  await page.getByTestId("search-help").click();
  await expect(page.getByTestId("search-help-panel")).toContainText("Document class");
  await page.getByTestId("search-help-status").click();
  await expect(page.getByTestId("documents-search")).toHaveValue(new RegExp("status:final$"));

  await page.goto("/ui/matters");
  await page.getByTestId("matters-search").fill("status:open");
  await expect(page.getByTestId("search-readout").getByTestId("search-filter")).toContainText("open");
});
