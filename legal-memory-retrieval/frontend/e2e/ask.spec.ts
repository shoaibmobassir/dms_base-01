import { expect, test, type APIRequestContext } from "@playwright/test";

// Ask the Firm page. Scope wiring and rendering are checked without the language
// model (the answer payload is stubbed at the network layer); the live grounded
// answer runs only with E2E_LLM=1.

type Matter = { matter_id: string; matter_code: string; matter_number?: string | null; title: string; restricted: boolean };

/** A stubbed /api/answers/stream response: evidence, then the final answer. */
function sse(result: Record<string, unknown>, evidence: Record<string, unknown> = {}) {
  const events = [{ type: "evidence", ...evidence }, { type: "final", result, replaced: false }];
  return {
    contentType: "text/event-stream",
    body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") + "data: [DONE]\n\n",
  };
}

async function firstOpenMatter(request: APIRequestContext): Promise<Matter> {
  const res = await request.get("/api/matters?limit=50");
  expect(res.ok()).toBeTruthy();
  const items = ((await res.json()) as { items: Matter[] }).items.filter((m) => !m.restricted);
  expect(items.length).toBeGreaterThan(0);
  return items[0];
}

test("one Assistant entry holds Search and Assistant; Ask the Firm has no entry of its own", async ({ page }) => {
  await page.goto("/ui/");
  const nav = page.getByTestId("sidebar");
  await expect(nav.getByRole("link", { name: "Ask the Firm", exact: true })).toHaveCount(0);
  await nav.getByRole("link", { name: "Assistant", exact: true }).click();
  await expect(page).toHaveURL(/\/ui\/chat/);
  await expect(page.getByTestId("mode-search")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("mode-assistant").click();
  await expect(page.getByTestId("chat-starter")).toHaveCount(4);
});

test("matter page opens a search limited to that matter", async ({ page, request }) => {
  const matter = await firstOpenMatter(request);
  await page.route("**/api/chat/sessions/*/search", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: `data: ${JSON.stringify({ type: "search_result",
      result: { answer: "Stubbed answer.", status: "answered", abstained: false, provider: "azure" } })}\n\ndata: [DONE]\n\n` }),
  );
  await page.goto(`/ui/matters/${matter.matter_id}`);
  await page.getByTestId("matter-ask").click();
  await expect(page.getByTestId("mode-search")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("composer-scope")).toBeVisible();
  const created = page.waitForRequest((r) => r.url().endsWith("/api/chat/sessions") && r.method() === "POST");
  await page.getByTestId("chat-input").fill("who is working on this matter?");
  await page.getByTestId("chat-send").click();
  expect(JSON.parse((await created).postData() ?? "{}").matter_id).toBe(matter.matter_id);
  await expect(page.getByTestId("search-answer")).toContainText("Stubbed answer.");
});

test("exact title finds a live file and reopens the saved result", async ({ page, request }) => {
  const matter = await firstOpenMatter(request);
  const files = await request.get(`/api/documents?matter_id=${encodeURIComponent(matter.matter_id)}&limit=10`);
  expect(files.ok()).toBeTruthy();
  const { items } = (await files.json()) as { items: { document_id: string; title: string }[] };
  expect(items.length).toBeGreaterThan(0);
  const file = items[0]!;
  const query = `Find the document called "${file.title}"`;
  const scope = { type: "matter", value: matter.matter_number || matter.matter_code };
  const search = new URLSearchParams({ q: query, scopeType: scope.type, scope: scope.value });
  const stream = page.waitForResponse((res) => res.url().endsWith("/api/answers/stream") && res.request().method() === "POST");
  await page.goto(`/ui/ask?${search}`);
  const response = await stream;
  expect(response.ok()).toBeTruthy();
  const events = (await response.text()).split("\n").filter((line) => line.startsWith("data: {"))
    .map((line) => JSON.parse(line.slice(6)));
  const final = events.find((event) => event.type === "final")?.result;
  expect(final).toMatchObject({ reason: "exact_document", provider: "records", citations: [] });
  expect(final.panel.documents).toEqual(expect.arrayContaining([expect.objectContaining({ document_id: file.document_id })]));
  const row = page.getByTestId("ask-document").filter({ hasText: file.title }).first();
  await expect(row).toBeVisible();
  const documentPath = `/documents/${encodeURIComponent(file.document_id)}`;
  const openFile = row.getByRole("link", { name: `Open ${file.title}` });
  await expect(openFile).toHaveAttribute("href", `/ui${documentPath}`);
  const fetchedFile = page.waitForResponse((res) => new URL(res.url()).pathname === `/api${documentPath}`);
  await openFile.click();
  await expect(page).toHaveURL(new RegExp(`/ui${documentPath}(?:[?#].*)?$`));
  expect((await fetchedFile).ok()).toBeTruthy();

  expect(final.saved_id).toBeTruthy();
  await page.goto(`/ui/ask/${encodeURIComponent(final.saved_id)}`);
  await expect(page.getByTestId("ask-from-cache")).toBeVisible();
  await expect(page.getByTestId("ask-document").filter({ hasText: file.title }).first()).toBeVisible();
});

