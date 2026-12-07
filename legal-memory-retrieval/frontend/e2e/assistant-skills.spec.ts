import { expect, test } from "@playwright/test";

test("Workbench creates and edits a skill, then sends the selected saved version", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("precentis.persona", "MEM-00011"));
  await page.goto("/ui/work/library/me");
  await page.getByTestId("activity-playbooks").click();

  const title = `E2E-TMP Counsel review ${Date.now().toString(36)}`;
  await page.getByTestId("playbooks-new").click();
  await page.getByTestId("playbook-title").fill(title);
  await page.getByTestId("playbook-body").fill("Start with ORIGINAL REVIEW.");
  await page.getByTestId("playbook-save").click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByTestId("playbook-body").fill("Start with UPDATED REVIEW.");
  await page.getByTestId("playbook-save").click();
  await expect(page.getByText("Start with UPDATED REVIEW.")).toBeVisible();
  await page.getByTestId("playbook-history").click();
  await page.getByRole("button", { name: "Use version 1", exact: true }).click();
  await expect(page.getByTestId("composer-playbook")).toContainText(`${title} (v1)`);

  // Keep this browser test focused on the request contract. The live suite exercises the writer.
  await page.route("**/api/chat/sessions/*/messages", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: "data: [DONE]\n\n" }));
  const sent = page.waitForRequest((req) => req.method() === "POST" && /\/api\/chat\/sessions\/[^/]+\/messages$/.test(req.url()));
  await page.getByTestId("chat-send").click();
  expect((await sent).postDataJSON()).toMatchObject({
    playbook: { playbook_id: expect.any(String), version: 1 },
  });
});
