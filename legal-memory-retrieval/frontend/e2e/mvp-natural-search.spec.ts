import { expect, test } from "./mvp-fixtures";

/**
 * Plan 32 phase 4: plain words in the Documents search box become filters. The page says it read them that way
 * ("Read as"), each reading is a chip the person can take away, and the list is the same one the typed operator gives.
 * Read-only: nothing is created.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Listing = { total: number; items: { document_type?: string }[]; search?: { filters: { operator: string; value: string }[]; interpreted?: { applied: { operator: string; because: string }[] } } };

test("plain words in the documents search become filters the person can remove", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const partner = users.find((u) => u.roles.includes("partner"))!;
  const headers = { "X-Member-Id": partner.member_id };
  const all = (await (await request.get("/api/documents?limit=50", { headers })).json()) as Listing;
  const type = all.items.map((d) => d.document_type).find((t) => t && !/\s/.test(t))!;
  const words = `${type.toLowerCase()}s`;

  // The server's own reading of those words equals the typed operator.
  const natural = (await (await request.get(`/api/documents?limit=1&natural=true&q=${encodeURIComponent(words)}`, { headers })).json()) as Listing;
  const typed = (await (await request.get(`/api/documents?limit=1&q=${encodeURIComponent(`type:${type}`)}`, { headers })).json()) as Listing;
  expect(natural.total).toBe(typed.total);
  expect(natural.search?.interpreted?.applied[0]).toMatchObject({ operator: "type" });
  expect(natural.search?.interpreted?.applied[0].because).toBeTruthy();

  await page.setExtraHTTPHeaders({ "X-Member-Id": partner.member_id });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
  await page.goto("/ui/documents");
  await page.getByTestId("documents-search").fill(words);
  const readout = page.getByTestId("search-readout");
  await expect(readout.getByTestId("search-understood")).toBeVisible();
  await expect(readout.getByTestId("search-filter")).toContainText(type);

  // Taking the reading away puts the full list back.
  await readout.getByTestId("search-filter-remove").click();
  await expect(page.getByTestId("search-readout")).toHaveCount(0);
  await expect(page.getByTestId("documents-search")).not.toHaveValue(new RegExp("type:"));
});

test("words that name nothing the firm has are searched as words, with no chips", async ({ page, request }) => {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const partner = users.find((u) => u.roles.includes("partner"))!;
  await page.setExtraHTTPHeaders({ "X-Member-Id": partner.member_id });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
  await page.goto("/ui/documents");
  await page.getByTestId("documents-search").fill("zzzz unlikely wording");
  await expect(page.getByTestId("search-readout")).toHaveCount(0);
});
