import { lazy, Suspense, useEffect } from "react";
import { devMemberId } from "@/api/client";
import { useSurface } from "@/api/surface";
import { setDocDirty } from "@/lib/dirtyDocs";

const FullWordEditor = lazy(() => import("@/components/editor/FullWordEditor").then((m) => ({ default: m.FullWordEditor })));

/**
 * The Word editor for one document. With the deployment's `genoffice_editor` switch on it is GenOffice's Docs editor
 * (its own page, /ui/editor/word.html, framed here: it brings its own styles and window-wide state); otherwise Folio.
 */
export function WordEditor({ documentId, onSaved }: { documentId: string; onSaved?: (versionNumber: number) => void }) {
  const surface = useSurface();
  if (!surface.genoffice_editor) {
    return (
      <Suspense fallback={<p className="p-6 text-sm text-muted-foreground">Opening the editor…</p>}>
        <FullWordEditor documentId={documentId} onSaved={onSaved} />
      </Suspense>
    );
  }
  return <GenOfficeFrame documentId={documentId} onSaved={onSaved} />;
}

type EditorMessage = { type: string; documentId?: string; dirty?: boolean; versionNumber?: number };

function GenOfficeFrame({ documentId, onSaved }: { documentId: string; onSaved?: (versionNumber: number) => void }) {
  const member = devMemberId();
  const src = `/ui/editor/word.html?doc=${encodeURIComponent(documentId)}${member ? `&member=${encodeURIComponent(member)}` : ""}`;
  useEffect(() => {
    const listen = (e: MessageEvent<EditorMessage>) => {
      if (e.origin !== window.location.origin || e.data?.documentId !== documentId) return;
      if (e.data.type === "precentis-editor:dirty") setDocDirty(documentId, !!e.data.dirty);
      if (e.data.type === "precentis-editor:saved" && e.data.versionNumber != null) onSaved?.(e.data.versionNumber);
    };
    window.addEventListener("message", listen);
    return () => {
      window.removeEventListener("message", listen);
      setDocDirty(documentId, false);
    };
  }, [documentId, onSaved]);
  return <iframe title="Word editor" src={src} className="h-full w-full border-0 bg-paper" data-testid="genoffice-editor" />;
}
