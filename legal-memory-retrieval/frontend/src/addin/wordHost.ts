/**
 * What the Word pane needs from the document it sits beside (plan 38, phase 6), behind one interface:
 * - ``officeHost``: Word itself, through Office.js (loaded by addin/word.html from Microsoft's CDN);
 * - ``standInHost``: a document drawn in the page, so the pane can be worked on and tested in an ordinary browser.
 *
 * Built from the Office.js documentation (Word API): custom document properties, paragraphs, search and select.
 * No Office typings are installed: the few calls used are typed here.
 */

export const DOC_PROP = "PrecentisDocumentId";
export const VERSION_PROP = "PrecentisVersionId";

export type DocIdentity = { documentId: string | null; versionId: string | null };
export type DocParagraph = { text: string; style: string; heading: number | null; list: boolean; table: boolean };
/** The result of placing one edit: done, or why not (never a guess). */
export type Placed = { ok: true } | { ok: false; reason: string };

export interface WordHost {
  kind: "office" | "standin";
  fileName(): Promise<string>;
  identity(): Promise<DocIdentity>;
  setIdentity(documentId: string, versionId: string): Promise<void>;
  paragraphs(): Promise<DocParagraph[]>;
  /** The text the lawyer has selected, if any. */
  selection(): Promise<string>;
  /** Select the first place the words appear; false when they are not in the document. */
  select(quote: string): Promise<boolean>;
  /** Replace the one place ``original`` appears with ``proposed``, as a tracked change. Refused when the words are
   * missing or appear more than once (the lawyer then places it by hand). */
  track(original: string, proposed: string): Promise<Placed>;
  /** Accept or reject the tracked change this pane made for that edit, and no other revision. */
  resolve(original: string, proposed: string, accept: boolean): Promise<Placed>;
  /** The document as a .docx file, as it is now (to save it to Precentis). */
  file(): Promise<Blob>;
  /** Open a page of ours in a dialog and resolve with the first message it sends back. */
  dialog(url: string): Promise<string>;
}

/* eslint-disable @typescript-eslint/no-explicit-any */
declare const Office: any;
declare const Word: any;

function headingLevel(style: string): number | null {
  const m = /^(?:heading|überschrift|titre)\s*(\d)$/i.exec(style.trim());
  if (m) return Number(m[1]);
  return /^title$/i.test(style.trim()) ? 0 : null;
}

/** Word's search takes at most 255 characters: look for the start of a long quote. */
function searchable(quote: string): string {
  const q = quote.replace(/\s+/g, " ").trim();
  return q.length > 200 ? q.slice(0, 200).replace(/\s\S*$/, "") : q;
}

const MISSING = "These words are not in the document any more (they may have been edited).";
const TWICE = "These words appear more than once; place this change by hand.";

/** The one range holding ``text`` exactly: searched whole when short, else by its start and end. */
async function uniqueRange(ctx: any, text: string): Promise<{ range: any } | { reason: string }> {
  const body = ctx.document.body;
  const flat = text.replace(/\s+/g, " ").trim();
  if (flat.length <= 250) {
    const found = body.search(flat, { matchCase: true });
    found.load("items");
    await ctx.sync();
    if (found.items.length === 0) return { reason: MISSING };
    if (found.items.length > 1) return { reason: TWICE };
    return { range: found.items[0] };
  }
  const heads = body.search(flat.slice(0, 120).replace(/\s\S*$/, ""), { matchCase: true });
  const tails = body.search(flat.slice(-120).replace(/^\S*\s/, ""), { matchCase: true });
  heads.load("items");
  tails.load("items");
  await ctx.sync();
  if (!heads.items.length || !tails.items.length) return { reason: MISSING };
  if (heads.items.length > 1 || tails.items.length > 1) return { reason: TWICE };
  const range = heads.items[0].expandTo(tails.items[0]);
  range.load("text");
  await ctx.sync();
  if (String(range.text).replace(/\s+/g, " ").trim() !== flat) return { reason: MISSING };
  return { range };
}

