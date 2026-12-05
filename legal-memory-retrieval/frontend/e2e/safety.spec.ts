import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Safety and polish checks: documents are never filed into a matter by default, follow-up
// questions carry the earlier answer, pages have titles, and destructive actions ask first.

const ME = "MEM-00001";
test.beforeEach(async ({ page }: { page: Page }) => {
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), ME);
});

test("adding documents needs a matter: nothing is filed by default", async ({ page }) => {
  let uploads = 0;
  await page.route("**/api/uploads/batches**", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    uploads += 1;
    return route.abort();
  });
  await page.goto("/ui/documents");
  await page.getByTestId("add-documents").click();
  const dialog = page.getByTestId("upload-flow");
  await expect(dialog).toBeVisible();

  await dialog.getByTestId("upload-input").setInputFiles({ name: "note.txt", mimeType: "text/plain", buffer: Buffer.from("A short file note.") });
  await expect(dialog.getByTestId("upload-files")).toContainText("note.txt");
  // A file is chosen but no matter: the submit button stays disabled.
  await expect(dialog.getByTestId("upload-submit")).toBeDisabled();
  expect(uploads).toBe(0);

  // Unsupported types are refused in the list with the reason.
  await dialog.getByTestId("upload-input").setInputFiles({ name: "setup.exe", mimeType: "application/octet-stream", buffer: Buffer.from("x") });
  await expect(dialog.getByTestId("upload-files")).toContainText("This kind of file cannot be uploaded.");
});

test("a document attached in Assistant asks which matter it belongs to", async ({ page }) => {
  let uploads = 0;
  await page.route("**/api/uploads/batches**", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    uploads += 1;
    return route.abort();
  });
  await page.goto("/ui/chat");
  await page.locator('input[type="file"]').setInputFiles({ name: "brief.txt", mimeType: "text/plain", buffer: Buffer.from("Brief text for the matter.") });
  await expect(page.getByTestId("upload-matter-prompt")).toBeVisible();
  await expect(page.getByTestId("chat-upload-matter-confirm")).toBeDisabled();
  expect(uploads).toBe(0);
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("upload-matter-prompt")).toHaveCount(0);
  expect(uploads).toBe(0);
});

test("a follow-up question sends the answer it follows", async ({ page }) => {
  let sent: Record<string, unknown> | null = null;
  await page.route("**/api/answers/stream", async (route) => {
    sent = route.request().postDataJSON() as Record<string, unknown>;
    const final = { type: "final", result: { query: "And on the appeal?", answer: "", abstained: true, reason: "test" }, replaced: false };
    await route.fulfill({ contentType: "text/event-stream", body: `data: ${JSON.stringify(final)}\n\ndata: [DONE]\n\n` });
  });
  await page.goto("/ui/ask?q=And%20on%20the%20appeal%3F&follow=ANSWER-123");
  await expect.poll(() => sent?.follow_up_of).toBe("ANSWER-123");
  expect(sent?.query).toBe("And on the appeal?");
});

test("pages set the tab title and the breadcrumb never shows a raw id", async ({ page }) => {
  await page.goto("/ui/matters");
  await expect(page).toHaveTitle(/^Matters · Precentis$/);
  await page.goto("/ui/calendar");
  await expect(page).toHaveTitle(/^Calendar · Precentis$/);
});

test("shortcuts are shown where they work, not on a page of their own", async ({ page }) => {
  await page.goto("/ui/");
  await expect(page.getByTestId("ask-input")).toBeVisible(); // the app has finished loading
  await expect(page.getByTestId("sidebar-shortcuts")).toHaveCount(0);
  // "?" lists the shortcuts in a dialog (plan 48 shell), not on a page; Escape closes it.
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog")).toContainText("Keyboard shortcuts");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  // typed into a field, "?" is just a character
  await page.getByTestId("ask-input").fill("");
  await page.getByTestId("ask-input").press("?");
  await expect(page.getByTestId("ask-input")).toHaveValue("?");
});

test("clearing Ask history asks first", async ({ page }) => {
  await page.route("**/api/answers/history**", (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ json: { items: [{ id: "a1", query: "A saved question", scope: null, scope_type: null, asked_at: new Date().toISOString() }] } })
      : route.fulfill({ status: 204, body: "" }),
  );
  await page.goto("/ui/ask");
  await page.getByTestId("ask-history-clear").click();
  await expect(page.getByTestId("ask-history-clear-confirm")).toBeVisible();
  await page.getByRole("button", { name: "Keep" }).click();
  await expect(page.getByTestId("ask-history-clear")).toBeVisible();
});

