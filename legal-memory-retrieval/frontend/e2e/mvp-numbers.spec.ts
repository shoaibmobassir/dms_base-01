import { expect, test, type Page } from "./mvp-fixtures";

/** Plan 21 S3: every document shows its permanent number, and typing a number opens the document. */

type Doc = { document_id: string; doc_number: number; title: string };

async function firstMember(page: Page): Promise<string> {
  const people = (await (await page.request.get("/api/people?limit=50", {
    headers: { "X-Member-Id": process.env.E2E_DEV_MEMBER ?? "MEM-00011" },
  })).json()) as { items: { member_id: string }[] };
  return people.items[0].member_id;
}

async function someDocument(page: Page, memberId: string): Promise<Doc> {
  const list = (await (
    await page.request.get("/api/documents?limit=1&sort=number&dir=asc", { headers: { "X-Member-Id": memberId } })
  ).json()) as { items: Doc[] };
  if (!list.items.length) throw new Error("the seeded firm has no documents this member can read");
  return list.items[0];
}

test("a document shows its number, and the list has a number column", async ({ page }) => {
  const member = await firstMember(page);
  await page.setExtraHTTPHeaders({ "X-Member-Id": member });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  const doc = await someDocument(page, member);

  await page.goto(`/ui/documents/${doc.document_id}`);
  await expect(page.getByTestId("doc-number")).toContainText(`No. ${doc.doc_number}.`);

  await page.goto("/ui/documents");
  await expect(page.getByRole("columnheader", { name: "No." })).toBeVisible();
});

test("typing a document number in the command palette opens that document", async ({ page }) => {
  const member = await firstMember(page);
  await page.setExtraHTTPHeaders({ "X-Member-Id": member });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  const doc = await someDocument(page, member);

  await page.goto("/ui/");
  await page.getByTestId("open-command").click();
  await page.getByTestId("command-input").fill(String(doc.doc_number));
  await page.getByTestId("command-goto-number").click();
  await expect(page).toHaveURL(new RegExp(`/ui/documents/${doc.document_id}`));

  // A number nobody has: a plain message, no navigation.
  await page.getByTestId("open-command").click();
  await page.getByTestId("command-input").fill("999999999");
  await page.getByTestId("command-goto-number").click();
  await expect(page.getByText("No document with that number, or you cannot open it")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/ui/documents/${doc.document_id}`));
});