test("an unverified answer offers refinement without implying candidate support", async ({ page }) => {
  const scope = { type: "matter", value: "CORP/BLR/0901/2026" };
  const original = "What did the tribunal decide?";
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({
      status: "insufficient",
      abstained: true,
      reason: "no_evidence",
      sources: [{ document_id: "DOC-E9058749C1", title: "Unverified candidate" }],
    })),
  );
  const params = new URLSearchParams({ q: original, scope: scope.value, scopeType: scope.type });
  await page.goto(`/ui/ask?${params}`);
  await expect(page.getByTestId("ai-abstained")).toBeVisible();
  await expect(page.getByTestId("ask-documents")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Search documents" })).toHaveAttribute("href", /search\?kind=document$/);

  await page.getByRole("button", { name: "Edit question" }).click();
  const input = page.locator("#ask-edit-question").getByRole("textbox", { name: "Question" });
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(original);
  const sent = page.waitForRequest((request) => request.url().endsWith("/api/answers/stream") && request.method() === "POST");
  await input.fill("What did the final order decide?");
  await input.press("Enter");
  expect((await sent).postDataJSON()).toMatchObject({ query: "What did the final order decide?", scope });
});

test("answer renders evidence chips, people and not-found states", async ({ page }) => {
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({
        status: "answered",
        abstained: false,
        provider: "azure",
        key_finding: "The Long Stop Date is 31 March 2027 (DOC-E9058749C1).",
        answer: "The team:\n- Helena Voss — Partner, Lead (MEM-00001, MTR-2026-00901)\n- Priya Menon — Senior Associate (MTR-2026-00901)\n\nClosing is conditional (DOC-E9058749C1).",
        sources: [
          { document_id: "DOC-E9058749C1", title: "Share Purchase Agreement.docx", matter_code: "CORP/BLR/0901/2026" },
          { document_id: "DOC-06D46C4AD1", title: "Board Resolution.docx", matter_code: "CORP/BLR/0901/2026" },
        ],
        matter_cards: [{
          matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", title: "Acme Technologies — Series B Financing",
          client_name: "Acme Technologies Private Limited", opposing_party: "Northbridge Growth Fund II", status: "open",
          practice_area: "Corporate", court: null, opened_date: "2026-03-02", document_count: 12,
          facts: ["Series B round led by Northbridge.", "Closing is conditional on regulatory approval."],
          legal_issues: ["Long stop date mechanics"],
          team: [
            { member_id: "MEM-00001", name: "Helena Voss", role: "Partner", role_on_matter: "Lead" },
            { member_id: "MEM-00004", name: "Priya Menon", role: "Senior Associate", role_on_matter: "Member" },
          ],
          documents: [{ document_id: "DOC-E9058749C1", title: "Share Purchase Agreement.docx", document_type: "Agreement", doc_date: "2026-04-01" }],
          deadlines: [{ title: "Long stop date", kind: "contract", due_date: "2027-03-31", court: null, status: "open" }],
        }],
        resolved_scope: { kind: "matter", label: "CORP/BLR/0901/2026", method: "code", matter_ids: ["MTR-2026-00901"] },
    })),
  );
  await page.goto("/ui/ask?q=who%20is%20on%20it&scope=CORP%2FBLR%2F0901%2F2026&scopeType=matter");
  await expect(page.getByTestId("citation-DOC-E9058749C1").first()).toBeVisible();
  await expect(page.getByTestId("citation-MEM-00001")).toHaveAttribute("href", /\/people\/MEM-00001$/);
  await expect(page.getByTestId("citation-MTR-2026-00901")).toHaveAttribute("href", /\/matters\/MTR-2026-00901$/);
  await expect(page.getByTestId("citation-MEM-00001")).toHaveText("Helena Voss");
  // The matter is named once; its repeat after the next bullet is hidden.
  await expect(page.getByTestId("citation-MTR-2026-00901")).toHaveCount(1);
  // One question, one page: the answer, then each kind of record in its own section, every row a link.
  const docs = page.getByTestId("ask-documents");
  await expect(docs.getByTestId("ask-document").first()).toContainText("Share Purchase Agreement.docx"); // cited first
  await expect(docs.getByTestId("ask-document").first()).toContainText("Cited");
  await expect(docs).toContainText("Board Resolution.docx");
  const matter = page.getByTestId("ask-matter-summary");
  await expect(matter).toContainText("Acme Technologies — Series B Financing");
  await expect(matter).toContainText("Northbridge Growth Fund II");
  await expect(page.getByTestId("ask-open-matter")).toHaveAttribute("href", /\/matters\/MTR-2026-00901$/);
  await expect(page.getByTestId("ask-breadcrumb")).toContainText("CORP/BLR/0901/2026");
  const people = page.getByTestId("ask-people");
  await expect(people.getByTestId("ask-person").first()).toContainText("Helena Voss");
  await expect(people.getByTestId("ask-person").first()).toContainText("Lead");
  await expect(people.getByRole("link", { name: /Helena Voss/ })).toHaveAttribute("href", /\/people\/MEM-00001$/);
  await expect(page.getByTestId("ask-parties")).toContainText("Acme Technologies Private Limited");
  await expect(page.getByTestId("ask-dates")).toContainText("Long stop date");
  // No follow-up thread: a new question starts afresh.
  await expect(page.getByText("Ask a follow-up")).toHaveCount(0);
  await expect(page.getByTestId("ask-new")).toHaveAttribute("href", /\/ask$/);
  await expect(page.getByTestId("ai-provider")).not.toContainText("Assembled from retrieved passages");
  // Cited documents open in the same side panel as the Assistant.
  // Document chips read as titles, and open beside the answer without covering it.
  await expect(page.getByTestId("citation-DOC-E9058749C1").first()).toHaveText("Share Purchase Agreement");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByTestId("citation-DOC-E9058749C1").first().click();
  await expect(page.getByTestId("citation-document-panel")).toContainText("Share Purchase Agreement.docx");
  const answerBox = (await page.getByTestId("ai-answer").boundingBox())!;
  const panelBox = (await page.getByTestId("document-panel-drawer").boundingBox())!;
  expect(answerBox.x + answerBox.width).toBeLessThanOrEqual(panelBox.x + 1);
  await page.getByTestId("citation-document-panel").getByLabel("Close document").click();
  await expect(page.getByTestId("citation-document-panel")).toBeHidden();
  await docs.getByRole("button", { name: /Share Purchase Agreement/ }).click();
  await expect(page.getByTestId("citation-document-panel")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("citation-document-panel")).toBeHidden();
  await expect(docs.getByRole("link", { name: /Open Board Resolution/ })).toHaveAttribute("href", /\/documents\/DOC-06D46C4AD1$/);

  await page.unroute("**/api/answers/stream");
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({
        status: "not_found", abstained: true, reason: "no_matching_matter", provider: "azure",
        answer: "No matter in the records available to you matches. DOC-E9058749C1 does not mention it.",
        panel: {
          matters: [{ matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", title: "Unrelated matter",
            client_name: "Other", status: "open", relation: "evidence", why: "1 relevant passage" }],
          documents: [{ document_id: "DOC-E9058749C1", title: "Unrelated.docx", why: "relevant passage", cited: false }],
          people: [{ member_id: "MEM-00001", name: "Helena Voss", role: "Partner", why: "Lead on CORP/BLR/0901/2026", on_matters: [] }],
        },
    })),
  );
  await page.goto("/ui/ask?q=the%20case%20where%20acme%20challenged%20the%20bank");
  await expect(page.getByTestId("ai-not-found")).toContainText("No matter in the records");
  await expect(page.getByTestId("ai-not-found")).toContainText("DOC-E9058749C1");
  await expect(page.getByTestId("citation-DOC-E9058749C1")).toHaveCount(0);
  await expect(page.getByTestId("ask-documents")).toHaveCount(0);
  await expect(page.getByTestId("ask-people")).toHaveCount(0);
});