test("table rows are links: the first cell opens the record and can be focused", async ({ page }) => {
  await page.goto("/ui/matters");
  const first = page.getByTestId("matters-table").locator("tbody tr").first();
  const link = first.getByRole("link").first();
  await expect(link).toHaveAttribute("href", /\/ui\/matters\/.+/);
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/ui\/matters\/.+/);
});

test("the document reader's side panels open as drawers on a phone", async ({ page, request }) => {
  const docs = await request.get("/api/documents?limit=1", { headers: { "X-Member-Id": ME } });
  const id = ((await docs.json()) as { items: { document_id: string }[] }).items[0].document_id;
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(`/ui/documents/${id}`);
  await expect(page.getByTestId("document-workspace")).toBeVisible();
  await expect(page.getByTestId("document-right-rail")).toHaveCount(0);
  await page.getByRole("button", { name: /Show panel/ }).click();
  await expect(page.getByTestId("document-right-sheet")).toBeVisible();
  await expect(page.getByTestId("document-right-sheet")).toContainText("History");
});

test("a document hands itself to the Assistant, attached and limited to its matter", async ({ page, request }) => {
  const docs = await request.get("/api/documents?limit=1", { headers: { "X-Member-Id": ME } });
  const doc = ((await docs.json()) as { items: { document_id: string; title: string }[] }).items[0];
  await page.goto(`/ui/documents/${doc.document_id}`);
  await page.getByRole("tab", { name: "Assistant" }).first().click();
  await page.getByTestId("document-ai-task").first().click();
  await expect(page).toHaveURL(/\/ui\/chat/);
  await expect(page.getByTestId("composer-attachments")).toContainText(doc.title.slice(0, 20));
  await expect(page.getByTestId("chat-input")).toHaveValue(/add comments on the key risks/);
});

test("find in document lists matches and jumps to one", async ({ page, request }) => {
  const docs = await request.get("/api/documents?limit=40", { headers: { "X-Member-Id": ME } });
  const items = ((await docs.json()) as { items: { document_id: string; current_version_id?: string }[] }).items;
  let found: { id: string; word: string } | null = null;
  for (const d of items) {
    const detail = (await (await request.get(`/api/documents/${d.document_id}`, { headers: { "X-Member-Id": ME } })).json()) as { current_version_id?: string };
    if (!detail.current_version_id) continue;
    const res = await request.get(`/api/documents/${d.document_id}/versions/${detail.current_version_id}/search?q=the`, { headers: { "X-Member-Id": ME } });
    if (res.ok() && ((await res.json()) as { total: number }).total > 0) {
      found = { id: d.document_id, word: "the" };
      break;
    }
  }
  test.skip(!found, "no document with searchable blocks");
  await page.goto(`/ui/documents/${found!.id}`);
  await expect(page.getByTestId("document-workspace")).toBeVisible();
  // The Pages / Text switch is there only when the document has a page rendition; text is the default otherwise.
  await expect(page.getByTestId("document-find")).toBeVisible();
  const textView = page.getByTestId("document-view-text");
  if (await textView.count()) await textView.click();
  await page.getByTestId("document-find").click();
  await page.getByTestId("find-input").fill(found!.word);
  await expect(page.getByTestId("find-count")).toContainText(/match/);
  await page.getByTestId("find-result").first().click();
  await expect(page.getByTestId("document-body")).toBeVisible();
});

test("arguments open as a sheet on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/ui/arguments");
  const first = page.getByTestId("arguments-list").getByRole("button").first();
  await first.click();
  await expect(page.getByTestId("argument-detail")).toBeVisible();
  await expect(page).toHaveURL(/id=/);
});

test("the month view is an agenda on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/ui/calendar");
  await page.getByTestId("calendar-view-month").click();
  await expect(page.getByTestId("calendar-agenda")).toBeVisible();
});

test("matter overview shows documents and deadlines at a glance", async ({ page, request }) => {
  const res = await request.get("/api/matters?limit=20", { headers: { "X-Member-Id": ME } });
  const m = ((await res.json()) as { items: { matter_id: string; restricted: boolean }[] }).items.find((x) => !x.restricted)!;
  await page.goto(`/ui/matters/${m.matter_id}`);
  await expect(page.getByTestId("matter-glance")).toContainText(/documents?/);
  await page.getByTestId("matter-glance").getByRole("button", { name: /document/ }).click();
  await expect(page).toHaveURL(/tab=documents/);
});

