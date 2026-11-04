import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, ApiError } from "@/api/client";
import { SectionLabel } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

type Tool = { name: string; title: string; description: string; kind: "read" | "write"; enabled: boolean };
type Connector = {
  connector_id: string; name: string; url: string; auth_kind: string; has_secret: boolean; enabled: boolean;
  server_info: { server?: { name?: string; version?: string } }; last_discovered_at: string | null; last_error: string | null; tools: Tool[];
};
const BASE = "/api/tool-servers";
const message = (e: unknown) => (e instanceof ApiError ? e.message.replace(/ \(HTTP \d+\)$/, "") : "That did not work");

/** External tool servers the firm connects (plan 38, R7.2). Read tools can be offered to the Assistant; a tool that
 * can change something always waits for the lawyer to approve that call. */
export function ConnectorsAdmin() {
  const { identityKey } = useApp();
  const list = useQuery({ queryKey: [identityKey, "connectors"], queryFn: () => apiFetch<{ items: Connector[] }>(BASE).then((r) => r.items), enabled: Boolean(identityKey) });
  const [adding, setAdding] = useState(false);
  const items = list.data ?? [];
  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="connectors">
      <div className="flex items-center justify-between gap-2">
        <SectionLabel>Tool connectors</SectionLabel>
        {!adding && <Button size="sm" onClick={() => setAdding(true)} data-testid="connector-new-open">Connect a tool server</Button>}
      </div>
      <p className="max-w-3xl text-xs text-muted-foreground">
        A practice-management system, a court-filing service or a research database that offers tools over the Model Context Protocol.
        Only public HTTPS addresses. Tools start switched off. A tool that can change something outside Precentis never runs until the lawyer
        approves that exact call. What a tool returns is shown as coming from outside the firm and is never added to the firm's records.
      </p>
      {adding && <NewConnector onDone={() => setAdding(false)} />}
      {items.length > 0 ? (
        <ul className="space-y-3" data-testid="connector-list">{items.map((c) => <ConnectorRow key={c.connector_id} c={c} />)}</ul>
      ) : !adding && <p className="text-sm text-muted-foreground">No tool servers connected.</p>}
    </section>
  );
}

function NewConnector({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("https://");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(BASE, { method: "POST", body: JSON.stringify({ name, url, token: token || null }) });
      await qc.invalidateQueries({ predicate: (q) => q.queryKey.includes("connectors") });
      onDone();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="grid max-w-xl gap-2" onSubmit={(e) => { e.preventDefault(); void save(); }} data-testid="connector-new">
      <label className="text-sm font-medium" htmlFor="connector-name">Name</label>
      <Input id="connector-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Court filing service" />
      <label className="text-sm font-medium" htmlFor="connector-url">Address of the tool server</label>
      <Input id="connector-url" value={url} onChange={(e) => setUrl(e.target.value)} />
      <label className="text-sm font-medium" htmlFor="connector-token">Access token (optional, stored encrypted)</label>
      <Input id="connector-token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy || name.trim().length < 2 || url.length < 10} data-testid="connector-save">Connect and list its tools</Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Cancel</Button>
      </div>
    </form>
  );
}

function ConnectorRow({ c }: { c: Connector }) {
  const qc = useQueryClient();
  const confirm = useConfirm();
  const [error, setError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ predicate: (q) => q.queryKey.includes("connectors") });
  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); await refresh(); } catch (e) { setError(message(e)); }
  };
  const enc = encodeURIComponent(c.connector_id);
  return (
    <li className="rounded-md border border-border p-3" data-testid={`connector-${c.connector_id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <div className="font-medium">{c.name}</div>
          <div className="truncate font-mono-id text-xs text-muted-foreground">{c.url}</div>
          <div className="text-xs text-muted-foreground">
            {c.server_info?.server?.name ? `${c.server_info.server.name} ${c.server_info.server.version ?? ""} · ` : ""}
            {c.last_discovered_at ? `tools listed ${formatDate(c.last_discovered_at)}` : "tools not listed yet"}
            {c.has_secret ? " · token stored" : ""}
          </div>
          {c.last_error && <div className="text-xs text-destructive">{c.last_error}</div>}
        </div>
        <label className="flex items-center gap-2 text-sm">
          <Switch checked={c.enabled} onCheckedChange={(v) => act(() => apiFetch(`${BASE}/${enc}`, { method: "PATCH", body: JSON.stringify({ enabled: v }) }))} />
          {c.enabled ? "On" : "Off"}
        </label>
        <Button size="sm" variant="outline" onClick={() => act(() => apiFetch(`${BASE}/${enc}/discover`, { method: "POST" }))}>List tools again</Button>
        <Button size="sm" variant="outline" className="text-destructive" onClick={async () => {
          if (await confirm({ title: `Remove ${c.name}?`, description: "Its tools stop at once. The record of past calls stays.", confirmLabel: "Remove", destructive: true }))
            await act(() => apiFetch(`${BASE}/${enc}`, { method: "DELETE" }));
        }}>Remove</Button>
      </div>
      {error && <p className="mt-2 text-sm text-destructive" role="alert">{error}</p>}
      {c.tools.length > 0 && (
        <ul className="mt-3 divide-y divide-border border-t border-border">
          {c.tools.map((t) => (
            <li key={t.name} className="flex items-start gap-3 py-2 text-sm">
              <Switch aria-label={`Offer ${t.name}`} checked={t.enabled}
                onCheckedChange={(v) => act(() => apiFetch(`${BASE}/${enc}/tools/${encodeURIComponent(t.name)}`, { method: "PUT", body: JSON.stringify({ enabled: v }) }))} />
              <div className="min-w-0 flex-1">
                <div className="font-mono-id text-xs">{t.name}{t.title ? ` — ${t.title}` : ""}</div>
                <div className="text-xs text-muted-foreground">{t.description}</div>
              </div>
              <span className={t.kind === "write" ? "text-xs font-medium text-wine" : "text-xs text-muted-foreground"}>
                {t.kind === "write" ? "Can change things: asks the lawyer each time" : "Reads only"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
