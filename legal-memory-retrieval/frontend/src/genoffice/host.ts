/**
 * The DMS side of the Word editor (GenOffice's Docs editor, plan: replace Folio). One page edits one document:
 * it holds the edit lock, keeps a draft while the lawyer works, and saves each "Save" as the document's next version.
 * The editor itself only knows a path; for us that path is `precentis://<document id>`.
 */
import { authHeaders, setIdentity } from "@/api/client";
import {
  acquireLock,
  deleteDocxDraft,
  editConflict,
  editErrorMessage,
  getDocxDraft,
  getDocxDraftInfo,
  getEditModel,
  heartbeatLock,
  putDocxDraft,
  releaseLock,
  releaseLockOnUnload,
  saveDocx,
  type EditModel,
} from "@/api/editor";

export const SCHEME = "precentis://";
const HEARTBEAT_MS = 60_000;

export type HostState = {
  documentId: string;
  model: EditModel;
  /** this page holds the edit lock; without it the document is read-only */
  haveLock: boolean;
  lockedBy: string | null;
  /** the bytes the editor opens: the base version, or the lawyer's newer draft */
  bytes: ArrayBuffer;
  fromDraft: boolean;
};

/** Messages to the Precentis page that holds this editor in an iframe. */
export type HostMessage =
  | { type: "precentis-editor:ready"; documentId: string; readOnly: boolean }
  | { type: "precentis-editor:dirty"; documentId: string; dirty: boolean }
  | { type: "precentis-editor:saved"; documentId: string; versionNumber: number }
  | { type: "precentis-editor:error"; documentId: string; message: string };

export function tell(message: HostMessage): void {
  if (window.parent !== window) window.parent.postMessage(message, window.location.origin);
}

export class EditorHost {
  state: HostState | null = null;
  private heartbeat: number | undefined;
  private saveNote = "";

  constructor(readonly documentId: string) {}

  static fromLocation(): EditorHost {
    const q = new URLSearchParams(window.location.search);
    // Local development without sign-in names the member like the main app's persona switcher.
    const member = q.get("member");
    if (member) setIdentity({ memberId: member });
    const id = q.get("doc");
    if (!id) throw new Error("No document was named for the editor.");
    return new EditorHost(id);
  }

  get path(): string {
    return SCHEME + this.documentId;
  }

  get readOnly(): boolean {
    return !this.state?.haveLock;
  }

  /** The note the next save carries (set from the Precentis save prompt). */
  setSaveNote(note: string): void {
    this.saveNote = note;
  }

  async open(): Promise<HostState> {
    const model = await getEditModel(this.documentId);
    if (model.mode !== "docx") throw new Error("Only Word documents open in the Word editor.");
    let haveLock = false;
    let lockedBy: string | null = null;
    if (model.editable) {
      try {
        await acquireLock(this.documentId);
        haveLock = true;
      } catch (err) {
        const conflict = editConflict(err);
        if (conflict?.reason === "held_by_you_elsewhere") {
          await acquireLock(this.documentId, { takeover: true });
          haveLock = true;
        } else {
          lockedBy = conflict?.lock?.name ?? editErrorMessage(err);
        }
      }
    }
    let bytes: ArrayBuffer | null = null;
    let fromDraft = false;
    if (haveLock) {
      const draft = await getDocxDraftInfo(this.documentId).catch(() => null);
      if (draft?.current) {
        bytes = await getDocxDraft(this.documentId);
        fromDraft = true;
      }
    }
    if (!bytes) {
      const res = await fetch(
        `/api/documents/${encodeURIComponent(this.documentId)}/download?version_id=${encodeURIComponent(model.base_version_id)}&for_word=true`,
        { headers: authHeaders(), credentials: "same-origin" },
      );
      if (!res.ok) throw new Error(`The Word file could not be opened (HTTP ${res.status}).`);
      bytes = await res.arrayBuffer();
    }
    this.state = { documentId: this.documentId, model, haveLock, lockedBy, bytes, fromDraft };
    if (haveLock) {
      this.heartbeat = window.setInterval(() => void heartbeatLock(this.documentId).catch(() => this.lostLock()), HEARTBEAT_MS);
      window.addEventListener("pagehide", () => releaseLockOnUnload(this.documentId));
    }
    tell({ type: "precentis-editor:ready", documentId: this.documentId, readOnly: !haveLock });
    return this.state;
  }

  private lostLock(): void {
    if (!this.state) return;
    this.state.haveLock = false;
    window.clearInterval(this.heartbeat);
    tell({ type: "precentis-editor:error", documentId: this.documentId,
           message: "Someone else is editing this document now. Your unsaved changes are kept as a draft." });
  }

  /** A deliberate save: the next version of the document. */
  async save(data: ArrayBuffer): Promise<{ ok: boolean; error?: string }> {
    const s = this.state;
    if (!s?.haveLock) return { ok: false, error: "This document is open read-only." };
    try {
      const out = await saveDocx(this.documentId, data, { baseVersionId: s.model.base_version_id, note: this.saveNote.trim() || undefined });
      this.saveNote = "";
      await deleteDocxDraft(this.documentId).catch(() => undefined);
      s.model = await getEditModel(this.documentId);   // the saved version is the new base
      tell({ type: "precentis-editor:saved", documentId: this.documentId, versionNumber: out.version_number });
      tell({ type: "precentis-editor:dirty", documentId: this.documentId, dirty: false });
      return { ok: true };
    } catch (err) {
      return { ok: false, error: editErrorMessage(err) };
    }
  }

  /** Autosave and crash recovery: a draft, never a version. */
  async draft(data: ArrayBuffer): Promise<{ ok: boolean; error?: string }> {
    const s = this.state;
    if (!s?.haveLock) return { ok: false, error: "This document is open read-only." };
    try {
      await putDocxDraft(this.documentId, data, s.model.base_version_id);
      return { ok: true };
    } catch (err) {
      return { ok: false, error: editErrorMessage(err) };
    }
  }

  dirty(dirty: boolean): void {
    tell({ type: "precentis-editor:dirty", documentId: this.documentId, dirty });
  }

  async close(): Promise<void> {
    window.clearInterval(this.heartbeat);
    if (this.state?.haveLock) await releaseLock(this.documentId).catch(() => undefined);
  }
}
