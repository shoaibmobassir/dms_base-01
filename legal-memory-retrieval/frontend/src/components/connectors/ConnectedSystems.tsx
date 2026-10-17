import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  disconnectApp,
  importFromApp,
  startApp,
  useApps,
  useBrowse,
  useCatalog,
  type AppConnection,
  type CatalogItem,
  type ImportOutcome,
  type SourceItem,
} from "@/api/connectors";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { MatterPicker } from "@/components/common/MatterPicker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("connectors") });
}

function errorText(err: unknown) {
  if (err && typeof err === "object" && "message" in err) return String((err as { message: string }).message);
  return "That did not work";
}

const STATUS: Record<AppConnection["status"], { label: string; tone: string }> = {
  pending: { label: "Waiting for sign-in", tone: "text-muted-foreground" },
  connected: { label: "Connected", tone: "text-success" },
  error: { label: "Needs connecting again", tone: "text-destructive" },
  disconnected: { label: "Disconnected", tone: "text-muted-foreground" },
};

const OUTCOME: Record<ImportOutcome["outcome"], { label: string; tone: string }> = {
  imported: { label: "Brought in", tone: "text-success" },
  already_imported: { label: "Already in this matter", tone: "text-muted-foreground" },
  failed: { label: "Could not be fetched", tone: "text-destructive" },
  refused: { label: "Not accepted", tone: "text-destructive" },
};

/**
 * Settings → Connected systems. Document systems (iManage, NetDocuments, SharePoint, Box, Google Drive, Dropbox, Egnyte)
 * are connected once through the firm's Nango; the person then browses them as themselves and brings chosen files into a
 * matter they can add to. Nothing is written back to the other system. The rest of the firm's list is shown with what it
 * would take, so nobody has to guess what is and is not connected.
 */