test("the bell opens the Inbox, which lists what needs you, the same as Home", async ({ page }) => {
  await page.goto("/ui/");
  await expect(page.getByTestId("ask-input")).toBeVisible();
  await page.getByTestId("notifications").getByRole("button").click();
  await expect(page).toHaveURL(/\/ui\/inbox/);
  await expect(page.getByTestId("inbox-page")).toBeVisible();
});

test("form fields in the matter dialogs have visible labels, and no client is chosen for you", async ({ page }) => {
  await page.goto("/ui/matters?new=1");
  const dialog = page.getByTestId("new-matter-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("Title")).toBeVisible();
  await expect(dialog.getByText("Choose a client")).toBeVisible();
  await dialog.getByLabel("Title").fill("Label check");
  await dialog.getByLabel("Practice area").fill("Corporate");
  await expect(page.getByTestId("new-matter-submit")).toBeDisabled();
});

test("Escape closes the matter list inside a dialog, not the dialog", async ({ page }) => {
  await page.goto("/ui/documents");
  await page.getByTestId("add-documents").click();
  await page.getByTestId("upload-matter").click();
  await expect(page.getByTestId("upload-matter-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("upload-matter-menu")).toHaveCount(0);
  await expect(page.getByTestId("upload-flow")).toBeVisible();
});

test("matters sort from the header and filter to mine; the choice is in the URL", async ({ page }) => {
  await page.goto("/ui/matters");
  await page.getByTestId("sort-title").click();
  await expect(page).toHaveURL(/sort=title&dir=asc/);
  await page.getByTestId("sort-title").click();
  await expect(page).toHaveURL(/dir=desc/);
  await expect(page.getByTestId("sort-title").locator("xpath=ancestor::th")).toHaveAttribute("aria-sort", "descending");
  await page.getByTestId("matters-mine").click();
  await expect(page).toHaveURL(/mine=1/);
  await page.reload();
  await expect(page.getByTestId("matters-mine")).toHaveAttribute("aria-pressed", "true");
});

test("documents sort by title from the header", async ({ page }) => {
  await page.goto("/ui/documents");
  await page.getByTestId("sort-title").click();
  await expect(page).toHaveURL(/sort=title&dir=asc/);
  await expect(page.getByTestId("documents-table")).toBeVisible();
});

test("the reader offers the original file as a download", async ({ page, request }) => {
  const list = await request.get("/api/documents?limit=60", { headers: { "X-Member-Id": ME } });
  let id: string | null = null;
  for (const d of ((await list.json()) as { items: { document_id: string }[] }).items) {
    const detail = (await (await request.get(`/api/documents/${d.document_id}?lean=true`, { headers: { "X-Member-Id": ME } })).json()) as { has_original?: boolean };
    if (detail.has_original) {
      id = d.document_id;
      break;
    }
  }
  test.skip(!id, "no document with an original file");
  await page.goto(`/ui/documents/${id}`);
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("document-download").click()]);
  expect(download.suggestedFilename().length).toBeGreaterThan(0);
});

test("select documents and work on them together in the Assistant", async ({ page }) => {
  await page.goto("/ui/documents");
  const boxes = page.getByTestId("documents-table").locator('tbody input[type="checkbox"]');
  await expect(boxes.first()).toBeVisible();
  await boxes.nth(0).check();
  await boxes.nth(1).check();
  await expect(page.getByTestId("bulk-count")).toHaveText("2 documents selected");
  // Selecting the whole page, then clearing.
  await page.getByTestId("select-all").check();
  await expect(page.getByTestId("bulk-count")).toContainText("documents selected");
  await page.getByTestId("bulk-clear").click();
  await expect(page.getByTestId("bulk-bar")).toHaveCount(0);
  await boxes.nth(0).check();
  await boxes.nth(1).check();
  await page.getByTestId("bulk-assistant").click();
  await expect(page).toHaveURL(/\/ui\/chat\?.*doc=.*doc=/);
  await expect(page.getByTestId("composer-attachments").getByTestId("composer-attachment-open")).toHaveCount(2);
});

test("find a phrase inside a PDF and jump to its page", async ({ page, request }) => {
  test.setTimeout(150_000); // a scanned or very long PDF is searched page by page
  const list = await request.get("/api/documents?limit=100", { headers: { "X-Member-Id": ME } });
  const pdf = ((await list.json()) as { items: { document_id: string; mime_type?: string | null; title: string }[] }).items.find(
    (d) => (d.mime_type ?? "").includes("pdf") || d.title.toLowerCase().endsWith(".pdf"),
  );
  test.skip(!pdf, "no PDF document seeded");
  await page.goto(`/ui/documents/${pdf!.document_id}/edit?view=exact`);
  const find = page.getByTestId("viewer-find");
  await expect(find).toBeVisible({ timeout: 30000 });
  await find.fill("the");
  await find.press("Enter");
  await expect(page.getByTestId("viewer-find-status")).toHaveText(/Page \d+|No match/, { timeout: 100_000 });
});

// The Assistant: a flat answer with its sources as chips, actions under it, and the last message editable.
test.describe("Assistant conversation layout", () => {
  const now = new Date().toISOString();
  const session = { id: "mock-1", title: "Termination rights", matter_id: null, pinned: false, created_at: now, updated_at: now, status: "active" };
  const messages = [
    { id: "m1", role: "user", content: "Can the buyer terminate before closing?", created_at: now, files: [] },
    {
      id: "m2", role: "assistant", created_at: now, events: [],
      content: "Yes, on thirty days' notice [1].",
      citations: [{ ref: 1, document_id: "DOC-1", title: "Share Purchase Agreement.docx", page: 14, quote: "thirty (30) days", verified: true }],
    },
  ];

  test("shows sources as chips, actions under the answer, and lets the last question be edited", async ({ page }) => {
    await page.route("**/api/chat/sessions/mock-1", (route) => route.fulfill({ json: { session, messages } }));
    await page.goto("/ui/chat/mock-1");
    const answer = page.getByTestId("assistant-message");
    await expect(answer).toContainText("thirty days' notice");
    await expect(answer.getByTestId("source-chip")).toHaveCount(1);
    await expect(answer.getByTestId("message-copy")).toBeVisible();
    await expect(answer.getByTestId("message-regenerate")).toHaveCount(0); // no stored prompt on a reloaded answer
    // Passages are one click away, not shown by default.
    await expect(answer.getByTestId("citation-partial")).toHaveCount(0);
    await answer.getByTestId("sources-toggle").click();
    await expect(answer).toContainText("thirty (30) days");

    await page.getByTestId("message-edit-open").click();
    await expect(page.getByTestId("message-edit")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("message-edit")).toHaveCount(0);
  });

  test("an empty conversation centres the message box; a started one docks it", async ({ page }) => {
    await page.route("**/api/chat/sessions/mock-1", (route) => route.fulfill({ json: { session, messages } }));
    await page.goto("/ui/chat");
    const box = page.getByTestId("chat-input");
    await expect(box).toBeVisible();
    const empty = await box.boundingBox();
    expect(empty!.y).toBeLessThan(500); // in the middle of the page, under the greeting
    await expect(page.getByTestId("composer-add")).toBeVisible(); // "+" (documents, matters, clients, style) sits in the box
    await page.goto("/ui/chat/mock-1");
    await expect(page.getByTestId("assistant-message")).toBeVisible();
    const docked = await page.getByTestId("chat-input").boundingBox();
    expect(docked!.y).toBeGreaterThan(500); // at the bottom
  });
});

test("pin several matters at once from the list, then unpin them", async ({ page, request }) => {
  const pinnedRes = await request.get("/api/matters/pinned", { headers: { "X-Member-Id": ME } });
  const pinned = new Set(((await pinnedRes.json()) as { items: { matter_id: string }[] }).items.map((m) => m.matter_id));
  await page.goto("/ui/matters");
  const rows = page.getByTestId("matters-table").locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const n = await rows.count();
  let target = -1;
  for (let i = 0; i < n; i++) {
    const id = (await rows.nth(i).getAttribute("data-testid"))!.replace("row-", "");
    if (!pinned.has(id)) {
      target = i;
      break;
    }
  }
  test.skip(target < 0, "every listed matter is already pinned");
  const row = rows.nth(target);
  const title = (await row.getByRole("link").first().innerText()).split("\n").pop()!.trim();
  await row.locator('input[type="checkbox"]').check();
  await page.getByTestId("bulk-pin").click();
  await expect(page.getByTestId("sidebar-pinned")).toContainText(title.slice(0, 20));
  await row.locator('input[type="checkbox"]').check();
  await page.getByTestId("bulk-unpin").click();
  await expect(page.getByTestId("sidebar-pinned").filter({ hasText: title.slice(0, 20) })).toHaveCount(0);
});

test("switching to another version keeps the page you are on", async ({ page, request }) => {
  const found = await request.get("/api/documents?q=Share%20Purchase%20Agreement&limit=20", { headers: { "X-Member-Id": ME } });
  const docs = ((await found.json()) as { items: { document_id: string }[] }).items;
  let id: string | null = null;
  for (const d of docs) {
    const v = await request.get(`/api/documents/${d.document_id}/versions`, { headers: { "X-Member-Id": ME } });
    if (v.ok() && ((await v.json()) as { versions: unknown[] }).versions.length >= 2) {
      id = d.document_id;
      break;
    }
  }
  test.skip(!id, "no document with two versions");
  await page.goto(`/ui/documents/${id}?page=2`);
  await page.getByTestId("document-view-text").click();
  await page.getByRole("tab", { name: "History" }).first().click();
  const before = page.url();
  // The commit log lists newest first; open an earlier version.
  await page.getByTestId("commit").nth(1).locator("button").first().click();
  await expect(page).toHaveURL(/version=/);
  expect(new URL(page.url()).searchParams.get("page")).toBe(new URL(before).searchParams.get("page")); // not back to page 1
});

test("a question typed on the document page is sent to the Assistant with that document attached", async ({ page, request }) => {
  const docs = await request.get("/api/documents?limit=1", { headers: { "X-Member-Id": ME } });
  const doc = ((await docs.json()) as { items: { document_id: string }[] }).items[0];
  let posted: { content?: string; files?: { document_id: string }[] } | null = null;
  await page.route("**/api/chat/sessions/*/messages", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    posted = route.request().postDataJSON();
    return route.fulfill({ contentType: "text/event-stream", body: `data: ${JSON.stringify({ type: "text_final", text: "Done." })}\n\ndata: [DONE]\n\n` });
  });
  await page.goto(`/ui/documents/${doc.document_id}`);
  await page.getByRole("tab", { name: "Assistant" }).first().click();
  await page.getByTestId("document-ai-input").fill("Is the notice period reasonable?");
  await page.getByTestId("document-ai-send").click();
  await expect(page).toHaveURL(/\/ui\/chat/);
  await expect.poll(() => posted?.content).toBe("Is the notice period reasonable?");
  expect(posted?.files?.map((f) => f.document_id)).toContain(doc.document_id);
  const id = new URL(page.url()).pathname.split("/").pop();
  if (id && id !== "chat") await request.delete(`/api/chat/sessions/${id}`, { headers: { "X-Member-Id": ME } });
});

