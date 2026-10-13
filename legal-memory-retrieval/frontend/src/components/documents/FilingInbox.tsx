import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { MatterPicker } from "@/components/common/MatterPicker";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

type Held = {
  inbox_id: string; received_at: string; sender_address: string; sender_name: string | null; subject: string; sent_at: string | null
  matter_id: string | null; reason: string; why: string; mine: boolean
};
type Address = { address: string | null; ready: boolean; note: string };
const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

function useInbox() {
  const { identityKey } = useApp();
  return useQuery({
    queryKey: [identityKey, "mail-inbox"],
    queryFn: () => apiFetch<{ items: Held[] }>("/api/mail/inbox").then((r) => r.items),
    enabled: Boolean(identityKey),
    refetchOnWindowFocus: "always",
  });
}

/**
 * Email that arrived at a matter address but could not be filed by itself (plan 21, S13b): shown only when there
 * is some, with the reason for each, and filed or discarded from here.
 */
export function FilingInboxNotice() {
  const inbox = useInbox();
  const [open, setOpen] = useState(false);
  const count = inbox.data?.length ?? 0;
  if (!count && !open) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid="filing-inbox-notice"
        className="flex w-full items-center gap-2 rounded-md border border-border bg-secondary/50 px-3 py-2 text-left text-sm hover:bg-secondary">
        <Icon name="mark_email_unread" className="text-wine" style={{ fontSize: 18 }} />
        <span className="flex-1">{count} {count === 1 ? "email is" : "emails are"} waiting to be filed</span>
        <span className="text-xs font-semibold text-wine">Review</span>
      </button>
      {open && <FilingInboxDialog items={inbox.data ?? []} onClose={() => setOpen(false)} />}
    </>
  );
}

function FilingInboxDialog({ items, onClose }: { items: Held[]; onClose: () => void }) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const act = async (id: string, fn: () => Promise<unknown>, done: string) => {
    setBusy(id);
    try {
      await fn();
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("mail-inbox") || q.queryKey.includes("documents") });
      toast(done);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(null);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl" data-testid="filing-inbox">
        <DialogHeader>
          <DialogTitle>Email waiting to be filed</DialogTitle>
          <DialogDescription>
            These arrived at a matter address but were not filed, for the reason shown. File each on a matter you can add documents to, or discard it.
          </DialogDescription>
        </DialogHeader>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground" data-testid="filing-inbox-empty">Nothing is waiting.</p>
        ) : (
          <ul className="divide-y divide-border">
            {items.map((m) => (
              <li key={m.inbox_id} className="space-y-2 py-3 text-sm" data-testid="filing-inbox-item">
                <div>
                  <span className="block font-medium">{m.subject || "(no subject)"}</span>
                  <span className="block text-xs text-muted-foreground">
                    {m.sender_name ?? m.sender_address ?? "Unknown sender"} · received {formatDate(m.received_at)}
                  </span>
                  <span className="block text-xs text-destructive" data-testid="filing-inbox-why">{m.why}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <div className="min-w-56 flex-1">
                    <MatterPicker value={target[m.inbox_id] ?? m.matter_id ?? null} testId="filing-inbox-matter"
                      onChange={(matter) => setTarget((t) => ({ ...t, [m.inbox_id]: matter?.matter_id ?? "" }))} />
                  </div>
                  <Button size="sm" disabled={busy === m.inbox_id || !(target[m.inbox_id] ?? m.matter_id)} data-testid="filing-inbox-file"
                    onClick={() => void act(m.inbox_id, () => apiFetch(`/api/mail/inbox/${encodeURIComponent(m.inbox_id)}/file`, json({ matter_id: target[m.inbox_id] ?? m.matter_id })), "Email filed")}>
                    File
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy === m.inbox_id} data-testid="filing-inbox-discard"
                    onClick={() => void act(m.inbox_id, () => apiFetch(`/api/mail/inbox/${encodeURIComponent(m.inbox_id)}/discard`, json({ reason: "" })), "Email discarded")}>
                    Discard
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** A matter's own email address, with one click to copy it. Says so plainly when the firm has not set filing by email up. */
export function MatterFilingAddress({ matterId }: { matterId: string }) {
  const { identityKey, toast } = useApp();
  const address = useQuery({
    queryKey: [identityKey, "matter", matterId, "filing-address"],
    queryFn: () => apiFetch<Address>(`/api/mail/matters/${encodeURIComponent(matterId)}/address`),
    enabled: Boolean(identityKey),
    staleTime: 5 * 60_000,
  });
  if (!address.data?.ready || !address.data.address) return null;
  const value = address.data.address;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-secondary/40 px-3 py-2 text-sm" data-testid="matter-filing-address">
      <Icon name="alternate_email" className="text-muted-foreground" style={{ fontSize: 18 }} />
      <span className="min-w-0 flex-1">
        <span className="block break-all font-mono text-xs" data-testid="matter-filing-address-value">{value}</span>
        <span className="block text-xs text-muted-foreground">{address.data.note}</span>
      </span>
      <Button size="sm" variant="outline" className="h-7" data-testid="matter-filing-address-copy"
        onClick={() => void navigator.clipboard.writeText(value).then(() => toast("Address copied"), () => toast("Copy it by hand: the browser would not"))}>
        Copy
      </Button>
    </div>
  );
}