test("the result page lists the matter, its documents, people and related matters, each a link", async ({ page }) => {
  const panel = {
    matters: [
      { matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", title: "Acme Technologies — Series B Financing",
        client_name: "Acme Technologies Private Limited", status: "open", lead: "Helena Voss", document_count: 12,
        relation: "asked", why: "asked about; 6 relevant passages" },
      { matter_id: "MTR-1931-00025", matter_code: "PIL/HAG/0025/1931", title: "German Minority Schools",
        client_name: "Germany", status: "Closed", lead: "Helena Voss", document_count: 9,
        relation: "related", why: "precedent of CORP/BLR/0901/2026" },
    ],
    documents: [
      { document_id: "DOC-E9058749C1", title: "Share Purchase Agreement.docx", document_type: "Agreement",
        matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", page_number: 4, why: "cited in the answer", cited: true },
      { document_id: "DOC-06D46C4AD1", title: "Board Resolution.docx", document_type: "Resolution",
        matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", why: "relevant passage", cited: false },
    ],
    people: [
      { member_id: "MEM-00001", name: "Helena Voss", role: "Partner", office: "The Hague",
        on_matters: [{ matter_id: "MTR-2026-00901", matter_code: "CORP/BLR/0901/2026", role_on_matter: "Lead" }],
        why: "Lead on CORP/BLR/0901/2026" },
      { member_id: "MEM-00004", name: "Priya Menon", role: "Senior Associate", office: "Bengaluru",
        on_matters: [], why: "author of Share Purchase Agreement.docx" },
    ],
  };
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse(
      { status: "answered", abstained: false, provider: "azure", key_finding: "Closing is conditional.",
        answer: "Closing is conditional (DOC-E9058749C1).", panel },
      { panel },
    )),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ui/ask?q=what%20are%20the%20closing%20conditions%20for%20acme");
  await expect(page.getByTestId("ask-matter-summary").getByTestId("ask-matter")).toHaveAttribute("href", /\/matters\/MTR-2026-00901$/);
  await expect(page.getByTestId("ask-related")).toContainText("German Minority Schools");
  await expect(page.getByTestId("ask-related").getByRole("link", { name: /German Minority Schools/ })).toHaveAttribute("href", /\/matters\/MTR-1931-00025$/);
  await expect(page.getByTestId("ask-person").first()).toContainText("Helena Voss");
  await expect(page.getByTestId("ask-people")).toContainText("author of Share Purchase Agreement.docx");
  await expect(page.getByTestId("ask-document").first()).toContainText("Cited");
  await page.getByTestId("ask-document").first().getByRole("button").first().click();
  await expect(page.getByTestId("citation-document-panel")).toContainText("Share Purchase Agreement");
  await page.keyboard.press("Escape");
  const handoff = page.getByTestId("answer-assistant");
  await expect(handoff).toHaveAttribute("href", /\/chat\?matter=MTR-2026-00901&q=what\+are\+the\+closing\+conditions/);
});

test("recent questions come from the server and can be removed", async ({ page }) => {
  let items = [
    { id: "h1", query: "Who is on the Acme deal team?", scope: null, scope_type: null, asked_at: new Date().toISOString() },
    { id: "h2", query: "What relief was sought?", scope: "CI-OPEN-001", scope_type: "matter", asked_at: new Date().toISOString() },
  ];
  await page.route("**/api/answers/history**", (route) => {
    const req = route.request();
    if (req.method() === "DELETE") {
      const id = req.url().split("/").pop();
      items = items.filter((i) => i.id !== id);
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: { items } });
  });
  await page.goto("/ui/ask");
  const list = page.getByTestId("ask-history");
  await expect(list.getByTestId("ask-history-item")).toHaveCount(2);
  await expect(list).toContainText("CI-OPEN-001");
  await list.getByRole("button", { name: /Remove “Who is on the Acme deal team\?”/ }).click();
  await expect(list.getByTestId("ask-history-item")).toHaveCount(1);
  await page.route("**/api/answers/stream", (route) => route.fulfill(sse({ status: "answered", abstained: false, answer: "ok" })));
  await page.route("**/api/answers/saved/h2", (route) =>
    route.fulfill({
      json: {
        query: "What relief was sought?",
        answer: "ok",
        key_finding: "ok",
        abstained: false,
        saved: true,
        saved_id: "h2",
        scope: "CI-OPEN-001",
        sources: [],
        panel: { matters: [], documents: [], people: [] },
      },
    }),
  );
  await list.getByText("What relief was sought?").click();
  await expect(page).toHaveURL(/\/ui\/ask\/h2/);
  await expect(page.getByTestId("ask-from-cache")).toBeVisible();
});