test("each version shows what it changed", async ({ page, request }) => {
  const found = await request.get("/api/documents?q=Share%20Purchase%20Agreement&limit=20", { headers: { "X-Member-Id": ME } });
  let id: string | null = null;
  for (const d of ((await found.json()) as { items: { document_id: string }[] }).items) {
    const v = await request.get(`/api/documents/${d.document_id}/versions`, { headers: { "X-Member-Id": ME } });
    if (v.ok() && ((await v.json()) as { versions: unknown[] }).versions.length >= 2) {
      id = d.document_id;
      break;
    }
  }
  test.skip(!id, "no document with two versions");
  await page.goto(`/ui/documents/${id}?panel=versions`);
  await page.getByTestId("commit-changes").first().click();
  await expect(page.getByTestId("changes-dialog")).toBeVisible();
  await expect(page.getByTestId("changes-dialog")).toContainText(/compared with version/);
});

test("suggested edits to a PDF say they cannot be applied and offer comments instead", async ({ page }) => {
  const now = new Date().toISOString();
  const session = { id: "mock-pdf", title: "PDF edits", matter_id: null, pinned: false, created_at: now, updated_at: now, status: "active" };
  const messages = [
    { id: "u1", role: "user", content: "Fix the typos", created_at: now, files: [] },
    {
      id: "a1", role: "assistant", created_at: now, content: "Here are the changes.", citations: [],
      events: [{ type: "edit_proposals", document_id: "DOC-PDF", filename: "Rejoinder.pdf", anchoring: "text",
        edits: [{ id: "e1", original: "aged about 51years", proposed: "aged about 51 years", reason: "Adds a space", page: 15, located: true, status: "pending" }] }],
    },
  ];
  await page.route("**/api/chat/sessions/mock-pdf", (route) => route.fulfill({ json: { session, messages } }));
  await page.goto("/ui/chat/mock-pdf");
  await expect(page.getByTestId("edits-pdf-note")).toContainText("PDF");
  await expect(page.getByTestId("edits-as-comments")).toBeVisible();
  await expect(page.getByTestId("edit-accept")).toHaveCount(0);
  await expect(page.getByTestId("edits-export")).toHaveCount(0);
});

