import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { archiveDocument, firmError } from "@/api/firm";
import { useDocumentPlaces } from "@/api/workspaces";
import { useMatter } from "@/api/resources";
import { Field, fieldControl } from "@/components/common/Field";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";

/** May this person move the document to the trash? Matter documents: manage on the matter; others: manage where they live. */
export function useCanArchive(documentId: string, matterId?: string | null): boolean {
  const matter = useMatter(matterId ?? "");
  const places = useDocumentPlaces(documentId, !matterId);
  return (matterId ? matter.data?.my_level : places.data?.my_level) === "manage";
}

/**
 * Move a document to the trash (hide it for everyone; an administrator can restore it, and so can the person who did
 * it). Without ``open`` it shows its own button; with it, a menu item opens the dialog.
 */
export function ArchiveDocument({ documentId, matterId, title, open: controlled, onOpenChange }: {
  documentId: string; matterId?: string | null; title: string; open?: boolean; onOpenChange?: (open: boolean) => void;
}) {
  const allowed = useCanArchive(documentId, matterId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const [own, setOwn] = useState(false);
  const open = controlled ?? own;
  const setOpen = (v: boolean) => (onOpenChange ? onOpenChange(v) : setOwn(v));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!allowed) return null;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await archiveDocument(documentId, reason);
      toast(`“${title}” moved to the trash`);
      await queryClient.invalidateQueries();
      navigate("/documents");
    } catch (err) {
      setError(firmError(err));
      setBusy(false);
    }
  };

  return (
    <>
      {controlled === undefined && (
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)} data-testid="document-archive">
          <Icon name="delete" style={{ fontSize: 16 }} /> Move to trash
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-md" data-testid="archive-dialog">
          <DialogHeader>
            <DialogTitle>Move “{title}” to the trash?</DialogTitle>
            <DialogDescription>It disappears from lists, search and answers for everyone. Nothing is deleted: you or an administrator can restore it.</DialogDescription>
          </DialogHeader>
          <Field label="Why is it being moved to the trash? (recorded)" error={error}>
            {(p) => <textarea {...p} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={500} className={fieldControl} data-testid="archive-reason" />}
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="destructive" disabled={busy || reason.trim().length < 3} onClick={submit} data-testid="archive-confirm">Move to trash</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