const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export const officeHost: WordHost = {
  kind: "office",
  async fileName() {
    const url: string = Office.context.document.url || "";
    return decodeURIComponent(url.split(/[\\/]/).pop() || "Untitled document");
  },
  async identity() {
    return Word.run(async (ctx: any) => {
      const props = ctx.document.properties.customProperties;
      props.load("items/key,items/value");
      await ctx.sync();
      const get = (k: string) => {
        const hit = props.items.find((p: any) => p.key === k);
        return hit ? String(hit.value) : null;
      };
      return { documentId: get(DOC_PROP), versionId: get(VERSION_PROP) };
    });
  },
  async setIdentity(documentId, versionId) {
    await Word.run(async (ctx: any) => {
      const props = ctx.document.properties.customProperties;
      props.add(DOC_PROP, documentId);
      props.add(VERSION_PROP, versionId);
      await ctx.sync();
    });
  },
  async paragraphs() {
    return Word.run(async (ctx: any) => {
      const ps = ctx.document.body.paragraphs;
      ps.load("items/text,items/style,items/isListItem,items/tableNestingLevel");
      await ctx.sync();
      return ps.items.map((p: any) => ({
        text: String(p.text ?? ""),
        style: String(p.style ?? ""),
        heading: headingLevel(String(p.style ?? "")),
        list: Boolean(p.isListItem),
        table: Number(p.tableNestingLevel ?? 0) > 0,
      }));
    });
  },
  async selection() {
    return Word.run(async (ctx: any) => {
      const sel = ctx.document.getSelection();
      sel.load("text");
      await ctx.sync();
      return String(sel.text ?? "").trim();
    });
  },
  async select(quote) {
    return Word.run(async (ctx: any) => {
      const found = ctx.document.body.search(searchable(quote), { matchCase: false });
      found.load("items");
      await ctx.sync();
      if (!found.items.length) return false;
      found.items[0].select();
      await ctx.sync();
      return true;
    });
  },
  async track(original, proposed) {
    // Turning tracking on needs WordApi 1.4 (the pane's manifest asks for 1.3). Without it a change could go in
    // untracked, so it is not placed at all.
    if (!Office.context.requirements.isSetSupported("WordApi", "1.4"))
      return { ok: false, reason: "This version of Word cannot track the change from the pane: copy the wording by hand with Track Changes on." };
    return Word.run(async (ctx: any) => {
      const hit = await uniqueRange(ctx, original);
      if ("reason" in hit) return { ok: false as const, reason: hit.reason };
      const doc = ctx.document;
      doc.load("changeTrackingMode");
      await ctx.sync();
      const before = doc.changeTrackingMode;
      doc.changeTrackingMode = Word.ChangeTrackingMode.trackAll; // always a revision, never a silent change
      hit.range.insertText(proposed, "Replace");
      await ctx.sync();
      doc.changeTrackingMode = before;
      await ctx.sync();
      return { ok: true as const };
    });
  },
  async resolve(original, proposed, accept) {
    if (!Office.context.requirements.isSetSupported("WordApi", "1.6"))
      return { ok: false, reason: "This version of Word cannot do it from the pane: use Review → Accept or Reject." };
    return Word.run(async (ctx: any) => {
      const hit = await uniqueRange(ctx, proposed || original);
      if ("reason" in hit) return { ok: false as const, reason: hit.reason };
      // The paragraph around it holds both halves of the change; only the revisions matching this edit are touched.
      const around = hit.range.paragraphs.getFirst().getRange("Whole");
      const changes = around.getTrackedChanges();
      changes.load("items/text,items/type");
      await ctx.sync();
      const flat = (t: string) => t.replace(/\s+/g, " ").trim();
      const mine = changes.items.filter((c: any) =>
        (c.type === "Added" && flat(c.text) === flat(proposed)) || (c.type === "Deleted" && flat(c.text) === flat(original)));
      if (!mine.length) return { ok: false as const, reason: "The tracked change is not there any more." };
      for (const c of mine) (accept ? c.accept() : c.reject());
      await ctx.sync();
      return { ok: true as const };
    });
  },
  file() {
    // Word hands the file over in slices; they are joined in order.
    return new Promise((resolve, reject) => {
      Office.context.document.getFileAsync(Office.FileType.Compressed, { sliceSize: 4 * 1024 * 1024 }, (res: any) => {
        if (res.status !== Office.AsyncResultStatus.Succeeded) {
          reject(new Error(res.error?.message || "Word could not hand over the file"));
          return;
        }
        const f = res.value;
        const parts: Uint8Array[] = [];
        const next = (i: number) => {
          if (i >= f.sliceCount) {
            f.closeAsync();
            resolve(new Blob(parts as BlobPart[], { type: DOCX_TYPE }));
            return;
          }
          f.getSliceAsync(i, (sr: any) => {
            if (sr.status !== Office.AsyncResultStatus.Succeeded) {
              f.closeAsync();
              reject(new Error("Word stopped while handing over the file"));
              return;
            }
            parts.push(new Uint8Array(sr.value.data));
            next(i + 1);
          });
        };
        next(0);
      });
    });
  },
  dialog(url) {
    return new Promise((resolve, reject) => {
      Office.context.ui.displayDialogAsync(url, { height: 60, width: 35, displayInIframe: false }, (res: any) => {
        if (res.status !== Office.AsyncResultStatus.Succeeded) {
          reject(new Error(res.error?.message || "Word could not open the sign-in window"));
          return;
        }
        const dlg = res.value;
        dlg.addEventHandler(Office.EventType.DialogMessageReceived, (arg: any) => {
          dlg.close();
          resolve(String(arg.message ?? ""));
        });
        dlg.addEventHandler(Office.EventType.DialogEventReceived, () => reject(new Error("The sign-in window was closed")));
      });
    });
  },
};

