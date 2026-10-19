import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

// Mirrors app/sharing.py (plan 21, S15): links that let someone outside the firm read documents or send files in.

export type ShareLink = {
  link_id: string; kind: "share" | "upload"; title: string; note: string; recipient: string; allow_download: boolean; has_passcode: boolean
  max_files: number | null; files_received: number; created_at: string; expires_at: string; uses: number; last_used_at: string | null
  state: "active" | "expired" | "withdrawn"; documents: { document_id: string; doc_number: number | null; title: string }[]
  folder_path: string; created_by_name?: string | null; can_withdraw?: boolean
  /** Only on the answer to making the link: the address is not stored and cannot be shown again. */
  url_path?: string
};
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });
const field = "h-9 w-full rounded-md border border-border bg-background px-2 text-sm";

function Made({ link, onClose }: { link: ShareLink; onClose: () => void }) {
  const { toast } = useApp();
  const url = `${window.location.origin}${link.url_path ?? ""}`;
  return (
    <div className="space-y-3" data-testid="share-made">
      <p className="text-sm">
        {link.kind === "upload" ? "Send this address to the person who should send you files." : "Send this address to the person who should read the documents."}
        {" "}Copy it now: for safety it is not kept and cannot be shown again.
      </p>
      <div className="flex gap-2">
        <input readOnly value={url} aria-label="The link" className={`${field} font-mono text-xs`} onFocus={(e) => e.currentTarget.select()} data-testid="share-url" />
        <Button size="sm" data-testid="share-copy"
          onClick={() => void navigator.clipboard.writeText(url).then(() => toast("Link copied"), () => toast("Select the link and copy it by hand"))}>
          Copy
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        It works until {formatDate(link.expires_at)}{link.has_passcode ? ", with the passcode you set (tell them the passcode separately)" : ""}. You can withdraw it at any time from the matter's Access tab.
      </p>
      <div className="flex justify-end"><Button size="sm" variant="outline" onClick={onClose}>Done</Button></div>
    </div>
  );
}

function useMake() {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<ShareLink | null>(null);
  const make = async (url: string, body: unknown) => {
    setBusy(true);
    setError(null);
    try {
      setMade(await apiFetch<ShareLink>(url, json("POST", body)));
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("share-links") || q.queryKey.includes("document") });
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  return { make, busy, error, made };
}