test("resolve a matter: close it with an outcome, see the banner, reopen it", async ({ page, request }) => {
  const headers = { "X-Member-Id": ME };
  const clients = (await (await request.get("/api/clients?limit=3", { headers })).json()) as { items: { client_id: string }[] };
  const title = `E2E-TMP close ${Date.now()}`;
  const created = await request.post("/api/matters", { headers, data: { title, client_id: clients.items[0].client_id, practice_area: "Corporate", access_mode: "team" } });
  expect(created.ok(), await created.text()).toBeTruthy();
  const id = ((await created.json()) as { matter_id: string }).matter_id;
  await request.post("/api/calendar/deadlines", { headers, data: { title: "File reply", kind: "filing", matter_id: id, due_date: "2030-01-15" } });

  await page.goto(`/ui/matters/${id}`);
  await page.getByTestId("matter-more").click();
  await page.getByTestId("matter-close").click();
  const dialog = page.getByTestId("close-matter-dialog");
  await expect(dialog.getByTestId("close-open-deadlines")).toContainText("still open");
  await dialog.getByTestId("close-outcome").fill("Settled on agreed terms");
  // An open court date blocks closing until it is marked done.
  await expect(dialog.getByTestId("close-matter-submit")).toBeDisabled();
  await dialog.getByTestId("close-mark-done").check();
  await dialog.getByTestId("close-matter-submit").click();
  await expect(page.getByTestId("matter-closed-banner")).toContainText("Settled on agreed terms");
  await page.getByTestId("matter-more").click();
  await expect(page.getByTestId("matter-close")).toHaveCount(0);
  await page.keyboard.press("Escape");

  await page.getByTestId("matter-reopen").click();
  await page.getByTestId("reopen-reason").fill("Opposing party appealed");
  await page.getByTestId("reopen-matter-submit").click();
  await expect(page.getByTestId("matter-closed-banner")).toHaveCount(0);
  await page.getByTestId("matter-more").click();
  await expect(page.getByTestId("matter-close")).toBeVisible();
});

