import { crc32 } from "node:zlib";
import { expect, test } from "./mvp-fixtures";

/**
 * Plan 21 S15b: an administrator brings an old archive in. The plan matches a folder to its matter by the
 * matter number in the folder's name and says what cannot be imported; running it files the documents with
 * their sub-folders. Records are named E2E-TMP / e2e-.
 */

type User = { member_id: string; roles: string[]; active: boolean };
type Setting = { key: string; value: unknown; changed: boolean };

/** A zip with stored (uncompressed) entries: enough for a test, with no library. */
function zip(entries: Record<string, string>): Buffer {
  const local: Buffer[] = [];
  const central: Buffer[] = [];
  let offset = 0;
  for (const [name, text] of Object.entries(entries)) {
    const nameBytes = Buffer.from(name);
    const data = Buffer.from(text);
    const sum = crc32(data);
    const head = Buffer.alloc(30);
    head.writeUInt32LE(0x04034b50, 0); head.writeUInt16LE(20, 4); head.writeUInt16LE(0x0800, 6); head.writeUInt16LE(0, 8);
    head.writeUInt16LE(0, 10); head.writeUInt16LE(0x5221, 12); head.writeUInt32LE(sum, 14);
    head.writeUInt32LE(data.length, 18); head.writeUInt32LE(data.length, 22); head.writeUInt16LE(nameBytes.length, 26); head.writeUInt16LE(0, 28);
    local.push(head, nameBytes, data);
    const dir = Buffer.alloc(46);
    dir.writeUInt32LE(0x02014b50, 0); dir.writeUInt16LE(20, 4); dir.writeUInt16LE(20, 6); dir.writeUInt16LE(0x0800, 8); dir.writeUInt16LE(0, 10);
    dir.writeUInt16LE(0, 12); dir.writeUInt16LE(0x5221, 14); dir.writeUInt32LE(sum, 16); dir.writeUInt32LE(data.length, 20); dir.writeUInt32LE(data.length, 24);
    dir.writeUInt16LE(nameBytes.length, 28); dir.writeUInt32LE(offset, 42);
    central.push(dir, nameBytes);
    offset += 30 + nameBytes.length + data.length;
  }
  const dirBytes = Buffer.concat(central);
  const end = Buffer.alloc(22);
  const count = Object.keys(entries).length;
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(count, 8); end.writeUInt16LE(count, 10); end.writeUInt32LE(dirBytes.length, 12); end.writeUInt32LE(offset, 16);
  return Buffer.concat([...local, dirBytes, end]);
}

test("an old archive is planned, then filed into the matter its folder names", async ({ page, request }) => {
  test.setTimeout(180_000);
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
      headers, data: { title: `E2E-TMP imported matter ${stamp}`, client_id: client.client_id, practice_area: "Corporate", lead_member_id: partner.member_id },
    });
    expect(made.status(), await made.text()).toBe(201);
    const matter = (await made.json()) as { matter_id: string; matter_number: string };

    const archive = zip({
      [`Old files/${matter.matter_number} old file/Agreements/e2e-old-agreement-${stamp}.txt`]: `E2E old agreement ${stamp}`,
      [`Old files/${matter.matter_number} old file/e2e-old-note-${stamp}.txt`]: `E2E old note ${stamp}`,
      [`Old files/${matter.matter_number} old file/installer.exe`]: "MZ not a document",
      [`Old files/Unsorted scans/e2e-orphan-${stamp}.txt`]: `E2E orphan ${stamp}`,
    });

    await page.setExtraHTTPHeaders({ "X-Member-Id": admin.member_id });
    await page.addInitScript((id) => localStorage.setItem("precentis.persona", id), admin.member_id);
    await page.goto("/ui/admin");
    await page.getByTestId("admin-tab-import").click();
    const box = page.getByTestId("archive-import");
    await box.getByTestId("archive-import-file").setInputFiles({ name: `e2e-archive-${stamp}.zip`, mimeType: "application/zip", buffer: archive });
    await expect(box.getByTestId("archive-import-totals")).toContainText("3 files in 2 folders; 1 cannot be imported. Nothing has been filed yet.");
    const known = box.getByTestId("archive-import-folder").filter({ hasText: `${matter.matter_number} old file` });
    await expect(known).toContainText("1 left out (file type .exe is not accepted)");
    await expect(known).toContainText(`E2E-TMP imported matter ${stamp}`);           // matched by the number in the folder's name
    await expect(known).toContainText(matter.matter_number);
    const unknown = box.getByTestId("archive-import-folder").filter({ hasText: "Unsorted scans" });
    await expect(unknown).toContainText("no matter matched");
    // Any matter of the firm can be chosen by its number, and the choice undone.
    await unknown.getByTestId("archive-import-change").click();
    await unknown.getByTestId("archive-import-search").fill(matter.matter_number);
    await unknown.getByTestId("archive-import-option").first().click();
    await expect(unknown).toContainText(`E2E-TMP imported matter ${stamp}`);
    await unknown.getByTestId("archive-import-leave-out").click();
    await expect(unknown).toContainText("no matter matched");
    expect(((await (await request.get(`/api/documents?matter_id=${matter.matter_id}`, { headers })).json()) as { total: number }).total).toBe(0);

    await box.getByTestId("archive-import-run").click();
    const result = box.getByTestId("archive-import-result").filter({ hasText: `${matter.matter_number} old file` });
    await expect(result).toBeVisible({ timeout: 90_000 });
    await expect.poll(async () => {
      const docs = (await (await request.get(`/api/documents?matter_id=${matter.matter_id}`, { headers })).json()) as { items: { title: string; folder_path: string }[] };
      return docs.items.map((d) => `${d.folder_path}/${d.title}`).sort().join(" | ");
    }, { timeout: 90_000 }).toBe(`/e2e-old-note-${stamp}.txt | Agreements/e2e-old-agreement-${stamp}.txt`);
    await expect(box.getByTestId("archive-import-result")).toHaveCount(1);              // the unmatched folder was left out
  } finally {
    if (before.changed) await request.put(`/api/settings/${key}`, { headers: asAdmin, data: { value: before.value } });
    else await request.delete(`/api/settings/${key}`, { headers: asAdmin });
  }
});
