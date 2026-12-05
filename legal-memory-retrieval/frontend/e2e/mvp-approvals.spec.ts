import { request as requestFactory } from "@playwright/test";
import { expect, test, type APIRequestContext, type Browser } from "./mvp-fixtures";

/**
 * Plan 34/35: an agent proposes, a lawyer decides on the Approvals page. The agent calls with its own key (development
 * sign-in reads a key that is sent, plan 35 R1); the lawyer works in the browser: read → edit → check → confirm
 * (Approve stays disabled until they attest), send back with a reason, and approve several low-risk proposals at once.
 * Records are named E2E-TMP; the agent is retired at the end, which withdraws whatever is left waiting.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Proposal = { proposal_id: string; status: string; row_version: number; result: { note_id?: string } | null; matter: { matter_id: string } };

async function as(browser: Browser, member: string) {
  const ctx = await browser.newContext();
  await ctx.setExtraHTTPHeaders({ "X-Member-Id": member });
  await ctx.addInitScript((id) => localStorage.setItem("precentis.persona", id), member);
  return { ctx, page: await ctx.newPage() };
}

async function people(request: APIRequestContext) {
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  return {
    admin: users.find((u) => u.roles.includes("firm_admin"))!,
    partner: users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!,
  };
}

test("an agent's proposals are read, edited, approved, sent back and approved together by a lawyer", async ({ browser, request, baseURL }) => {
  test.setTimeout(180_000);
  const info = (await (await request.get("/api/system/info")).json()) as { surface?: Record<string, boolean> };
  test.skip(!info.surface?.agent_protocol, "the agent protocol is switched off on this server");
  const { admin, partner } = await people(request);
  const asAdmin = { "X-Member-Id": admin.member_id };
  const asPartner = { "X-Member-Id": partner.member_id };
  const stamp = Date.now();

  const agent = await request.post("/api/agents", { headers: asAdmin, data: { name: `E2E-TMP agent ${stamp}`, allowed_actions: ["matter.note", "matter.timeline_event"] } });
  expect(agent.status(), await agent.text()).toBe(201);
  const { agent_id, row_version } = (await agent.json()) as { agent_id: string; row_version: number };
  const connected = await request.post(`/api/agents/${agent_id}/connect`, { headers: asPartner, data: {} });
  expect(connected.status()).toBe(201);
  const secret = ((await connected.json()) as { secret: string }).secret;
  // The agent's own caller: its key only, no development header.
  const agentApi = await requestFactory.newContext({ baseURL, extraHTTPHeaders: { "X-Api-Key": secret } });
  const notes: { matter: string; note: string }[] = [];

  try {
    const manifest = await agentApi.get("/api/agent/manifest");
    expect(manifest.status(), await manifest.text()).toBe(200);
    expect(((await manifest.json()) as { acting_as: { member_id: string } }).acting_as.member_id).toBe(partner.member_id);

    // A matter the partner can change: the first open one the agent may propose on.
    const matters = ((await (await request.get("/api/matters?status=open&mine=true&limit=50", { headers: asPartner })).json()) as { items: { matter_id: string }[] }).items;
    let matter = "";
    for (const m of matters) {
      const ws = await agentApi.get(`/api/agent/matters/${m.matter_id}/workspace`);
      if (ws.ok() && ((await ws.json()) as { may_propose: boolean }).may_propose) { matter = m.matter_id; break; }
    }
    test.skip(!matter, "the partner can change no open matter");

    const propose = async (text: string, run: string) => {
      const r = await agentApi.post("/api/agent/proposals", { data: { kind: "matter.note", matter, run_id: run, summary: text, payload: { text } } });
      expect(r.status(), await r.text()).toBe(201);
      return (await r.json()) as Proposal;
    };
    const one = await propose(`E2E-TMP first note ${stamp}`, `e2e-a-${stamp}`);
    const two = await propose(`E2E-TMP second note ${stamp}`, `e2e-b-${stamp}`);

    const { ctx, page } = await as(browser, partner.member_id);
    await page.goto("/ui/approvals");
    await expect(page.getByTestId("approvals-page")).toBeVisible();
    await expect(page.getByTestId("tab-proposals")).toBeVisible();   // Approvals live in the Inbox now

    // Read → edit → check → confirm.
    await page.getByTestId(`proposal-${one.proposal_id}`).click();
    const review = page.getByTestId("proposal-review");
    await expect(review.getByTestId("proposal-what")).toContainText("Adds a note");
    await review.getByTestId("proposal-edit").click();
    await review.getByTestId("edit-text").fill(`E2E-TMP first note ${stamp}, corrected by the partner`);
    await review.getByTestId("proposal-next").click();
    await expect(review.getByTestId("proposal-diff")).toContainText("corrected by the partner");
    await review.getByTestId("proposal-next").click();
    const approve = review.getByTestId("proposal-confirm-approve");
    await expect(approve).toBeDisabled();
    await review.getByTestId("proposal-attest").check();
    await expect(approve).toBeEnabled();
    await approve.click();
    await expect(review.getByTestId("proposal-status")).toHaveText("Approved and made");
    await page.keyboard.press("Escape");

    // Send back with a reason.
    await page.getByTestId(`proposal-${two.proposal_id}`).click();
    await review.getByTestId("proposal-send-back").click();
    await expect(review.getByTestId("proposal-confirm-send-back")).toBeDisabled();
    await review.getByTestId("reason-wrong_facts").check();
    await review.getByTestId("proposal-note").fill("Say which hearing this is about.");
    await review.getByTestId("proposal-confirm-send-back").click();
    await expect(review.getByTestId("proposal-status")).toHaveText("Sent back");
    await page.keyboard.press("Escape");

    // Two low-risk proposals of one run, approved together after a confirmation.
    const run = `e2e-c-${stamp}`;
    const three = await propose(`E2E-TMP third note ${stamp}`, run);
    const four = await propose(`E2E-TMP fourth note ${stamp}`, run);
    await page.reload();
    await page.getByTestId("approvals-bulk").first().click();
    await page.getByTestId("confirm-accept").click();
    for (const p of [three, four]) {
      await expect.poll(async () => ((await (await agentApi.get(`/api/agent/proposals/${p.proposal_id}`)).json()) as Proposal).status).toBe("applied");
    }

    // What the agent learns.
    const seen = (await (await agentApi.get(`/api/agent/proposals/${two.proposal_id}`)).json()) as { status: string; decision: { reason_code: string; note: string } };
    expect(seen.status).toBe("changes_requested");
    expect(seen.decision.reason_code).toBe("wrong_facts");
    for (const p of [one, three, four]) {
      const got = (await (await agentApi.get(`/api/agent/proposals/${p.proposal_id}`)).json()) as Proposal;
      if (got.result?.note_id) notes.push({ matter, note: got.result.note_id });
    }
    await ctx.close();
  } finally {
    await agentApi.dispose();
    for (const n of notes) await request.delete(`/api/matters/${n.matter}/notes/${n.note}`, { headers: asPartner });
    await request.patch(`/api/agents/${agent_id}`, { headers: asAdmin, data: { status: "retired", reason: "end of e2e run", row_version } });
  }
});
