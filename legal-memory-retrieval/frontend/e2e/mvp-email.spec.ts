import { expect, test, type APIRequestContext } from "@playwright/test";

/**
 * Plan 21 S13a: a saved email added to a matter is filed as an email: named for its subject, shown as a
 * conversation on the matter's Email tab, with its attachment filed beside it; adding it again files nothing new.
 * Records are named E2E-TMP / e2e- so the global teardown removes them.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

function eml(stamp: number, n: number, opts: { reply?: boolean } = {}) {
  const id = `<e2e-${stamp}-${n}@acme.example>`;
  const lines = [
    "From: Priya Rao <priya@acme.example>", "To: counsel@firm.example",
    `Subject: ${opts.reply ? "Re: " : ""}e2e-lease renewal ${stamp}`, `Date: Mon, 0${n + 1} Mar 2026 10:15:00 +0530`, `Message-ID: ${id}`,
    ...(opts.reply ? [`In-Reply-To: <e2e-${stamp}-1@acme.example>`, `References: <e2e-${stamp}-1@acme.example>`] : []),
    "MIME-Version: 1.0", 'Content-Type: multipart/mixed; boundary="b1"', "",
    "--b1", "Content-Type: text/plain; charset=utf-8", "", opts.reply ? "Thank you, agreed." : "Please see the terms attached.",
    ...(opts.reply ? [] : ["--b1", `Content-Type: text/plain; name="e2e-terms-${stamp}.txt"`, `Content-Disposition: attachment; filename="e2e-terms-${stamp}.txt"`, "", `The terms ${stamp}.`]),
    "--b1--", "",
  ];
  return Buffer.from(lines.join("\r\n"));
}

async function file(request: APIRequestContext, headers: Record<string, string>, matterId: string, name: string, buffer: Buffer) {
  const batch = await request.post("/api/uploads/batches", { headers, multipart: { matter_id: matterId, files: { name, mimeType: "message/rfc822", buffer } } });
  expect(batch.status(), await batch.text()).toBe(200);
  const batchId = ((await batch.json()) as { batch_id: string }).batch_id;
  expect([200, 202]).toContain((await request.post(`/api/uploads/batches/${batchId}/run`, { headers })).status());
  let row: { document_id: string | null; status: string } | undefined;
  await expect.poll(async () => {
    row = ((await (await request.get(`/api/uploads/batches/${batchId}`, { headers })).json()) as { batch: { files: { document_id: string | null; status: string }[] } }).batch.files[0];
    return ["indexed", "skipped", "failed"].includes(row?.status ?? "");
  }, { timeout: 60_000 }).toBe(true);
  return row!;
}

test("a saved email is filed once, with its attachment, and reads as a conversation", async ({ page, request }) => {
  test.setTimeout(150_000);
  const users = ((await (await request.get("/api/admin/users")).json()) as { items: User[] }).items.filter((u) => u.active !== false);
  const admin = users.find((u) => u.roles.includes("firm_admin"))!;
  const partner = users.find((u) => u.roles.length === 1 && u.roles[0] === "partner")!;
  const asAdmin = { "X-Member-Id": admin.member_id };
  const headers = { "X-Member-Id": partner.member_id };
  const key = "matters.require_conflict_check";
  const before = ((await (await request.get("/api/settings", { headers: asAdmin })).json()) as { items: Setting[] }).items.find((s) => s.key === key)!;
  await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: false } });
  try {
    const client = ((await (await request.get("/api/clients?limit=50", { headers })).json()) as {
      items: { client_id: string; status?: string }[];
    }).items.find((c) => !c.status || c.status === "active")!;
    const stamp = Date.now();
    const made = await request.post("/api/matters", {
      headers, data: { title: `E2E-TMP email matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner.member_id },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string };

    const first = await file(request, headers, matter.matter_id, "saved message.eml", eml(stamp, 1));
    expect(first.status).toBe("indexed");
    const reply = await file(request, headers, matter.matter_id, "reply.eml", eml(stamp, 2, { reply: true }));
    expect(reply.status).toBe("indexed");
    // The same message saved again under another name: nothing new is filed.
    const again = await file(request, headers, matter.matter_id, "saved message (1).eml", eml(stamp, 1));
    expect(again.status).toBe("skipped");
    expect(again.document_id).toBe(first.document_id);

    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), partner.member_id);
    await page.goto(`/ui/matters/${matter.matter_id}?tab=email`);
    await expect(page.getByTestId("matter-emails-count")).toContainText("1 conversation · 2 messages");
    const conversation = page.getByTestId("email-conversation");
    await expect(conversation.getByTestId("email-conversation-subject")).toHaveText(`e2e-lease renewal ${stamp}`);
    await expect(conversation).toContainText("1 attachment");
    await conversation.getByRole("button").first().click();
    await expect(page.getByTestId("email-message")).toHaveCount(2);
    await expect(page.getByTestId("email-message").first()).toContainText("Please see the terms attached.");

    await page.getByTestId("email-message").first().getByTestId("email-open").click();
    await expect(page).toHaveURL(new RegExp(`/documents/${first.document_id}`));
    await page.getByRole("button", { name: "Details", exact: true }).click();
    const card = page.getByTestId("email-card");
    await expect(card).toContainText("Priya Rao <priya@acme.example>");
    await expect(card.getByTestId("email-card-thread")).toHaveCount(1);
    // Its attachment is a document of its own, linked to the email.
    await expect(page.getByTestId("related-row")).toContainText(`e2e-terms-${stamp}.txt`);
    await expect(page.getByTestId("related-row")).toContainText("Has attachment");
  } finally {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
  }
});
