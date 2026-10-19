import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { cancelCheckout, checkOut, releaseCheckout, sendVersion, useCheckout, type CheckoutStatus } from "@/api/checkout";
import { editErrorMessage } from "@/api/editor";
import { ACCEPTED_TYPES, fileProblem, isZip } from "@/api/uploads";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

/**
 * Check-out and check-in on a document's page (plan 21, S9).
 *
 * Nobody has it: "Check out" (claim it, then edit the downloaded file) and "New version" (upload one now).
 * You have it: "Check in" (the edited file becomes the next version) or give the check-out up.
 * Someone else has it: who and since when; those who manage the matter can release it, with a reason.
 */
/**
 * part="actions": check out, new version, or check in (yours). part="notice": someone else holds it — a sentence under the
 * title with Release for those who may, instead of a chip among the buttons.
 */
export function CheckOutControl({ documentId, onDownload, part = "actions" }: { documentId: string; onDownload?: () => void; part?: "actions" | "notice" }) {
  const { toast } = useApp();
  const status = useCheckout(documentId);
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [releasing, setReleasing] = useState(false);
  const s = status.data;
  if (!s || !(s.can_edit || s.checkout)) return null;

  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(documentId) });
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await fn();
      await refresh();
      toast(done);
    } catch (err) {
      toast(editErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const held = s.checkout;

  if (part === "notice" && held && s.mine) {
    return (
      <p className={`mt-1 text-xs ${held.overdue ? "text-destructive" : "text-muted-foreground"}`} data-testid="checkout-badge" title={held.note || undefined}>
        <Icon name="lock" className="mr-1 align-[-2px]" style={{ fontSize: 14 }} aria-hidden />
        Checked out to you {held.overdue ? `and due back ${formatDate(held.due_at)}` : `until ${formatDate(held.due_at)}`}. Others can read it; check it in when you are done.
      </p>
    );
  }
  if (part === "notice") {
    if (!held || s.mine) return null;
    return (
      <p className={`mt-1 text-xs ${held.overdue ? "text-destructive" : "text-muted-foreground"}`} data-testid="checkout-badge" title={held.note || undefined}>
        <Icon name="lock" className="mr-1 align-[-2px]" style={{ fontSize: 14 }} aria-hidden />
        {held.name} has it checked out {held.overdue ? `and it was due back ${formatDate(held.due_at)}` : `until ${formatDate(held.due_at)}`}.{s.can_edit ? " You can read it; changes wait until it is checked in." : ""}
        {s.can_release && (
          <button type="button" className="ml-2 font-semibold text-wine hover:underline" disabled={busy} onClick={() => setReleasing(true)} data-testid="document-release-check-out">
            Release…
          </button>
        )}
        {releasing && <ReleaseDialog documentId={documentId} holder={held.name} onClose={() => setReleasing(false)} onDone={refresh} />}
      </p>
    );
  }
  if (held && !s.mine) return null;

  return (
    <>
      {!held && s.can_check_out && (
        <Button
          type="button" size="sm" variant="outline" disabled={busy} data-testid="document-check-out"
          title="Claim this document while you work on it. Others can read it but cannot save a new version."
          onClick={() => void act(async () => { await checkOut(documentId, ""); onDownload?.(); }, "Checked out to you. Edit the downloaded file, then check it in.")}
        >
          <Icon name="lock" style={{ fontSize: 16 }} /> Check out
        </Button>
      )}
      {!held && s.can_edit && (
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setSending(true)} data-testid="document-new-version">
          <Icon name="upload_file" style={{ fontSize: 16 }} /> New version
        </Button>
      )}
      {held && s.mine && (
        <>
          <Button type="button" size="sm" disabled={busy} onClick={() => setSending(true)} data-testid="document-check-in">
            <Icon name="lock_open" style={{ fontSize: 16 }} /> Check in
          </Button>
          <Button type="button" size="sm" variant="ghost" disabled={busy} data-testid="document-cancel-check-out"
            title="Give the document back without a new version"
            onClick={() => void act(() => cancelCheckout(documentId), "Check-out cancelled. Nothing was changed.")}>
            Cancel check-out
          </Button>
        </>
      )}
      {held && s.can_release && (
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setReleasing(true)} data-testid="document-release-check-out">
          Release
        </Button>
      )}
      {sending && <SendVersionDialog documentId={documentId} status={s} onClose={() => setSending(false)} onDone={refresh} />}
      {releasing && held && <ReleaseDialog documentId={documentId} holder={held.name} onClose={() => setReleasing(false)} onDone={refresh} />}
    </>
  );
}