test("verified answers cite exact spans and report removed statements", async ({ page }) => {
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({
        status: "answered",
        abstained: false,
        provider: "azure",
        key_finding: "The Board approved the transfer on 12 September 2026 [1].",
        answer: "The Board approved the transfer on 12 September 2026 [1]. The matter is open (MTR-2026-00901).",
        span_citations: [{
          ref: 1, document_id: "DOC-06D46C4AD1", title: "Board Resolution.docx", support: "supported",
          quotes: [
            { quote: "Passed at the meeting of the Board of Directors held on 12 September 2026", page: 1 },
            { quote: "consent of the Board be and is hereby accorded to the transfer", page: 1 },
          ],
        }],
        grounding: { checked: 3, supported: 2, partial: 0, removed: 1 },
    })),
  );
  await page.goto("/ui/ask?q=when%20was%20the%20transfer%20approved");
  await expect(page.getByTestId("span-citation-1").first()).toBeVisible();
  await expect(page.getByTestId("ai-grounding-removed")).toContainText("1 statement was removed");
  await page.getByTestId("span-citation-1").first().click();
  const panel = page.getByTestId("citation-document-panel");
  await expect(panel).toBeVisible();
  await expect(page.getByTestId("panel-quote")).toContainText("held on 12 September 2026");
  await expect(page.getByTestId("panel-quote-switcher")).toContainText("1/2");
  await page.getByTestId("panel-quote-switcher").getByLabel("Next quote").click();
  await expect(page.getByTestId("panel-quote")).toContainText("accorded to the transfer");
});