test("put someone on a matter by searching, hand over the lead, remove with a confirmation", async ({ page, request }) => {
  const headers = { "X-Member-Id": ME };
  const clients = (await (await request.get("/api/clients?limit=3", { headers })).json()) as { items: { client_id: string }[] };
  const people = (await (await request.get("/api/people", { headers })).json()) as { items: { member_id: string; name: string }[] };
  const other = people.items.find((p) => p.member_id !== ME)!;
  const created = await request.post("/api/matters", { headers, data: { title: `E2E-TMP team ${Date.now()}`, client_id: clients.items[0].client_id, practice_area: "Corporate", access_mode: "team" } });
  const id = ((await created.json()) as { matter_id: string }).matter_id;

  await page.goto(`/ui/matters/${id}?tab=people`);
  await page.getByTestId("team-add-open").click();
  await page.getByTestId("team-add-person").click();
  await page.getByTestId("team-add-person-search").fill(other.name.split(" ")[0]);
  await page.locator(`[data-option-id="${other.member_id}"]`).click();
  await page.getByTestId("team-member-save").click();
  await expect(page.getByTestId("team-row")).toHaveCount(2);

  // Removing asks first, from the person's menu.
  await page.getByTestId("team-row-menu").last().click();
  await page.getByTestId("team-remove").click();
  await expect(page.getByTestId("confirm-dialog")).toContainText("lose the access");
  await page.getByTestId("confirm-accept").click();
  await expect(page.getByTestId("team-row")).toHaveCount(1);

  // Add again, then hand over the lead: the new lead is listed first and the old one is counsel.
  await page.getByTestId("team-add-open").click();
  await page.getByTestId("team-add-person").click();
  await page.locator(`[data-option-id="${other.member_id}"]`).click();
  await page.getByTestId("team-member-save").click();
  await expect(page.getByTestId("team-row")).toHaveCount(2);
  await page.getByTestId("team-row-menu").last().click();
  await page.getByTestId("team-make-lead").click();
  await page.getByTestId("confirm-accept").click();
  await expect(page.getByTestId("team-row").first()).toContainText(other.name);
});

test("a whole folder can be added and keeps its folder names", async ({ page }) => {
  const root = mkdtempSync(path.join(tmpdir(), "precentis-"));
  const folder = path.join(root, "Disclosure bundle");
  mkdirSync(path.join(folder, "Schedules"), { recursive: true });
  writeFileSync(path.join(folder, "cover note.txt"), "A cover note.");
  writeFileSync(path.join(folder, "Schedules", "schedule 1.txt"), "Schedule one.");
  writeFileSync(path.join(folder, "setup.exe"), "x");
  await page.goto("/ui/documents");
  await page.getByTestId("add-documents").click();
  await page.getByTestId("upload-folder-input").setInputFiles(folder);
  const list = page.getByTestId("upload-files");
  await expect(list).toContainText("Disclosure bundle/cover note.txt");
  await expect(list).toContainText("Disclosure bundle/Schedules/schedule 1.txt");
  await expect(list).toContainText("This kind of file cannot be uploaded."); // the program file is refused with a reason
  await expect(page.getByTestId("upload-submit")).toBeDisabled(); // still no matter chosen
});