export function ConnectedSystems() {
  const { toast } = useApp();
  const refresh = useRefresh();
  const catalog = useCatalog();
  const apps = useApps();
  const [waiting, setWaiting] = useState(false);
  const [browsing, setBrowsing] = useState<AppConnection | null>(null);

  useEffect(() => {
    if (!waiting) return;
    const t = window.setInterval(() => void apps.refetch(), 3000);
    const stop = window.setTimeout(() => setWaiting(false), 5 * 60 * 1000);
    return () => {
      window.clearInterval(t);
      window.clearTimeout(stop);
    };
  }, [waiting, apps]);
  useEffect(() => {
    if (waiting && apps.data?.some((a) => a.status === "connected" && a.connected_at && Date.now() - Date.parse(a.connected_at) < 10 * 60 * 1000)) {
      setWaiting(false);
      toast("Connected");
      void refresh();
    }
  }, [apps.data, waiting, toast, refresh]);

  const connect = async (key: string) => {
    try {
      const made = await startApp(key);
      window.open(made.connect_link, "precentis-connect", "width=520,height=720");
      setWaiting(true);
      void refresh();
    } catch (err) {
      toast(errorText(err));
    }
  };

  const mine = (apps.data ?? []).filter((a) => a.status !== "pending" || waiting);
  const items = catalog.data?.items ?? [];
  return (
    <section className="max-w-2xl" id="systems" data-testid="settings-systems">
      <SectionLabel>Connected systems</SectionLabel>
      <p className="mb-4 text-sm text-muted-foreground">
        Connect a document system once, then bring files from it into a matter. You see only what your own account there can see, and
        nothing is written back.
      </p>
      {catalog.data && !catalog.data.nango && (
        <p className="mb-4 rounded-md border border-border bg-secondary/40 px-3 py-2 text-sm text-muted-foreground" data-testid="systems-not-set-up">
          Connections are not set up on this server yet. Your administrator connects the firm's Nango first.
        </p>
      )}
      <ul className="divide-y divide-border rounded-lg border border-border" data-testid="system-list">
        {mine.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">No system connected.</li>}
        {mine.map((a) => (
          <li key={a.connection_id} className="flex items-center gap-3 px-4 py-3" data-testid="system-row">
            <Icon name="cloud_sync" className="text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{a.label}</div>
              <div className="text-xs text-muted-foreground">
                <span className={STATUS[a.status].tone}>{STATUS[a.status].label}</span>
                {a.error && ` · ${a.error}`}
              </div>
            </div>
            {a.status === "connected" && (
              <Button size="sm" variant="outline" onClick={() => setBrowsing(a)} data-testid="system-browse">
                Browse and bring in
              </Button>
            )}
            {a.status === "error" && (
              <Button size="sm" variant="outline" onClick={() => void connect(a.connector)}>
                Connect again
              </Button>
            )}
            {a.status !== "pending" && (
              <Button size="sm" variant="ghost" onClick={() => void disconnectApp(a.connection_id).then(refresh, (e) => toast(errorText(e)))}>
                Disconnect
              </Button>
            )}
          </li>
        ))}
      </ul>
      {waiting && <p className="mt-2 text-xs text-muted-foreground">Finish signing in in the window that opened…</p>}

      <div className="mt-6 space-y-5" data-testid="system-catalogue">
        {(catalog.data?.categories ?? []).map((cat) => {
          const entries = items.filter((i) => i.category === cat.key);
          if (entries.length === 0) return null;
          return (
            <div key={cat.key}>
              <h3 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">{cat.label}</h3>
              <ul className="divide-y divide-border rounded-lg border border-border">
                {entries.map((e) => (
                  <CatalogRow key={e.key} entry={e} callback={catalog.data?.callback_url ?? null} onConnect={() => void connect(e.key)} />
                ))}
              </ul>
            </div>
          );
        })}
      </div>
      {browsing && <SystemBrowser connection={browsing} onClose={() => setBrowsing(null)} />}
    </section>
  );
}

function CatalogRow({ entry, callback, onConnect }: { entry: CatalogItem; callback: string | null; onConnect: () => void }) {
  let action: React.ReactNode = null;
  let note = entry.blurb;
  if (entry.use === "mail") {
    action = (
      <a href="#mailboxes" className="text-xs text-wine underline-offset-2 hover:underline">
        Under Your mailboxes
      </a>
    );
  } else if (entry.use === "browse" || entry.use === "by_id") {
    if (entry.ready) {
      action = (
        <Button size="sm" variant="outline" onClick={onConnect} data-testid={`connect-${entry.key}`}>
          {entry.connected ? "Connect another" : "Connect"}
        </Button>
      );
    } else {
      note = `${entry.blurb} Not set up on this server: your administrator adds the firm's ${entry.label} app in Nango${callback ? ` (redirect address ${callback})` : ""}.`;
    }
  } else if (entry.use === "soon") {
    note = `${entry.blurb}`;
    action = <span className="text-xs text-muted-foreground">Next</span>;
  } else {
    note = `${entry.blurb} Not available through Nango: ${entry.route}`;
    action = <span className="text-xs text-muted-foreground">Later</span>;
  }
  return (
    <li className="flex items-start gap-3 px-4 py-3" data-testid="catalogue-row" data-key={entry.key}>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-sm font-medium">
          {entry.label}
          {(entry.use === "browse" || entry.use === "by_id") && !entry.verified && (
            <span className="rounded border border-border px-1.5 text-[10px] font-normal uppercase tracking-wide text-muted-foreground">Beta</span>
          )}
        </div>
        <p className="text-xs leading-relaxed text-muted-foreground">{note}</p>
      </div>
      <div className="shrink-0 pt-0.5">{action}</div>
    </li>
  );
}

function formatSize(n: number | null) {
  if (n === null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Browse one connected system as the person, tick files, choose the matter, bring them in. */
function SystemBrowser({ connection, onClose }: { connection: AppConnection; onClose: () => void }) {
  const { toast } = useApp();
  const [trail, setTrail] = useState<{ id: string | null; name: string }[]>([{ id: null, name: connection.label }]);
  const [query, setQuery] = useState("");
  const [typed, setTyped] = useState("");
  const [picked, setPicked] = useState<Map<string, string>>(new Map());
  const [matter, setMatter] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<ImportOutcome[] | null>(null);
  const [ref, setRef] = useState("");
  const here = trail[trail.length - 1];
  const listing = useBrowse(connection.connection_id, here.id, query);
  const byId = listing.data?.by_id ?? connection.connector === "netdocuments";

  const toggle = (item: SourceItem) =>
    setPicked((prev) => {
      const next = new Map(prev);
      if (next.has(item.id)) next.delete(item.id);
      else next.set(item.id, item.name);
      return next;
    });
  const bringIn = async () => {
    if (!matter || picked.size === 0) return;
    setBusy(true);
    try {
      const r = await importFromApp(connection.connection_id, matter, [...picked.keys()]);
      setResults(r.items.map((i) => ({ ...i, name: i.name ?? picked.get(i.id) ?? i.id })));
      setPicked(new Map());
      toast(r.imported ? `Brought in ${r.imported} ${r.imported === 1 ? "file" : "files"}` : "Nothing new was brought in");
    } catch (err) {
      toast(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const items = listing.data?.items ?? [];
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-2xl" data-testid="system-browser">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{connection.label}</DialogTitle>
          <DialogDescription>Choose files, then the matter they go into. They are filed as you.</DialogDescription>
        </DialogHeader>

        {byId ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const v = ref.trim();
              if (v) setPicked((p) => new Map(p).set(v, v));
              setRef("");
            }}
          >
            <input
              className="min-w-0 flex-1 rounded-md border border-border bg-background px-3 py-2 text-sm"
              placeholder="Paste a document id or link"
              value={ref}
              onChange={(e) => setRef(e.target.value)}
              aria-label="Document id or link"
              data-testid="system-ref"
            />
            <Button type="submit" variant="outline" size="sm">
              Add
            </Button>
          </form>
        ) : (
          <>
            <nav className="flex flex-wrap items-center gap-1 text-sm" aria-label="Folders" data-testid="system-trail">
              {trail.map((t, i) => (
                <span key={`${t.id}-${i}`} className="flex items-center gap-1">
                  {i > 0 && <Icon name="chevron_right" style={{ fontSize: 16 }} className="text-muted-foreground" />}
                  <button
                    type="button"
                    className={cn("rounded px-1 hover:bg-secondary", i === trail.length - 1 && "font-medium")}
                    onClick={() => {
                      setTrail(trail.slice(0, i + 1));
                      setQuery("");
                      setTyped("");
                    }}
                  >
                    {t.name}
                  </button>
                </span>
              ))}
            </nav>
            {connection.searchable && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  setQuery(typed.trim());
                }}
              >
                <input
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
                  placeholder="Search by name"
                  value={typed}
                  onChange={(e) => {
                    setTyped(e.target.value);
                    if (!e.target.value) setQuery("");
                  }}
                  aria-label="Search by name"
                  data-testid="system-search"
                />
              </form>
            )}
            <div className="max-h-72 overflow-auto rounded-md border border-border" data-testid="system-items">
              {listing.isPending && <p className="px-3 py-3 text-sm text-muted-foreground">Loading…</p>}
              {listing.isError && <p className="px-3 py-3 text-sm text-destructive">{errorText(listing.error)}</p>}
              {listing.data && items.length === 0 && <p className="px-3 py-3 text-sm text-muted-foreground">{query ? "Nothing matches." : "Nothing here."}</p>}
              <ul className="divide-y divide-border">
                {items.map((it) => (
                  <li key={it.id} className="flex items-center gap-2 px-3 py-2 text-sm" data-testid="system-item">
                    {it.folder ? (
                      <button
                        type="button"
                        className="flex min-w-0 flex-1 items-center gap-2 text-left hover:text-wine"
                        onClick={() => {
                          setTrail([...trail, { id: it.id, name: it.name }]);
                          setQuery("");
                          setTyped("");
                        }}
                      >
                        <Icon name="folder" className="text-muted-foreground" />
                        <span className="truncate">{it.name}</span>
                      </button>
                    ) : (
                      <label className={cn("flex min-w-0 flex-1 items-center gap-2", !it.importable && "opacity-50")}>
                        <input type="checkbox" disabled={!it.importable} checked={picked.has(it.id)} onChange={() => toggle(it)} aria-label={`Choose ${it.name}`} />
                        <span className="truncate">{it.name}</span>
                      </label>
                    )}
                    {!it.folder && <span className="shrink-0 text-xs text-muted-foreground">{formatSize(it.size)}</span>}
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}

        {picked.size > 0 && (
          <p className="text-xs text-muted-foreground" data-testid="system-picked">
            {picked.size} chosen: {[...picked.values()].slice(0, 3).join(", ")}
            {picked.size > 3 && ` and ${picked.size - 3} more`}
          </p>
        )}
        <MatterPicker value={matter} onChange={(m) => setMatter(m?.matter_id ?? null)} label="Into matter" testId="system-matter" />
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
          <Button onClick={() => void bringIn()} disabled={busy || !matter || picked.size === 0} data-testid="system-bring-in">
            {busy ? "Bringing in…" : picked.size ? `Bring in ${picked.size} ${picked.size === 1 ? "file" : "files"}` : "Bring in"}
          </Button>
        </div>
        {results && (
          <ul className="space-y-1 text-sm" data-testid="system-results">
            {results.map((r) => (
              <li key={r.id} className="flex items-baseline gap-2">
                <span className={cn("text-xs", OUTCOME[r.outcome].tone)}>{OUTCOME[r.outcome].label}</span>
                <span className="truncate">{r.name}</span>
                {r.message && <span className="text-xs text-muted-foreground">{r.message}</span>}
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