test("a mobile citation moves keyboard focus into the preview and back", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/answers/stream", (route) => route.fulfill(sse({
    status: "insufficient",
    reason: "deciding_excerpt",
    abstained: false,
    answer: "> The appeal is hereby dismissed. [1]",
    span_citations: [{
      ref: 1, document_id: "DOC-06D46C4AD1", title: "Decision.pdf", page: 9,
      quote: "The appeal is hereby dismissed.", support: "supported", verified: true,
    }],
  })));
  await page.goto("/ui/ask?q=How%20did%20the%20court%20rule");
  const citation = page.getByTestId("span-citation-1");
  await expect(page.getByTestId("ai-partial")).toContainText("Verified excerpt");
  await citation.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Document preview" });
  await expect(dialog.getByRole("button", { name: "Close document" })).toBeFocused();
  await expect(dialog.getByTestId("panel-quote")).toContainText("The appeal is hereby dismissed.");
  for (let i = 0; i < 14; i++) await page.keyboard.press("Tab");
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(citation).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("saved answer opens by id and does not POST the stream", async ({ page }) => {
  const answerId = `ask-${Date.now()}`;
  let streamPosts = 0;
  await page.route(`**/api/answers/saved/${answerId}`, (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: "Have we prepared a brief note?",
        answer: "Stored answer body.",
        key_finding: "Stored key finding.",
        abstained: false,
        provider: "azure",
        status: "answered",
        saved: true,
        saved_id: answerId,
        sources: [],
        matter_cards: [],
        panel: { matters: [], documents: [], people: [] },
      }),
    });
  });
  await page.route("**/api/answers/stream", (route) => {
    streamPosts += 1;
    return route.fulfill(sse({ answer: "Should not stream.", key_finding: "no", abstained: false, provider: "azure", sources: [] }));
  });
  await page.goto(`/ui/ask/${answerId}`);
  await expect(page.getByTestId("ai-answer")).toBeVisible();
  await expect(page.getByTestId("ask-from-cache")).toBeVisible();
  await expect(page.getByTestId("ask-question")).toContainText("Have we prepared a brief note?");
  await expect(page.getByText("Stored key finding.")).toBeVisible();
  expect(streamPosts).toBe(0);
});