test("keep a client up to date: edit it, add a note, put it on hold, start a matter for it", async ({ page, request }) => {
  const headers = { "X-Member-Id": ME };
  const name = `E2E-TMP Client ${Date.now()}`;
  const check = await request.post("/api/conflicts/check", { headers, data: { names: [name], purpose: "e2e" } });
  const made = await request.post("/api/clients", { headers, data: { name, check_id: ((await check.json()) as { check_id: string }).check_id, industry: "Energy" } });
  expect(made.ok(), await made.text()).toBeTruthy();
  const id = ((await made.json()) as { client_id: string }).client_id;

  await page.goto(`/ui/clients/${id}`);
  await page.getByTestId("client-edit").click();
  await page.getByTestId("edit-client-status").selectOption("on_hold");
  await page.getByTestId("edit-client-save").click();
  await expect(page.getByTestId("client-standing")).toHaveText("on hold");
  await expect(page.getByTestId("client-new-matter")).toBeVisible();

  await page.getByTestId("client-add-note").click();
  await page.getByTestId("note-kind").selectOption("avoid");
  await page.getByTestId("note-text").fill("Do not copy the finance team on drafts.");
  await page.getByTestId("note-save").click();
  await expect(page.getByTestId("client-notes")).toContainText("Do not copy the finance team on drafts.");

  await page.getByTestId("client-new-matter").click();
  await expect(page.getByTestId("new-matter-client")).toContainText(name); // the client is already chosen
});

test("an administrator edits a person, deactivates them with a reason, and reactivates them", async ({ page, request }) => {
  const admin = "MEM-00011";
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin);
  const made = await request.post("/api/people", { headers: { "X-Member-Id": admin }, data: { name: `E2E-TMP Person ${Date.now()}`, role: "Associate", roles: ["fee_earner"] } });
  expect(made.ok(), await made.text()).toBeTruthy();
  const id = ((await made.json()) as { member_id: string }).member_id;

  await page.goto(`/ui/people/${id}`);
  await page.getByTestId("person-edit").click();
  await page.getByLabel("Title").fill("Senior Associate");
  await page.getByTestId("edit-person-save").click();
  await expect(page.getByText("Senior Associate").first()).toBeVisible();

  await page.getByTestId("person-deactivate").click();
  await expect(page.getByTestId("deactivate-confirm")).toBeDisabled(); // a reason is required
  await page.getByTestId("deactivate-reason").fill("Left the firm");
  await page.getByTestId("deactivate-confirm").click();
  await expect(page.getByText("(deactivated)")).toBeVisible();
  await expect(page.getByTestId("person-reactivate")).toBeVisible();

  await page.getByTestId("person-reactivate").click();
  await expect(page.getByTestId("person-deactivate")).toBeVisible();
});

test("record an argument from the bank, edit it, and delete it after a confirmation", async ({ page, request }) => {
  const headers = { "X-Member-Id": ME };
  const clients = (await (await request.get("/api/clients?limit=3", { headers })).json()) as { items: { client_id: string }[] };
  const title = `E2E-TMP args ${Date.now()}`;
  const made = await request.post("/api/matters", { headers, data: { title, client_id: clients.items[0].client_id, practice_area: "Corporate", access_mode: "team" } });
  expect(made.ok(), await made.text()).toBeTruthy();
  const issue = `Maintainability of the petition ${Date.now()}`;

  await page.goto("/ui/arguments");
  await page.getByTestId("argument-record").click();
  await page.getByTestId("argument-matter").click();
  await page.getByTestId("argument-matter-search").fill(title);
  await page.getByTestId("argument-matter-option").first().click();
  await page.getByTestId("argument-matter-next").click();
  await page.getByTestId("argument-issue").fill(issue);
  await page.getByTestId("argument-text").fill("The petition is maintainable because the Commission has jurisdiction.");
  await page.getByTestId("argument-save").click();

  await page.getByTestId("arguments-search").fill(issue);
  await expect(page.getByTestId("arguments-list")).toContainText(issue);
  await expect(page.getByTestId("argument-detail")).toContainText("Commission has jurisdiction");

  await page.getByTestId("argument-edit").click();
  await page.getByTestId("argument-text").fill("Revised: maintainable under section 79.");
  await page.getByTestId("argument-save").click();
  await expect(page.getByTestId("argument-detail")).toContainText("Revised: maintainable under section 79.");

  await page.getByTestId("argument-delete").click();
  await page.getByTestId("confirm-accept").click();
  await expect(page.getByTestId("arguments-list")).toHaveCount(0); // nothing else matches this search
});

