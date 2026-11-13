/**
 * The Assistant's edit cards (in the Precentis page around this editor) hand their proposed wording to the open
 * editor: each edit becomes a find-and-replace run by the editor's own tool, so it lands as a tracked change for the
 * lawyer to accept or reject, exactly like the editor AI's own edits. Messages come only from the Precentis page
 * (same origin, the parent window).
 */
import type { HostSkillContext } from "../../vendor/genoffice/apps/docs/src/renderer/host-options";
import { SUGGEST, SUGGEST_RECEIVED, SUGGESTED, type SuggestEdit, type SuggestResult } from "@/lib/wordEditorBridge";

export async function applySuggestions(ctx: HostSkillContext, edits: SuggestEdit[]): Promise<SuggestResult> {
  const out: SuggestResult = { suggested: 0, skipped: [] };
  for (const e of edits) {
    if (!e.original.trim()) {
      out.skipped.push({ id: e.id, reason: "no original wording to find" });
      continue;
    }
    // one card, one place: wording that appears more than once would be replaced everywhere
    const times = occurrences(ctx.getEditor().state.doc, e.original);
    if (times > 1) {
      out.skipped.push({ id: e.id, reason: `the wording appears ${times} times; place it by hand` });
      continue;
    }
    try {
      const run = await ctx.runEditorTool("apply_ops", { ops: [{ op: "findReplace", find: e.original, replace: e.proposed, matchCase: true }] });
      if (run.isError || !run.mutated) out.skipped.push({ id: e.id, reason: run.isError ? run.output.slice(0, 120) : "the wording is no longer in the document" });
      else out.suggested++;
    } catch (err) {
      out.skipped.push({ id: e.id, reason: err instanceof Error ? err.message : String(err) });
    }
  }
  return out;
}

function occurrences(doc: { forEach: (fn: (node: { textContent: string }) => void) => void }, text: string): number {
  let n = 0;
  doc.forEach((block) => {
    for (let i = block.textContent.indexOf(text); i >= 0; i = block.textContent.indexOf(text, i + text.length)) n++;
  });
  return n;
}

// One listener for the page's life; the editor's tools come from the latest AI panel (it remounts when a document
// is opened), so a request is never applied twice.
let current: HostSkillContext | null = null;
let listening = false;

/** Answer suggestion requests from the Precentis page with the editor's tools from ``ctx``. */
export function listenForSuggestions(ctx: HostSkillContext): void {
  current = ctx;
  if (listening) return;
  listening = true;
  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin || event.source !== window.parent) return;
    const data = event.data as { type?: string; requestId?: string; edits?: SuggestEdit[] } | null;
    if (data?.type !== SUGGEST || !data.requestId || !Array.isArray(data.edits) || !current) return;
    // received: the page waits for the result however long the edits take, so a retry never doubles them
    window.parent.postMessage({ type: SUGGEST_RECEIVED, requestId: data.requestId }, location.origin);
    void applySuggestions(current, data.edits).then((result) =>
      window.parent.postMessage({ type: SUGGESTED, requestId: data.requestId, result }, location.origin));
  });
}