test.describe("Ask the Firm with the language model", () => {
  test.skip(!process.env.E2E_LLM, "set E2E_LLM=1 to exercise the language model");

  test("a scoped question gets a grounded answer, not the extractive fallback", async ({ page, request }) => {
    test.setTimeout(150_000);
    const matter = await firstOpenMatter(request);
    await page.route("**/api/answers/stream", (route) =>
      route.continue({ postData: { ...route.request().postDataJSON(), refresh: true } }),
    );
    await page.goto(`/ui/ask?q=${encodeURIComponent("explain this")}&scope=${encodeURIComponent(matter.matter_code)}&scopeType=matter`);
    await expect(page.getByTestId("ai-answer")).toBeVisible({ timeout: 120_000 });
    await expect(page.getByTestId("ai-provider")).not.toContainText("Assembled from retrieved passages");
    await expect(page.getByTestId("ask-documents")).toBeVisible();
  });
});

// Sections that support the answer instead of burying it.
test("the documents section lists only the cited documents and keeps the rest behind a button", async ({ page }) => {
  const docs = Array.from({ length: 10 }, (_, i) => ({
    document_id: `DOC-${String(i + 1).padStart(10, "0")}`, title: `Related file ${i + 1}.pdf`, document_type: "Pleading",
    matter_id: "MTR-2026-10044", matter_code: "DISP/HQ/10044/2026", why: "relevant passage", cited: i < 8,
  }));
  const people = Array.from({ length: 5 }, (_, i) => ({
    member_id: `MEM-0000${i + 1}`, name: `Person ${i + 1}`, role: "Associate", office: "Geneva", on_matters: [], why: `author of Related file ${i + 1}.pdf`,
  }));
  const panel = {
    matters: [{ matter_id: "MTR-2026-10044", matter_code: "DISP/HQ/10044/2026", title: "Verification protocol dispute",
      client_name: "Evergreen", status: "Open", lead: "Helena Voss", document_count: 13, relation: "asked", why: "14 relevant passages" }],
    documents: docs, people,
  };
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({ status: "answered", abstained: false, provider: "azure", key_finding: "Damages of USD 3,200,000.",
      answer: "The claim is for damages.", panel }, { panel })),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ui/ask?q=what%20relief");
  const rows = page.getByTestId("ask-document");
  await expect(rows).toHaveCount(6);
  await page.getByTestId("ask-more-documents").click();
  await expect(rows).toHaveCount(8); // the two passages the answer did not cite are not listed
  await expect(page.getByTestId("ask-documents")).not.toContainText("Related file 9.pdf");
  await page.getByTestId("ask-more-documents").click();
  await expect(rows).toHaveCount(6);
  await expect(page.getByTestId("ask-person")).toHaveCount(5); // authors of cited documents
});