function SendVersionDialog({ documentId, status, onClose, onDone }: { documentId: string; status: CheckoutStatus; onClose: () => void; onDone: () => Promise<unknown> }) {
  const { toast } = useApp();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [keep, setKeep] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const checkedOut = status.mine;
  const problem = file ? (isZip(file) ? "Choose the document itself, not a zip." : fileProblem(file)) : null;
  const ready = !!file && !problem && (!status.note_required || note.trim().length > 0);
  // Say why the button waits, in words, next to it.
  const waiting = busy || ready ? null : !file ? "Choose the edited file first." : problem ? null : "Say what changed to continue.";

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const v = await sendVersion(documentId, file, { note: note.trim(), keep, checkedOut });
      await onDone();
      toast(checkedOut && !keep ? `Checked in as version ${v.version_number}` : `Saved as version ${v.version_number}`);
      onClose();
    } catch (err) {
      setError(editErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="send-version-dialog">
        <DialogHeader>
          <DialogTitle>{checkedOut ? "Check in" : "New version"}</DialogTitle>
          <DialogDescription>
            The file you choose becomes the next version. Earlier versions stay in the history.
          </DialogDescription>
        </DialogHeader>
        <input ref={input} type="file" accept={ACCEPTED_TYPES} className="hidden" data-testid="send-version-file"
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); e.target.value = ""; }} />
        <button type="button" onClick={() => input.current?.click()}
          className="flex w-full items-center gap-2 rounded-md border border-dashed border-border px-3 py-3 text-left text-sm hover:bg-secondary">
          <Icon name="upload_file" className="text-muted-foreground" />
          <span className="min-w-0 flex-1 truncate">{file ? file.name : "Choose the edited file"}</span>
        </button>
        {problem && <p className="text-sm text-destructive">{problem}</p>}
        <label className="block text-sm">
          <span className="mb-1 block font-medium">What changed?{status.note_required ? " (required by the firm)" : " (optional)"}</span>
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} aria-required={status.note_required || undefined}
            placeholder={status.note_required ? "A few words, for the next person to read" : undefined}
            className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-ring"
            data-testid="send-version-note" />
        </label>
        {checkedOut && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} data-testid="send-version-keep" />
            Keep it checked out to me (I am still working on it)
          </label>
        )}
        {error && <p className="text-sm text-destructive" role="alert" data-testid="send-version-error">{error}</p>}
        <div className="flex items-center justify-end gap-2">
          {waiting && <span className="mr-auto text-xs text-muted-foreground" data-testid="send-version-waiting">{waiting}</span>}
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button size="sm" onClick={() => void submit()} disabled={busy || !ready} data-testid="send-version-submit">
            {busy ? "Saving…" : checkedOut ? "Check in" : "Save version"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ReleaseDialog({ documentId, holder, onClose, onDone }: { documentId: string; holder: string; onClose: () => void; onDone: () => Promise<unknown> }) {
  const { toast } = useApp();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await releaseCheckout(documentId, reason.trim());
      await onDone();
      toast(`Check-out by ${holder} released`);
      onClose();
    } catch (err) {
      setError(editErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="release-dialog">
        <DialogHeader>
          <DialogTitle>Release {holder}'s check-out?</DialogTitle>
          <DialogDescription>
            Anything {holder} changed in their own copy is not here and will not be saved by this. The reason is recorded.
          </DialogDescription>
        </DialogHeader>
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={500} placeholder="Why is it being released?"
          className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-ring"
          data-testid="release-reason" />
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button size="sm" onClick={() => void submit()} disabled={busy || reason.trim().length < 3} data-testid="release-confirm">
            {busy ? "Releasing…" : "Release"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
