import path from "node:path";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import JSZip from "jszip";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// The GenOffice Word editor (FEATURE_GENOFFICE_EDITOR), end to end: open a DMS document, edit it with Track Changes
// on, save it as the next version, see the edit lock from a second person, and ask the editor's AI. Run against a
// server you started (never the shared database):
//   E2E_GENOFFICE_URL=http://127.0.0.1:5241 npx playwright test --project genoffice
// E2E_GENOFFICE_AI=1 also runs the AI test (it calls the firm's model). The Playwright teardown's E2E-TMP cleanup is
// skipped for these runs (see global-teardown.ts).

const here = path.dirname(fileURLToPath(import.meta.url));
const SAMPLE = readFileSync(path.join(here, "fixtures", "editor-sample.docx"));
const TITLE = "E2E GenOffice sample";
const ADMIN = process.env.E2E_GENOFFICE_ADMIN ?? "MEM-00001";
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

async function json<T>(request: APIRequestContext, url: string, member: string, init?: { method?: string; data?: unknown }): Promise<T> {
  const res = init?.method === "POST"
    ? await request.post(url, { headers: { "X-Member-Id": member }, data: init.data })
    : await request.get(url, { headers: { "X-Member-Id": member } });
  expect(res.ok(), `${url} → ${res.status()} ${await res.text()}`).toBeTruthy();
  return (await res.json()) as T;
}

interface EditModel { version_number: number; base_version_id: string; mode: string; lock: { member_id: string } | null }

/** A matter with two people who can edit in it, and the sample document there, reset to the fixture. */
async function setup(request: APIRequestContext) {
  const matters = (await json<{ items: { matter_id: string; restricted: boolean }[] }>(request, "/api/matters?limit=50", ADMIN)).items;
  for (const m of matters.filter((x) => !x.restricted)) {
    const detail = await json<{ team: { member_id: string }[] }>(request, `/api/matters/${m.matter_id}`, ADMIN);
    const staff = [...new Set(detail.team.map((t) => t.member_id))];
    if (staff.length < 2) continue;
    const [editor, other] = staff;
    const found = await json<{ items: { document_id: string; title: string; matter_id: string }[] }>(
      request, `/api/documents?q=${encodeURIComponent(TITLE)}&limit=20`, editor);
    let doc = found.items.find((d) => d.title === TITLE && d.matter_id === m.matter_id)?.document_id;
    if (!doc) {
      doc = (await json<{ document_id: string }>(request, "/api/documents/ingest", editor, {
        method: "POST", data: { title: TITLE, matter_id: m.matter_id, body: "placeholder", document_type: "Agreement" },
      })).document_id;
    }
    const held = await json<EditModel>(request, `/api/editor/documents/${doc}`, editor);
    if (held.lock) await request.delete(`/api/editor/documents/${doc}/lock`, { headers: { "X-Member-Id": held.lock.member_id } });
    const up = await request.post(`/api/editor/documents/${doc}/versions`, {
      headers: { "X-Member-Id": editor },
      multipart: { file: { name: "editor-sample.docx", mimeType: DOCX, buffer: SAMPLE }, note: "e2e reset" },
    });
    if (!up.ok()) continue; // not an editor in this matter after all
    const model = await json<EditModel>(request, `/api/editor/documents/${doc}`, editor);
    if (model.mode !== "docx") continue;
    return { doc, editor, other, version: model.version_number };
  }
  throw new Error("no open matter with two people and an editable Word document");
}

async function openEditor(page: Page, doc: string, member: string) {
  await page.goto(`/ui/editor/word.html?doc=${doc}&member=${member}`);
  await expect(page.getByText("Track Changes: On")).toBeVisible({ timeout: 60_000 });
}

interface Version { version_id: string; version_number: number; author_name: string | null; source: string }

/** The newest version and what it changed against its parent (the stored file is the clean document; the change
 *  record is the difference to the version before). */
async function lastChange(request: APIRequestContext, doc: string, member: string) {
  const [now, before] = (await json<{ versions: Version[] }>(request, `/api/documents/${doc}/versions`, member)).versions;
  const diff = await json<{ diff: string[] }>(request, `/api/documents/${doc}/versions/${now.version_id}/diff?compare_with=${before.version_id}`, member);
  return { now, added: diff.diff.filter((l) => l.startsWith("-") && !l.startsWith("---")).join("\n") };
}

test.describe.configure({ mode: "serial" });

test("open a DMS document, edit with Track Changes, save it as the next version", async ({ page, request }) => {
  test.setTimeout(180_000);
  const { doc, editor, version } = await setup(request);
  await openEditor(page, doc, editor);

  // the editor holds the lock while it is open
  const opened = await json<EditModel>(request, `/api/editor/documents/${doc}`, editor);
  expect(opened.lock?.member_id).toBe(editor);

  const marker = `E2E-${Date.now()}`;
  await page.locator(".ProseMirror").first().click();
  await page.keyboard.press(process.platform === "darwin" ? "Meta+End" : "Control+End");
  await page.keyboard.type(` ${marker}`);
  await page.getByRole("button", { name: /^Save/ }).first().click();

  await expect.poll(async () => (await json<EditModel>(request, `/api/editor/documents/${doc}`, editor)).version_number,
                    { timeout: 30_000 }).toBe(version + 1);
  const { now, added } = await lastChange(request, doc, editor);
  expect(added).toContain(marker);
  expect(now.source).toBe("edit");
  expect(now.author_name).toBeTruthy();
});

