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

type StandInDoc = { name: string; props: Record<string, string>; paragraphs: DocParagraph[]; selected: string | null };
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
