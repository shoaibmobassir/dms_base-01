import fs from "node:fs";
import path from "node:path";
import { test } from "@playwright/test";

/**
 * Drives Ask the Firm in a real browser for every question in a case file and records what the
 * user sees: the answer state, each cited span, the text highlighted in the preview panel and the
 * documents listed beside the answer. It asserts nothing about correctness; evals/ask_release_check.py
 * scores the recorded files against the source pages, so a wrong highlight is caught by the scorer
 * and a crashed page is caught here.
 */
type Case = { id: string; question: string; member: string };

const casesFile = process.env.E2E_RELEASE_CASES;
const outDir = process.env.E2E_RELEASE_OUT;
if (!casesFile || !outDir) throw new Error("Set E2E_RELEASE_CASES and E2E_RELEASE_OUT");
const cases: Case[] = JSON.parse(fs.readFileSync(casesFile, "utf8"));
fs.mkdirSync(outDir, { recursive: true });

const STATES = ["ai-answer", "ai-unverified", "ai-abstained", "ai-not-found", "ai-partial"];

for (const c of cases) {
  test(`ask ${c.id}`, async ({ browser, baseURL }) => {
    const target = path.join(outDir, `${c.id}.json`);
    if (fs.existsSync(target)) return;
    const context = await browser.newContext({ baseURL, extraHTTPHeaders: { "X-Member-Id": c.member } });
    const page = await context.newPage();
    const row: Record<string, unknown> = { id: c.id, question: c.question, member: c.member };
    const errors: string[] = [];
    const failed: string[] = [];
    page.on("response", (r) => { if (r.status() >= 400) failed.push(`${r.status()} ${new URL(r.url()).pathname}`); });
    page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });
    try {
      // Read the stream inside the route so the page cannot navigate away from the body first.
      let streamBody = "";
      let streamStatus = 0;
      await page.route("**/api/answers/stream", async (route) => {
        const upstream = await route.fetch({ timeout: 200_000 });
        streamBody = await upstream.text();
        streamStatus = upstream.status();
        await route.fulfill({ response: upstream, body: streamBody });
      });
      await page.goto(`/ui/ask?q=${encodeURIComponent(c.question)}`);
      await page.waitForFunction(() => document.querySelector('[data-testid="ask-results"]') !== null, null, { timeout: 200_000 });
      const finals = streamBody.split("\n").filter((l) => l.startsWith("data: {"))
        .map((l) => JSON.parse(l.slice(6))).filter((e) => e.type === "final");
      row.final = finals.length ? finals[finals.length - 1].result : null;
      row.http_status = streamStatus || null;
      await page.waitForTimeout(1500);

      const present: string[] = [];
      const stateText: Record<string, string> = {};
      for (const id of STATES) {
        if (await page.getByTestId(id).count()) {
          present.push(id);
          stateText[id] = ((await page.getByTestId(id).first().innerText().catch(() => "")) || "").slice(0, 600);
        }
      }
      row.ui_states = present;
      row.ui_state_text = stateText;
      // innerText() waits for an element that a withheld answer never renders, so look before reading.
      row.answer_text = (await page.getByTestId("ai-answer").count())
        ? await page.getByTestId("ai-answer").first().innerText() : "";

      const spans = page.locator('[data-testid^="span-citation-"]');
      const n = await spans.count();
      row.ui_span_count = n;
      if (n) {
        await spans.first().click();
        const panel = page.getByTestId("citation-document-panel");
        await panel.waitFor({ state: "visible", timeout: 30_000 });
        row.panel_quote = (await page.getByTestId("panel-quote").count())
          ? await page.getByTestId("panel-quote").first().innerText() : "";
        row.panel_text_head = ((await panel.innerText({ timeout: 10_000 }).catch(() => "")) || "").slice(0, 400);
      }
      const docs = page.getByTestId("ask-document");
      row.ui_documents = [];
      for (let i = 0; i < (await docs.count()); i++) {
        (row.ui_documents as string[]).push(((await docs.nth(i).innerText()) || "").slice(0, 200));
      }
    } catch (e) {
      row.crash = String(e).slice(0, 400);
    }
    row.browser_errors = errors.slice(0, 10);
    row.failed_requests = failed.slice(0, 20);
    fs.writeFileSync(target, JSON.stringify(row, null, 2));
    await context.close();
  });
}