/** Share documents with someone outside the firm: how long, whether they may download, an optional passcode. */
export function ShareDialog({ documents, onClose }: { documents: { document_id: string; title: string }[]; onClose: () => void }) {
  const { make, busy, error, made } = useMake();
  const [days, setDays] = useState("7");
  const [download, setDownload] = useState(false);
  const [passcode, setPasscode] = useState("");
  const [recipient, setRecipient] = useState("");
  const [note, setNote] = useState("");
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="share-dialog">
        <DialogHeader>
          <DialogTitle>Share outside the firm</DialogTitle>
          <DialogDescription>
            {documents.length === 1 ? `“${documents[0].title}”` : `${documents.length} documents`}: a link that someone without an account can open. Every opening is recorded.
          </DialogDescription>
        </DialogHeader>
        {made ? <Made link={made} onClose={onClose} /> : (
          <form className="space-y-3 text-sm" onSubmit={(e) => {
            e.preventDefault();
            void make("/api/sharing/links", { document_ids: documents.map((d) => d.document_id), days: Number(days), allow_download: download,
              passcode: passcode.trim() || null, recipient: recipient.trim(), note: note.trim() });
          }}>
            <label className="block">Who is it for? <span className="text-muted-foreground">(for your records)</span>
              <Input className="mt-1 h-9" value={recipient} onChange={(e) => setRecipient(e.target.value)} maxLength={200} placeholder="Name or email" data-testid="share-recipient" />
            </label>
            <label className="block">A note they will see <span className="text-muted-foreground">(optional)</span>
              <Input className="mt-1 h-9" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} data-testid="share-note" />
            </label>
            <div className="flex flex-wrap items-end gap-3">
              <label className="block">Works for
                <span className="mt-1 flex items-center gap-1.5">
                  <Input className="h-9 w-20" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} data-testid="share-days" /> days
                </span>
              </label>
              <label className="block flex-1">Passcode <span className="text-muted-foreground">(optional, 6 or more characters)</span>
                <Input className="mt-1 h-9" value={passcode} onChange={(e) => setPasscode(e.target.value)} maxLength={100} autoComplete="off" data-testid="share-passcode" />
              </label>
            </div>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={download} onChange={(e) => setDownload(e.target.checked)} data-testid="share-download" />
              They may download the files (otherwise they can only read them on screen)
            </label>
            {error && <p className="text-sm text-destructive" role="alert" data-testid="share-error">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
              <Button type="submit" size="sm" disabled={busy || !Number.isInteger(Number(days))} data-testid="share-submit">{busy ? "Making the link…" : "Make the link"}</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Ask someone outside the firm for files: a link they can send files through, into a folder of this matter. */
export function RequestFilesDialog({ matterId, folder = "", onClose }: { matterId: string; folder?: string; onClose: () => void }) {
  const { make, busy, error, made } = useMake();
  const [days, setDays] = useState("7");
  const [files, setFiles] = useState("5");
  const [into, setInto] = useState(folder);
  const [recipient, setRecipient] = useState("");
  const [note, setNote] = useState("");
  const [passcode, setPasscode] = useState("");
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="request-files-dialog">
        <DialogHeader>
          <DialogTitle>Request files from outside the firm</DialogTitle>
          <DialogDescription>A link someone without an account can send files through. What they send is checked like any upload and filed on this matter.</DialogDescription>
        </DialogHeader>
        {made ? <Made link={made} onClose={onClose} /> : (
          <form className="space-y-3 text-sm" onSubmit={(e) => {
            e.preventDefault();
            void make("/api/sharing/upload-requests", { matter_id: matterId, folder_path: into.trim(), days: Number(days), max_files: Number(files),
              passcode: passcode.trim() || null, recipient: recipient.trim(), note: note.trim() });
          }}>
            <label className="block">Who are you asking?
              <Input className="mt-1 h-9" value={recipient} onChange={(e) => setRecipient(e.target.value)} maxLength={200} placeholder="Name or email" data-testid="request-recipient" />
            </label>
            <label className="block">What do you need? <span className="text-muted-foreground">(they will see this)</span>
              <Input className="mt-1 h-9" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} placeholder="e.g. Passport and proof of address" data-testid="request-note" />
            </label>
            <label className="block">File them in the folder <span className="text-muted-foreground">(optional)</span>
              <Input className="mt-1 h-9" value={into} onChange={(e) => setInto(e.target.value)} maxLength={500} placeholder="e.g. From client" data-testid="request-folder" />
            </label>
            <div className="flex flex-wrap items-end gap-3">
              <label className="block">Works for
                <span className="mt-1 flex items-center gap-1.5"><Input className="h-9 w-20" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} /> days</span>
              </label>
              <label className="block">Up to
                <span className="mt-1 flex items-center gap-1.5"><Input className="h-9 w-20" type="number" min={1} max={100} value={files} onChange={(e) => setFiles(e.target.value)} data-testid="request-max-files" /> files</span>
              </label>
              <label className="block flex-1">Passcode <span className="text-muted-foreground">(optional)</span>
                <Input className="mt-1 h-9" value={passcode} onChange={(e) => setPasscode(e.target.value)} maxLength={100} autoComplete="off" />
              </label>
            </div>
            {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
              <Button type="submit" size="sm" disabled={busy} data-testid="request-submit">{busy ? "Making the link…" : "Make the link"}</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** On a matter's Access tab: every link out of (or into) the matter, with what happened on it and a way to withdraw it. */
export function MatterShareLinks({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const links = useQuery({
    queryKey: [identityKey, "share-links", matterId],
    queryFn: () => apiFetch<{ items: ShareLink[] }>(`/api/sharing/matters/${encodeURIComponent(matterId)}/links`).then((r) => r.items),
    enabled: Boolean(identityKey),
  });
  const withdraw = async (link: ShareLink) => {
    try {
      await apiFetch(`/api/sharing/links/${encodeURIComponent(link.link_id)}`, json("DELETE"));
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("share-links") || q.queryKey.includes("document") });
      toast("Link withdrawn: it no longer works");
    } catch (err) {
      toast(firmError(err));
    }
  };
  const items = links.data ?? [];
  return (
    <section data-testid="matter-share-links">
      <SectionLabel right={canEdit ? (
        <button type="button" onClick={() => setAsking(true)} className="text-xs font-semibold text-wine hover:underline" data-testid="request-files">Request files</button>
      ) : undefined}>
        Shared outside the firm
      </SectionLabel>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No links. Share a document from its page, or request files here.</p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {items.map((l) => (
            <li key={l.link_id} className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm" data-testid="share-link">
              <span className="min-w-0">
                <span className="flex items-center gap-1.5 font-medium">
                  <Icon name={l.kind === "upload" ? "upload" : "link"} className="text-muted-foreground" style={{ fontSize: 16 }} />
                  {l.kind === "upload" ? `Request: ${l.note || l.title}` : l.title}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {[l.recipient && `for ${l.recipient}`, l.created_by_name && `by ${l.created_by_name}`,
                    l.kind === "upload" ? `${l.files_received} of ${l.max_files} files received` : `${l.uses} ${l.uses === 1 ? "opening" : "openings"}`,
                    l.kind === "share" && (l.allow_download ? "download allowed" : "read only"), l.has_passcode && "passcode",
                    l.state === "active" ? `until ${formatDate(l.expires_at)}` : l.state].filter(Boolean).join(" · ")}
                </span>
              </span>
              {l.can_withdraw && l.state === "active" && (
                <Button size="sm" variant="outline" onClick={() => void withdraw(l)} data-testid="share-withdraw">Withdraw</Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {asking && <RequestFilesDialog matterId={matterId} onClose={() => setAsking(false)} />}
    </section>
  );
}

/** On a document's page: share it, and a mark when it is out on a live link. */
export function ShareDocumentControl({ documentId, title, canShare, sharedOutside }: { documentId: string; title: string; canShare: boolean; sharedOutside?: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {!!sharedOutside && (
        <span className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs text-muted-foreground" data-testid="shared-outside-badge"
          title="Someone outside the firm can open this document through a link. Withdraw it from the matter's Access tab.">
          <Icon name="public" style={{ fontSize: 14 }} /> Shared outside ({sharedOutside})
        </span>
      )}
      {canShare && (
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="document-share">
          <Icon name="ios_share" style={{ fontSize: 16 }} /> Share outside
        </Button>
      )}
      {open && <ShareDialog documents={[{ document_id: documentId, title }]} onClose={() => setOpen(false)} />}
    </>
  );
}