// ── the browser stand-in ─────────────────────────────────────────────────────

/** A tracked change in the stand-in: the paragraph shows ``original`` struck through and ``proposed`` inserted. */
export type StandInRevision = { paragraph: number; original: string; proposed: string };
type StandInDoc = {
  name: string;
  props: Record<string, string>;
  paragraphs: DocParagraph[];
  selected: string | null;
  revisions: StandInRevision[];
};
const listeners = new Set<() => void>();
let revision = 0;

/** Changes with every edit of the stand-in, for ``useSyncExternalStore``. */
export function standInRevision(): number {
  return revision;
}

export const standIn: StandInDoc = {
  name: "Draft agreement.docx",
  props: {},
  paragraphs: [],
  selected: null,
  revisions: [],
};

export function setStandIn(next: Partial<StandInDoc>) {
  Object.assign(standIn, next);
  revision += 1;
  listeners.forEach((l) => l());
}

export function onStandInChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function standInParagraphs(lines: string[]): DocParagraph[] {
  return lines.map((line) => {
    const m = /^(#{1,3})\s+(.*)$/.exec(line);
    return m
      ? { text: m[2], style: `Heading ${m[1].length}`, heading: m[1].length, list: false, table: false }
      : { text: line.replace(/^- /, ""), style: "Normal", heading: null, list: line.startsWith("- "), table: false };
  });
}

export const standInHost: WordHost = {
  kind: "standin",
  async fileName() {
    return standIn.name;
  },
  async identity() {
    return { documentId: standIn.props[DOC_PROP] ?? null, versionId: standIn.props[VERSION_PROP] ?? null };
  },
  async setIdentity(documentId, versionId) {
    setStandIn({ props: { ...standIn.props, [DOC_PROP]: documentId, [VERSION_PROP]: versionId } });
  },
  async paragraphs() {
    return standIn.paragraphs.map((p) => ({ ...p }));
  },
  async selection() {
    return "";
  },
  async track(original, proposed) {
    const hits = standIn.paragraphs.flatMap((p, i) => p.text.split(original).length - 1 > 0 ? Array(p.text.split(original).length - 1).fill(i) : []);
    if (!hits.length) return { ok: false, reason: MISSING };
    if (hits.length > 1) return { ok: false, reason: TWICE };
    const i = hits[0] as number;
    const paragraphs = standIn.paragraphs.map((p, k) => (k === i ? { ...p, text: p.text.replace(original, proposed) } : p));
    setStandIn({ paragraphs, revisions: [...standIn.revisions, { paragraph: i, original, proposed }] });
    return { ok: true };
  },
  async resolve(original, proposed, accept) {
    const rev = standIn.revisions.find((r) => r.original === original && r.proposed === proposed);
    if (!rev) return { ok: false, reason: "The tracked change is not there any more." };
    const paragraphs = accept ? standIn.paragraphs : standIn.paragraphs.map((p, k) =>
      (k === rev.paragraph ? { ...p, text: p.text.replace(proposed, original) } : p));
    setStandIn({ paragraphs, revisions: standIn.revisions.filter((r) => r !== rev) });
    return { ok: true };
  },
  async file() {
    return standInDocx(standIn.paragraphs);
  },
  async select(quote) {
    const q = searchable(quote).toLowerCase();
    const hit = standIn.paragraphs.find((p) => p.text.toLowerCase().includes(q));
    setStandIn({ selected: hit ? q : null });
    return Boolean(hit);
  },
  dialog(url) {
    // A popup on our own address answers with postMessage; only a message from our origin and that window counts.
    return new Promise((resolve, reject) => {
      const win = window.open(url, "precentis-word-signin", "width=520,height=560");
      if (!win) {
        reject(new Error("Allow pop-ups to sign in"));
        return;
      }
      const onMessage = (e: MessageEvent) => {
        if (e.origin !== window.location.origin || e.source !== win) return;
        window.removeEventListener("message", onMessage);
        win.close();
        resolve(String(e.data ?? ""));
      };
      window.addEventListener("message", onMessage);
    });
  },
};

// ── a minimal .docx for the stand-in (stored zip, no compression) ────────────

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(b: Uint8Array): number {
  let c = 0xffffffff;
  for (const x of b) c = CRC[(c ^ x) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
const esc = (t: string) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function zip(files: [string, string][]): Blob {
  const enc = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  for (const [name, text] of files) {
    const data = enc.encode(text);
    const fname = enc.encode(name);
    const crc = crc32(data);
    const local = new DataView(new ArrayBuffer(30));
    [[0, 0x04034b50, 4], [4, 20, 2], [14, crc, 4], [18, data.length, 4], [22, data.length, 4], [26, fname.length, 2]]
      .forEach(([at, v, n]) => (n === 4 ? local.setUint32(at, v, true) : local.setUint16(at, v, true)));
    const dir = new DataView(new ArrayBuffer(46));
    [[0, 0x02014b50, 4], [4, 20, 2], [6, 20, 2], [16, crc, 4], [20, data.length, 4], [24, data.length, 4], [28, fname.length, 2], [42, offset, 4]]
      .forEach(([at, v, n]) => (n === 4 ? dir.setUint32(at, v, true) : dir.setUint16(at, v, true)));
    chunks.push(new Uint8Array(local.buffer), fname, data);
    central.push(new Uint8Array(dir.buffer), fname);
    offset += 30 + fname.length + data.length;
  }
  const size = central.reduce((n, c) => n + c.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  [[0, 0x06054b50, 4], [8, files.length, 2], [10, files.length, 2], [12, size, 4], [16, offset, 4]]
    .forEach(([at, v, n]) => (n === 4 ? end.setUint32(at, v, true) : end.setUint16(at, v, true)));
  return new Blob([...chunks, ...central, new Uint8Array(end.buffer)] as BlobPart[], { type: DOCX_TYPE });
}

function standInDocx(paragraphs: DocParagraph[]): Blob {
  const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
  const body = paragraphs.map((p) => {
    const style = p.heading ? `<w:pPr><w:pStyle w:val="Heading${p.heading}"/></w:pPr>` : "";
    return `<w:p>${style}<w:r><w:t xml:space="preserve">${esc(p.text)}</w:t></w:r></w:p>`;
  }).join("");
  return zip([
    ["[Content_Types].xml", `<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>`],
    ["_rels/.rels", `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>`],
    ["word/document.xml", `<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="${W}"><w:body>${body}</w:body></w:document>`],
  ]);
}