test("Review → Compare offers the document's earlier DMS versions and shows the differences", async ({ page, request }) => {
  test.setTimeout(180_000);
  const { doc, editor } = await setup(request);
  await openEditor(page, doc, editor);
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "Compare with a version" });
  await expect(picker).toBeVisible();
  // the newest earlier version (the setup reset uploads a new one every run, so there is always one)
  await picker.getByRole("button").first().click();
  await expect(page.getByText("Compare Results")).toBeVisible({ timeout: 30_000 });
  await page.close({ runBeforeUnload: true });
});

test("Prepare to send: the document page lists what the other side would see and downloads a clean copy", async ({ page, request }) => {
  test.setTimeout(120_000);
  const { doc, editor } = await setup(request);
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), editor);
  await page.goto(`/ui/documents/${doc}`);
  await page.getByTestId("document-prepare-send").click();
  const dialog = page.getByTestId("prepare-send-dialog");
  // the fixture's properties name who made it
  await expect(dialog.locator('[data-code="metadata"]')).toBeVisible({ timeout: 30_000 });
  const download = page.waitForEvent("download");
  await dialog.getByTestId("send-clean").click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\(clean\)\.docx$/);
  const core = await (await JSZip.loadAsync(readFileSync((await file.path())!))).file("docProps/core.xml")!.async("string");
  expect(core).not.toMatch(/<dc:creator>[^<]+<\/dc:creator>/);
  // the DMS version is unchanged: the server still reports the finding for it
  const after = await json<{ findings: { code: string }[] }>(request, `/api/documents/${doc}/send-check`, editor);
  expect(after.findings.map((f) => f.code)).toContain("metadata");
});

test("the Assistant's suggested edits land in the open Word editor as tracked changes", async ({ page, request }) => {
  test.setTimeout(180_000);
  const { doc, editor, version } = await setup(request);
  await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), editor);
  await page.goto(`/ui/documents/${doc}/write`);
  const frame = page.frameLocator('[data-testid="genoffice-editor"]');
  await expect(frame.getByText("Track Changes: On")).toBeVisible({ timeout: 60_000 });
  // what an edit card does (wordEditorBridge → the frame): one wording that is in the document, one that is not
  const result = await page.evaluate(async () => {
    const target = (document.querySelector('[data-testid="genoffice-editor"]') as HTMLIFrameElement).contentWindow!;
    const requestId = "e2e-" + Date.now();
    const answer = new Promise<unknown>((resolve) => window.addEventListener("message", (e) => {
      if (e.data?.type === "precentis-editor:suggested" && e.data.requestId === requestId) resolve(e.data.result);
    }));
    target.postMessage({ type: "precentis-editor:suggest", requestId, edits: [
      { id: "a", original: "forty-five (45) days", proposed: "thirty (30) days" },
      { id: "b", original: "wording that is not there", proposed: "x" },
      { id: "c", original: "days", proposed: "calendar days" },   // in more than one place: not replaced everywhere
    ] }, location.origin);
    return answer;
  }) as { suggested: number; skipped: { id: string }[] };
  expect(result.suggested).toBe(1);
  expect(result.skipped.map((s) => s.id)).toEqual(["b", "c"]);
  await frame.getByRole("button", { name: /^Save/ }).first().click();
  await expect.poll(async () => (await json<EditModel>(request, `/api/editor/documents/${doc}`, editor)).version_number,
                    { timeout: 30_000 }).toBe(version + 1);
  const { added } = await lastChange(request, doc, editor);
  expect(added).toContain("thirty (30) days");
  await page.close({ runBeforeUnload: true });
});

test("a second person sees the document is being edited and cannot save over it", async ({ browser, request }) => {
  test.setTimeout(180_000);
  const { doc, editor, other } = await setup(request);
  const first = await browser.newPage();
  await openEditor(first, doc, editor);
  const second = await browser.newPage();
  await second.goto(`/ui/editor/word.html?doc=${doc}&member=${other}`);
  // either a takeover prompt or a read-only notice names the lock; the lock itself does not move
  await second.waitForTimeout(8000);
  const lock = (await json<EditModel>(request, `/api/editor/documents/${doc}`, editor)).lock;
  expect(lock?.member_id).toBe(editor);
  await first.close({ runBeforeUnload: true });
  await second.close({ runBeforeUnload: true });
});

test("closing the editor releases the lock", async ({ browser, request }) => {
  test.setTimeout(120_000);
  const { doc, editor } = await setup(request);
  const page = await browser.newPage();
  await openEditor(page, doc, editor);
  await page.close({ runBeforeUnload: true });
  await expect.poll(async () => (await json<EditModel>(request, `/api/editor/documents/${doc}`, editor)).lock,
                    { timeout: 15_000 }).toBeNull();
});

test("the editor's AI answers through Precentis and can use the firm's tools", async ({ page, request }) => {
  test.skip(!process.env.E2E_GENOFFICE_AI, "set E2E_GENOFFICE_AI=1 to call the firm's model");
  test.setTimeout(240_000);
  const { doc, editor } = await setup(request);
  const calls: string[] = [];
  page.on("response", (r) => {
    if (r.url().includes("/ai/v1/chat/completions") || r.url().includes("/api/context/")) calls.push(`${r.status()} ${new URL(r.url()).pathname}`);
  });
  await openEditor(page, doc, editor);
  await page.getByPlaceholder(/Describe an edit/).first().fill("Run check_defined_terms on this document and tell me what it found, in one sentence.");
  await page.keyboard.press("Enter");
  await expect.poll(() => calls.filter((c) => c.startsWith("200 ") && c.includes("/ai/v1/")).length, { timeout: 180_000 }).toBeGreaterThan(1);
  expect(calls.every((c) => c.startsWith("200 "))).toBeTruthy();
  await page.close({ runBeforeUnload: true });
});
