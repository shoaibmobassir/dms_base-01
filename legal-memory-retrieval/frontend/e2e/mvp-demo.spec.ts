import { expect, test, type APIRequestContext, type Page } from "./mvp-fixtures";

/**
 * Plan 24: the screens a firm demo walks through. Expected values are read from the API at test time.
 * - A document opens on its profile, with its number, version and matter in the identity bar.
 * - A matter's Documents tab browses folders; the open folder is in the address.
 * - The search box leads to one results page for documents, email, matters, clients and people.
 * - Administration is grouped and keeps the open section in the address.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Folder = { path: string; name: string; document_count: number };
type Item = { document_id?: string; title?: string; restricted?: boolean };

async function users(request: APIRequestContext) {
  return ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
}

async function as(page: Page, member: string) {
  await page.setExtraHTTPHeaders({ "X-Member-Id": member });
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
}

/** A partner, and a matter they work on that has folders with documents in them. */
async function partnerWithFolders(request: APIRequestContext) {
  for (const u of (await users(request)).filter((x) => x.roles.length === 1 && x.roles[0] === "partner")) {
    const found = await matterWithFolders(request, u.member_id);
    if (found) return { member: u.member_id, ...found };
  }
  throw new Error("no partner has a matter with folders and documents");
}

async function matterWithFolders(request: APIRequestContext, member: string) {
  const headers = { "X-Member-Id": member };
  const matters = ((await (await request.get("/api/matters?mine=true&limit=50", { headers })).json()) as { items: { matter_id: string }[] }).items;
  for (const m of matters) {
    const listing = (await (await request.get(`/api/workspaces/matter/${m.matter_id}/items?recursive=true`, { headers })).json()) as {
      folders: Folder[];
      documents: Item[];
    };
    const folder = listing.folders.find((f) => f.document_count > 0);
    const doc = listing.documents.find((d) => !d.restricted && d.document_id);
    if (folder && doc) return { matterId: m.matter_id, folder, doc: doc as Required<Pick<Item, "document_id" | "title">> };
  }
  return null;
}

test("a document opens on its details, and the matter's documents browse by folder", async ({ page, request }) => {
  const s = await partnerWithFolders(request);
  await as(page, s.member);

  await page.goto(`/ui/documents/${s.doc.document_id}`);
  await expect(page.getByTestId("document-title")).toHaveText(s.doc.title);
  await expect(page.getByTestId("document-actions")).toBeVisible();
  await expect(page.getByTestId("document-reader-bar")).toBeVisible();
  await expect(page.getByTestId("document-info")).toBeVisible(); // Details is the panel a document opens on
  await page.getByRole("tab", { name: "History", exact: true }).click();
  await expect(page.getByTestId("document-info")).toHaveCount(0);

  await page.goto(`/ui/matters/${s.matterId}?tab=documents`);
  await expect(page.getByTestId("matter-folder-tree")).toBeVisible();
  await expect(page.getByTestId("matter-browser-row").first()).toBeVisible();
  await page.getByTestId(`folder-${s.folder.path}`).click();
  await expect(page).toHaveURL(new RegExp(`folder=${encodeURIComponent(s.folder.path).replace(/%20/g, "(%20|\\+)")}`));
  await expect(page.getByTestId("matter-browser-crumbs")).toContainText(s.folder.name);
  await expect(page.getByTestId("matter-browser-row")).toHaveCount(s.folder.document_count);
  // Back returns to every document of the matter.
  await page.goBack();
  await expect(page.getByTestId("matter-browser-crumbs")).not.toContainText(s.folder.name);
});

test("the search box leads to one results page, grouped by kind", async ({ page, request }) => {
  const s = await partnerWithFolders(request);
  await as(page, s.member);
  const word = s.doc.title.split(/[\s.\-—]+/).find((w) => w.length >= 4) ?? s.doc.title.slice(0, 4);

  await page.goto("/ui/");
  await page.getByTestId("open-command").click();
  await page.getByTestId("command-input").fill(word);
  await page.getByTestId("command-search-all").click();
  await expect(page).toHaveURL(/\/ui\/search\?q=/);
  await expect(page.getByTestId("search-page-input")).toHaveValue(word);
  await expect(page.getByTestId("search-group-document")).toBeVisible();
  await page.getByTestId("search-tab-document").click();
  await expect(page).toHaveURL(/kind=document/);
  await expect(page.getByTestId("search-result").first()).toBeVisible();
  // Handing over to the Documents list keeps the words.
  await page.getByTestId("search-open-documents").click();
  await expect(page.getByTestId("documents-search")).toHaveValue(word);
});

test("administration is grouped, and the open section survives a reload", async ({ page, request }) => {
  const admin = (await users(request)).find((u) => u.roles.includes("firm_admin"))!;
  await as(page, admin.member_id);
  await page.goto("/ui/admin");
  await page.getByTestId("admin-tab-audit").click();
  await expect(page).toHaveURL(/section=audit/);
  await expect(page.getByTestId("admin-section-header")).toContainText("Audit");
  await page.reload();
  await expect(page.getByTestId("admin-section-header")).toContainText("Audit");
  await expect(page.getByTestId("admin-tab-audit")).toHaveAttribute("aria-current", "page");
});