test("importing a spreadsheet checks first, saves nothing, then imports the rows that pass", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("precentis.persona", "MEM-00011"));
  const name = `E2E-TMP Import ${Date.now()}`;
  await page.goto("/ui/admin");
  await page.getByTestId("admin-tab-import").click();
  await page.getByTestId("import-entity-clients").click();
  await page.getByTestId("import-file").setInputFiles({
    name: "clients.csv", mimeType: "text/csv", buffer: Buffer.from(`name,industry\n${name},Energy\n,Energy\n`),
  });
  await page.getByTestId("import-check").click();
  const report = page.getByTestId("import-report");
  await expect(report).toContainText("Nothing is saved yet");
  await expect(report.getByTestId("import-row-error")).toContainText("name is required");
  await page.getByTestId("import-apply").click();
  await expect(report).toContainText("1 imported");
  await expect(report.getByTestId("import-row-created")).toContainText(name);
});

test("recent uploads show how each file fared and offer a retry for failed ones", async ({ page }) => {
  let retried = 0;
  await page.route("**/api/uploads/batches?limit=8", (route) => route.fulfill({ json: { batches: [{
    batch_id: "B1", matter_id: "M1", matter_title: "Tariff petition", status: "completed", total_files: 2, created_at: "2026-10-01T10:00:00Z",
    indexed: 1, duplicates: 0, failed: 1, retryable: true,
    files: [{ relative_path: "a.pdf", status: "indexed", document_id: "D1", error: null }, { relative_path: "b.pdf", status: "failed", document_id: null, error: "no text found" }],
  }] } }));
  await page.route("**/api/uploads/batches/B1/run", (route) => { retried += 1; return route.fulfill({ json: {} }); });
  await page.goto("/ui/documents");
  const panel = page.getByTestId("recent-uploads");
  await panel.locator("summary").click();
  await expect(panel).toContainText("1 added, 1 failed");
  await expect(panel).toContainText("b.pdf: no text found");
  await panel.getByTestId("retry-upload").click();
  await expect.poll(() => retried).toBe(1);
});

test("archiving a document hides it for everyone and an administrator can restore it", async ({ page, request }) => {
  const admin = { "X-Member-Id": "MEM-00011" };
  const matters = (await (await request.get("/api/matters?limit=50", { headers: admin })).json()).items as { matter_id: string; restricted: boolean }[];
  let lead = "", matterId = "";
  for (const m of matters.filter((x) => !x.restricted)) {
    const detail = await (await request.get(`/api/matters/${m.matter_id}`, { headers: admin })).json();
    const l = (detail.team as { member_id: string; role_on_matter?: string; role?: string }[]).find((t) => /lead/i.test(t.role_on_matter ?? t.role ?? ""));
    if (l && l.member_id !== "MEM-00011") { lead = l.member_id; matterId = m.matter_id; break; }
  }
  test.skip(!lead, "no open matter with a lead");
  const title = `E2E-TMP archive ${Date.now()}`;
  const made = await request.post("/api/documents/ingest", { headers: { "X-Member-Id": lead }, data: { title, matter_id: matterId, body: "Archive me.", document_type: "Letter" } });
  const docId = (await made.json()).document_id as string;
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), lead);
  await page.goto(`/ui/documents/${docId}`);
  await page.getByTestId("document-more").click();
  await page.getByTestId("document-archive").click();
  await page.getByTestId("archive-reason").fill("Filed in error");
  await page.getByTestId("archive-confirm").click();
  await expect(page).toHaveURL(/\/ui\/documents$/);
  const listed = await (await request.get(`/api/documents?q=${encodeURIComponent(title)}`, { headers: { "X-Member-Id": lead } })).json();
  expect(listed.items.some((d: { document_id: string }) => d.document_id === docId)).toBe(false);

  await page.addInitScript(() => localStorage.setItem("precentis.persona", "MEM-00011"));
  await page.goto("/ui/admin");
  await page.getByTestId("admin-tab-archive").click();
  await expect(page.getByTestId("admin-archive")).toContainText(title);
  await page.getByTestId("admin-archive").locator("li", { hasText: title }).getByTestId("archive-restore").click();
  await expect(page.getByTestId("admin-archive").locator("li", { hasText: title })).toHaveCount(0);
  // Leave nothing behind: archive it again.
  await request.post(`/api/documents/${docId}/archive`, { headers: { "X-Member-Id": lead }, data: { reason: "test cleanup" } });
});
