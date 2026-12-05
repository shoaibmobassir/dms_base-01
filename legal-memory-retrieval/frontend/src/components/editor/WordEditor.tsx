import { useEffect, useRef } from "react";
import { devMemberId } from "@/api/client";
import { setDocDirty } from "@/lib/dirtyDocs";
import { registerWordEditor, SUGGEST, SUGGEST_RECEIVED, SUGGESTED, type SuggestEdit, type SuggestResult } from "@/lib/wordEditorBridge";

/**
 * The Word editor for one document: GenOffice's Docs editor on its own page (/ui/editor/word.html), framed here
 * because it brings its own styles and window-wide state. The frame reports unsaved changes and saved versions, and
 * takes the Assistant's suggested edits (they land as tracked changes).
 */
export function WordEditor({ documentId, onSaved }: { documentId: string; onSaved?: (versionNumber: number) => void }) {
  const member = devMemberId();
  const frame = useRef<HTMLIFrameElement>(null);
  const src = `/ui/editor/word.html?doc=${encodeURIComponent(documentId)}${member ? `&member=${encodeURIComponent(member)}` : ""}`;

  useEffect(() => {
    const waiting = new Map<string, (result: SuggestResult) => void>();
    const timers = new Map<string, ReturnType<typeof setTimeout>>();
    const giveUp = (requestId: string, ms: number, message: string) => {
      clearTimeout(timers.get(requestId));
      timers.set(requestId, setTimeout(() => {
        waiting.get(requestId)?.({ suggested: 0, skipped: [], error: message });
        waiting.delete(requestId);
        timers.delete(requestId);
      }, ms));
    };
    const listen = (e: MessageEvent<EditorMessage>) => {
      if (e.origin !== window.location.origin || e.source !== frame.current?.contentWindow) return;
      if (e.data?.type === SUGGEST_RECEIVED && e.data.requestId && waiting.has(e.data.requestId)) {
        // the editor has the edits: wait for them to be placed rather than letting the lawyer retry
        giveUp(e.data.requestId, 300_000, "The Word editor took too long to place the suggestions");
        return;
      }
      if (e.data?.type === SUGGESTED && e.data.requestId) {
        clearTimeout(timers.get(e.data.requestId));
        timers.delete(e.data.requestId);
        waiting.get(e.data.requestId)?.(e.data.result ?? { suggested: 0, skipped: [], error: "No answer from the editor" });
        waiting.delete(e.data.requestId);
        return;
      }
      if (e.data?.documentId !== documentId) return;
      if (e.data.type === "precentis-editor:dirty") setDocDirty(documentId, !!e.data.dirty);
      if (e.data.type === "precentis-editor:saved" && e.data.versionNumber != null) onSaved?.(e.data.versionNumber);
    };
    window.addEventListener("message", listen);
    const suggest = (edits: SuggestEdit[]) =>
      new Promise<SuggestResult>((resolve) => {
        const target = frame.current?.contentWindow;
        if (!target) return resolve({ suggested: 0, skipped: [], error: "The Word editor is not open for this document" });
        const requestId = crypto.randomUUID();
        waiting.set(requestId, resolve);
        target.postMessage({ type: SUGGEST, requestId, edits }, window.location.origin);
        giveUp(requestId, 20_000, "The Word editor did not answer; is it still opening?");
      });
    const unregister = registerWordEditor(documentId, suggest);
    return () => {
      unregister();
      timers.forEach(clearTimeout);
      window.removeEventListener("message", listen);
      setDocDirty(documentId, false);
    };
  }, [documentId, onSaved]);

  return <iframe ref={frame} title="Word editor" src={src} className="h-full w-full border-0 bg-paper" data-testid="genoffice-editor" />;
}

type EditorMessage = { type: string; documentId?: string; dirty?: boolean; versionNumber?: number; requestId?: string; result?: SuggestResult };