// The answer that read "In short …" and then "the records do not contain a supported answer": a checker that failed
// on part of an answer is reported as that, never as the records being empty.
test("an answer the checker only partly checked says so and offers to check again", async ({ page }) => {
  let asked = 0;
  await page.route("**/api/answers/stream", (route) => {
    asked += 1;
    return route.fulfill(sse({
      status: "answered", abstained: false, provider: "azure",
      key_finding: "The relief sought is a declaration of breach, damages of USD 3,200,000, and interest and costs.",
      answer: "", grounding: { checked: 9, supported: 1, partial: 0, removed: 0, unverified: 8, incomplete: true },
    }));
  });
  await page.goto("/ui/ask?q=what%20relief");
  await expect(page.getByTestId("ai-answer")).toContainText("In short");
  await expect(page.getByTestId("ai-answer")).toContainText("declaration of breach");
  await expect(page.getByTestId("ai-grounding-unchecked")).toContainText("8 statements could not be checked just now");
  await expect(page.getByTestId("ai-grounding-removed")).toHaveCount(0);
  await expect(page.getByTestId("ai-answer")).not.toContainText("do not contain a supported answer");
  await page.getByTestId("ai-unchecked-retry").click();
  await expect.poll(() => asked).toBeGreaterThan(1);
});

test("a spreadsheet citation opens as a table with only the cited row marked; an uncited document marks nothing", async ({ page }) => {
  // Plan 37: the rendered sheet clips cells, so spreadsheets open as a table of their text, and a document the answer
  // does not cite opens without a highlight instead of its search snippet.
  await page.route("**/api/documents/DOC-5EE7000001/text", (route) =>
    route.fulfill({ json: {
      document_id: "DOC-5EE7000001", title: "Key terms schedule.xlsx", chunk_count: 1,
      text: "Key terms\nItem\tDescription\tValue\tNotes\nroyalty_pct\troyalty pct\t4%\tagreed\nterm_years\tterm years\t5\tagreed",
      pages: [{ page: 1, text: "Key terms\nItem\tDescription\tValue\tNotes\nroyalty_pct\troyalty pct\t4%\tagreed\nterm_years\tterm years\t5\tagreed" }],
    } }),
  );
  await page.route("**/api/answers/stream", (route) =>
    route.fulfill(sse({
      status: "answered", abstained: false, provider: "azure",
      key_finding: "The royalty is 4% [1].", answer: "",
      citations: ["DOC-5EE7000001"],
      span_citations: [{
        ref: 1, document_id: "DOC-5EE7000001", title: "Key terms schedule.xlsx", support: "supported", page: 1,
        quotes: [{ quote: "royalty_pct royalty pct 4% agreed", page: 1 }],
      }],
      sources: [
        { document_id: "DOC-5EE7000001", title: "Key terms schedule.xlsx" },
        { document_id: "DOC-5EE7000002", title: "Licence agreement (draft).docx", snippet: "Royalty pct | 35%" },
      ],
      grounding: { checked: 1, supported: 1, partial: 0, removed: 0 },
    })),
  );
  await page.goto("/ui/ask?q=what%20is%20the%20royalty");
  await page.getByTestId("span-citation-1").first().click();
  await expect(page.getByTestId("panel-view-text")).toHaveText("Table");
  const marked = page.getByTestId("citation-highlight");
  await expect(marked).toHaveCount(1);
  await expect(marked).toContainText("royalty pct");
  await expect(marked).not.toContainText("term years");
  await expect(page.getByTestId("panel-locate-status")).toContainText("cited row is highlighted");

  await page.keyboard.press("Escape");
  await page.getByTestId("ask-documents").getByRole("button", { name: /Licence agreement \(draft\)\.docx/ }).click();
  const panel = page.getByTestId("citation-document-panel");
  await expect(panel).toContainText("Not cited in this answer");
  await expect(page.getByTestId("panel-quote")).toHaveCount(0);
});
