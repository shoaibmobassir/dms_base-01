import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  PROVIDER_LABEL,
  disconnectMailbox,
  linkFolder,
  startMailbox,
  syncFolder,
  unlinkFolder,
  useMailFolders,
  useMailboxes,
  useMatterFolderLinks,
  type Mailbox,
  type Provider,
} from "@/api/connectors";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("connectors") });
}

function errorText(err: unknown) {
  if (err && typeof err === "object" && "message" in err) return String((err as { message: string }).message);
  return "That did not work";
}

const STATUS: Record<Mailbox["status"], { label: string; tone: string }> = {
  pending: { label: "Waiting for sign-in", tone: "text-muted-foreground" },
  connected: { label: "Connected", tone: "text-success" },
  error: { label: "Needs connecting again", tone: "text-destructive" },
  disconnected: { label: "Disconnected", tone: "text-muted-foreground" },
};

/**
 * Settings → Your mailboxes. Connecting opens the sign-in page of Microsoft or Google (through the firm's Nango) in a
 * new window; this list notices when the connection is made. Disconnecting stops every folder link of that mailbox and
 * removes nothing that was filed.
 */
export function MyMailboxes() {
  const { toast } = useApp();
  const refresh = useRefresh();
  const boxes = useMailboxes();
  const [waiting, setWaiting] = useState(false);
  // While a sign-in window is open, look for the new connection every few seconds.
  useEffect(() => {
    if (!waiting) return;
    const t = window.setInterval(() => void boxes.refetch(), 3000);
    const stop = window.setTimeout(() => setWaiting(false), 5 * 60 * 1000);
    return () => {
      window.clearInterval(t);
      window.clearTimeout(stop);
    };
  }, [waiting, boxes]);
  useEffect(() => {
    if (waiting && boxes.data?.items.some((b) => b.status === "connected" && b.connected_at && Date.now() - Date.parse(b.connected_at) < 10 * 60 * 1000)) {
      setWaiting(false);
      toast("Mailbox connected");
    }
  }, [boxes.data, waiting, toast]);

  const connect = async (provider: Provider) => {
    try {
      const made = await startMailbox(provider);
      window.open(made.connect_link, "precentis-connect", "width=520,height=720");
      setWaiting(true);
      void refresh();
    } catch (err) {
      toast(errorText(err));
    }
  };
  const items = (boxes.data?.items ?? []).filter((b) => b.status !== "pending" || waiting);
  return (
    <section className="max-w-2xl" id="mailboxes" data-testid="settings-mailboxes">
      <SectionLabel>Your mailboxes</SectionLabel>
      <p className="mb-4 text-sm text-muted-foreground">
        Connect your mailbox, then link a folder to a matter from the matter's Email tab. Messages that land in the folder are filed
        into the matter as you, once each, and marked “Filed in Precentis” in your mailbox. Nothing is deleted from your mailbox.
      </p>
      {boxes.data && !boxes.data.nango && (
        <p className="mb-4 rounded-md border border-border bg-secondary/40 px-3 py-2 text-sm text-muted-foreground" data-testid="mailboxes-not-set-up">
          Mailbox connections are not set up yet. Your administrator has to connect the firm's Microsoft or Google account first; ask them to open Admin → Integrations.
        </p>
      )}
      <ul className="divide-y divide-border rounded-lg border border-border" data-testid="mailbox-list">
        {items.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">No mailbox connected.</li>}
        {items.map((b) => (
          <li key={b.connection_id} className="flex items-center gap-3 px-4 py-3" data-testid="mailbox-row">
            <Icon name="mail" className="text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{b.mailbox_address ?? PROVIDER_LABEL[b.provider]}</div>
              <div className="text-xs text-muted-foreground">
                {PROVIDER_LABEL[b.provider]} · <span className={STATUS[b.status].tone}>{STATUS[b.status].label}</span>
                {b.links > 0 && ` · ${b.links} ${b.links === 1 ? "folder" : "folders"} linked`}
                {b.error && ` · ${b.error}`}
              </div>
            </div>
            {b.status !== "pending" && (
              <Button size="sm" variant="ghost" onClick={() => void disconnectMailbox(b.connection_id).then(refresh, (e) => toast(errorText(e)))}>
                Disconnect
              </Button>
            )}
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => void connect("microsoft")} disabled={boxes.data?.nango === false} data-testid="connect-microsoft">
          <Icon name="add" style={{ fontSize: 16 }} /> Connect Outlook
        </Button>
        <Button size="sm" variant="outline" onClick={() => void connect("google")} disabled={boxes.data?.nango === false} data-testid="connect-google">
          <Icon name="add" style={{ fontSize: 16 }} /> Connect Gmail
        </Button>
        {waiting && <span className="self-center text-xs text-muted-foreground">Finish signing in in the window that opened…</span>}
      </div>
    </section>
  );
}

/** Matter → Email: the mail folders that file into this matter, and linking one of yours. */
export function MatterMailFolders({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const { toast } = useApp();
  const refresh = useRefresh();
  const links = useMatterFolderLinks(matterId);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const items = links.data ?? [];
  if (!canEdit && items.length === 0) return null;
  const sync = async (id: string) => {
    setBusy(id);
    try {
      const r = await syncFolder(id);
      toast(r.error ? r.error : r.filed ? `Filed ${r.filed} new ${r.filed === 1 ? "message" : "messages"}` : "Nothing new in the folder");
      void refresh();
    } catch (err) {
      toast(errorText(err));
    } finally {
      setBusy(null);
    }
  };
  return (
    <section className="rounded-lg border border-border bg-card p-4" data-testid="matter-mail-folders">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold">Mail folders filing here</h3>
        {canEdit && (
          <button type="button" onClick={() => setAdding(true)} className="text-xs font-semibold text-wine hover:underline" data-testid="link-mail-folder">
            Link a mail folder
          </button>
        )}
      </div>
      {items.length === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground">
          Link an Outlook folder or a Gmail label: what you put there is filed here automatically.
        </p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {items.map((l) => (
            <li key={l.link_id} className="flex flex-wrap items-center gap-3 py-2 text-sm" data-testid="mail-folder-link">
              <Icon name="folder" className="text-muted-foreground" style={{ fontSize: 18 }} />
              <div className="min-w-0 flex-1">
                <div className="truncate">
                  {l.folder_name} <span className="text-muted-foreground">· {l.mailbox_address ?? PROVIDER_LABEL[l.provider]}</span>
                </div>
                <div className={cn("text-xs", l.last_error ? "text-destructive" : "text-muted-foreground")}>
                  {l.last_error ??
                    `Linked by ${l.created_by_name} · ${l.filed_count} filed · ${l.last_synced_at ? `last checked ${formatDateTime(l.last_synced_at)}` : "not checked yet"}`}
                </div>
              </div>
              {canEdit && (
                <Button size="sm" variant="ghost" disabled={busy === l.link_id} onClick={() => void sync(l.link_id)} data-testid="mail-folder-sync">
                  {busy === l.link_id ? "Checking…" : "Sync now"}
                </Button>
              )}
              {(l.mine || canEdit) && (
                <Button size="sm" variant="ghost" onClick={() => void unlinkFolder(l.link_id).then(refresh, (e) => toast(errorText(e)))}>
                  Unlink
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {adding && <LinkFolderDialog matterId={matterId} onClose={() => setAdding(false)} onDone={() => void refresh()} />}
    </section>
  );
}

function LinkFolderDialog({ matterId, onClose, onDone }: { matterId: string; onClose: () => void; onDone: () => void }) {
  const { toast } = useApp();
  const boxes = useMailboxes();
  const connected = (boxes.data?.items ?? []).filter((b) => b.status === "connected");
  const [connection, setConnection] = useState<string | null>(null);
  const chosen = connection ?? connected[0]?.connection_id ?? null;
  const folders = useMailFolders(chosen);
  const [folder, setFolder] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const picked = folders.data?.find((f) => f.id === folder);
  const save = async () => {
    if (!chosen || !picked) return;
    setSaving(true);
    try {
      await linkFolder({ connection_id: chosen, folder_id: picked.id, folder_name: picked.path, matter_id: matterId });
      toast(`“${picked.path}” now files into this matter`);
      onDone();
      onClose();
    } catch (err) {
      toast(errorText(err));
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-lg" data-testid="link-folder-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Link a mail folder</DialogTitle>
          <DialogDescription>Messages in the folder are filed into this matter as you, now and as they arrive.</DialogDescription>
        </DialogHeader>
        {boxes.isPending ? (
          <p className="text-sm text-muted-foreground">Loading your mailboxes…</p>
        ) : connected.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Connect your mailbox first, in <a className="text-wine hover:underline" href="/ui/settings#mailboxes">Settings → Your mailboxes</a>.
          </p>
        ) : (
          <div className="space-y-4">
            {connected.length > 1 && (
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Mailbox</span>
                <select className="w-full rounded-md border border-border bg-card px-2.5 py-2" value={chosen ?? ""} onChange={(e) => { setConnection(e.target.value); setFolder(""); }}>
                  {connected.map((b) => <option key={b.connection_id} value={b.connection_id}>{b.mailbox_address ?? PROVIDER_LABEL[b.provider]}</option>)}
                </select>
              </label>
            )}
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Folder</span>
              {folders.isPending ? (
                <span className="text-muted-foreground">Reading your folders…</span>
              ) : folders.isError ? (
                <span className="text-destructive">{errorText(folders.error)}</span>
              ) : (
                <select className="w-full rounded-md border border-border bg-card px-2.5 py-2" value={folder} onChange={(e) => setFolder(e.target.value)} data-testid="link-folder-choice">
                  <option value="">Choose a folder…</option>
                  {(folders.data ?? []).map((f) => (
                    <option key={f.id} value={f.id}>{f.path}{f.count != null ? ` (${f.count})` : ""}</option>
                  ))}
                </select>
              )}
            </label>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={onClose}>Cancel</Button>
              <Button onClick={() => void save()} disabled={!picked || saving} data-testid="link-folder-save">
                {saving ? "Linking…" : "Link folder"}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
