import { useConfirm } from "@/components/common/Confirm";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

// Mirrors app/integrations/webhooks.py (plan 23, pile 2).
type Endpoint = {
  endpoint_id: string; name: string; url: string; events: string[]; include_detail: boolean; active: boolean; paused_reason: string | null
  consecutive_failures: number; last_success_at: string | null; last_failure_at: string | null; created_at: string
  secret_hint: string; secret?: string; waiting: number; dead: number
  secret_format?: "standard" | "legacy"; previous_secret_until?: string | null
};
type Delivery = {
  delivery_id: number; event_type: string; status: "pending" | "delivered" | "dead"; attempts: number; next_attempt_at: string
  response_status: number | null; last_error: string | null; created_at: string; delivered_at: string | null; matter_id: string | null
};
type Group = { pattern: string; label: string };

const BASE = "/api/integrations/webhooks";
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

function useAct() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<string | void>) => {
    setBusy(true);
    try {
      const done = await fn();
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("webhooks") });
      if (done) toast(done);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change was not saved");
    } finally {
      setBusy(false);
    }
  };
  return { act, busy };
}

/** The signing secret, shown once: when the endpoint is made or its secret replaced. */
function SecretOnce({ secret, onDone }: { secret: string; onDone: () => void }) {
  return (
    <div className="space-y-2 rounded-md border border-warning/60 bg-warning-soft p-3 text-sm" data-testid="webhook-secret">
      <p className="font-medium">Copy the signing secret now. It is not shown again.</p>
      <Input readOnly value={secret} className="h-9 font-mono text-xs" aria-label="Signing secret" onFocus={(e) => e.target.select()} data-testid="webhook-secret-value" />
      <p className="text-xs text-muted-foreground">
        Messages are signed the Standard Webhooks way: <span className="font-mono">webhook-id</span>, <span className="font-mono">webhook-timestamp</span> and{" "}
        <span className="font-mono">webhook-signature</span> (<span className="font-mono">v1,</span> then the base64 HMAC-SHA256 of id, timestamp and body, keyed with
        this secret). Any Standard Webhooks library checks them. Reject timestamps more than five minutes old and ids you have already seen. For this release
        messages also carry the older <span className="font-mono">X-Precentis-Signature</span>.
      </p>
      <Button size="sm" onClick={onDone}>I have copied it</Button>
    </div>
  );
}

function NewEndpoint({ groups, onMade, onCancel }: { groups: Group[]; onMade: (secret: string) => void; onCancel: () => void }) {
  const { act, busy } = useAct();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>(["matter.*"]);
  const [detail, setDetail] = useState(false);
  const toggle = (p: string) => setEvents(events.includes(p) ? events.filter((e) => e !== p) : [...events, p]);
  return (
    <form className="space-y-3 rounded-md border border-border bg-muted/30 p-3" data-testid="webhook-new" onSubmit={(e) => {
      e.preventDefault();
      void act(async () => {
        const made = await apiFetch<Endpoint>(BASE, json("POST", { name: name.trim(), url: url.trim(), events, include_detail: detail }));
        onMade(made.secret ?? "");
        return "Endpoint added";
      });
    }}>
      <div className="flex flex-wrap gap-2">
        <Input className="h-9 w-56" placeholder="Name, e.g. Billing system" aria-label="Name of the endpoint" maxLength={120} value={name}
          onChange={(e) => setName(e.target.value)} data-testid="webhook-name" />
        <Input className="h-9 min-w-72 flex-1" type="url" placeholder="https://…" aria-label="Address to send to" maxLength={2000} value={url}
          onChange={(e) => setUrl(e.target.value)} data-testid="webhook-url" />
      </div>
      <fieldset className="space-y-1">
        <legend className="text-xs font-medium text-muted-foreground">Tell it about</legend>
        <div className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
          {groups.map((g) => (
            <label key={g.pattern} className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={events.includes(g.pattern)} onChange={() => toggle(g.pattern)} data-testid={`webhook-event-${g.pattern.replace(".*", "")}`} />
              <span>{g.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={detail} onChange={(e) => setDetail(e.target.checked)} data-testid="webhook-detail" />
        <span>
          Also send the detail the audit trail keeps (titles, reasons, names).
          <span className="block text-xs text-muted-foreground">Left off, a message says only what happened to which record, when and by whom; the other system reads the record itself under its own key.</span>
        </span>
      </label>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy || name.trim().length < 2 || !url.trim() || events.length === 0} data-testid="webhook-create">Add endpoint</Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

function Deliveries({ endpointId }: { endpointId: string }) {
  const { identityKey } = useApp();
  const { act, busy } = useAct();
  const log = useQuery({
    queryKey: [identityKey, "webhooks", "deliveries", endpointId],
    queryFn: () => apiFetch<{ items: Delivery[] }>(`${BASE}/${encodeURIComponent(endpointId)}/deliveries?limit=30`).then((r) => r.items),
  });
  const items = log.data ?? [];
  if (log.isPending) return <p className="text-xs text-muted-foreground">Loading…</p>;
  if (!items.length) return <p className="text-xs text-muted-foreground">Nothing has been sent yet.</p>;
  return (
    <table className="w-full text-xs" data-testid="webhook-deliveries">
      <thead className="text-left text-muted-foreground"><tr><th className="py-1">When</th><th>Event</th><th>Outcome</th><th /></tr></thead>
      <tbody className="divide-y divide-border">
        {items.map((d) => (
          <tr key={d.delivery_id} data-testid="webhook-delivery">
            <td className="py-1">{formatDate(d.created_at)}</td>
            <td className="font-mono">{d.event_type}</td>
            <td>
              {d.status === "delivered" ? `Delivered (${d.response_status})`
                : d.status === "dead" ? `Given up after ${d.attempts} tries: ${d.last_error ?? ""}`
                : d.attempts ? `Failed ${d.attempts} ${d.attempts === 1 ? "time" : "times"}, will try again: ${d.last_error ?? ""}` : "Waiting"}
            </td>
            <td className="text-right">
              {d.status !== "pending" && (
                <button type="button" className="hover:underline" disabled={busy} data-testid="webhook-redeliver"
                  onClick={() => void act(() => apiFetch(`${BASE}/deliveries/${d.delivery_id}/redeliver`, json("POST")).then(() => "Queued to send again"))}>Send again</button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function EndpointRow({ endpoint, onSecret }: { endpoint: Endpoint; onSecret: (secret: string) => void }) {
  const { act, busy } = useAct();
  const confirm = useConfirm();
  const [open, setOpen] = useState(false);
  const at = `${BASE}/${encodeURIComponent(endpoint.endpoint_id)}`;
  return (
    <li className="space-y-2 py-3" data-testid="webhook-endpoint">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium">{endpoint.name} {!endpoint.active && <span className="ml-1 rounded bg-secondary px-1.5 py-0.5 text-xs font-normal text-muted-foreground">Paused</span>}</p>
          <p className="truncate font-mono text-xs text-muted-foreground">{endpoint.url}</p>
          <p className="text-xs text-muted-foreground">
            {endpoint.events.join(", ")}{endpoint.include_detail ? " · with detail" : ""} · secret {endpoint.secret_hint}
            {endpoint.secret_format === "legacy" ? " (older format: replace it to use a Standard Webhooks library)" : ""}
            {endpoint.previous_secret_until ? ` · the previous secret also signs until ${formatDate(endpoint.previous_secret_until)}` : ""}
            {endpoint.last_success_at ? ` · last delivered ${formatDate(endpoint.last_success_at)}` : " · nothing delivered yet"}
            {endpoint.waiting ? ` · ${endpoint.waiting} waiting` : ""}{endpoint.dead ? ` · ${endpoint.dead} given up` : ""}
          </p>
          {endpoint.paused_reason && <p className="text-xs text-destructive" data-testid="webhook-paused">{endpoint.paused_reason}</p>}
        </div>
        <span className="flex flex-wrap gap-1.5">
          <Button size="sm" variant="outline" disabled={busy} data-testid="webhook-test"
            onClick={() => void act(() => apiFetch<{ ok: boolean; response_status: number | null; error: string | null }>(`${at}/test`, json("POST"))
              .then((r) => (r.ok ? `The receiver answered ${r.response_status}` : `Not delivered: ${r.error}`)))}>Send a test</Button>
          <Button size="sm" variant="outline" disabled={busy} data-testid="webhook-toggle"
            onClick={() => void act(() => apiFetch(at, json("PATCH", { active: !endpoint.active })).then(() => (endpoint.active ? "Paused" : "Switched on")))}>
            {endpoint.active ? "Pause" : "Switch on"}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setOpen(!open)} data-testid="webhook-log">{open ? "Hide log" : "Log"}</Button>
          <Button size="sm" variant="ghost" disabled={busy} data-testid="webhook-new-secret"
            onClick={async () => { if (await confirm({ title: "Replace the signing secret?", description: "For the next 24 hours messages are signed with both the old and the new secret, so the receiver can switch without missing any.", confirmLabel: "Replace secret" })) void act(() => apiFetch<Endpoint>(`${at}/secret`, json("POST")).then((r) => onSecret(r.secret ?? ""))); }}>
            New secret
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} data-testid="webhook-new-secret-now"
            onClick={async () => { if (await confirm({ title: "Replace the secret and stop the old one now?", description: "Use this if the secret may have leaked. The receiver rejects every message until it has the new secret.", confirmLabel: "Replace now", destructive: true })) void act(() => apiFetch<Endpoint>(`${at}/secret?overlap=false`, json("POST")).then((r) => onSecret(r.secret ?? ""))); }}>
            Secret leaked…
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} data-testid="webhook-delete"
            onClick={async () => { if (await confirm({ title: `Remove ${endpoint.name}?`, description: "Its delivery log goes with it.", confirmLabel: "Remove endpoint" })) void act(() => apiFetch(at, json("DELETE")).then(() => "Endpoint removed")); }}>
            Remove
          </Button>
        </span>
      </div>
      {open && <Deliveries endpointId={endpoint.endpoint_id} />}
    </li>
  );
}

/** Webhooks: other systems are told when something happens here (Admin → Integrations). */
export function Webhooks() {
  const { identityKey } = useApp();
  const endpoints = useQuery({ queryKey: [identityKey, "webhooks", "endpoints"], queryFn: () => apiFetch<{ items: Endpoint[] }>(BASE).then((r) => r.items), enabled: Boolean(identityKey) });
  const groups = useQuery({ queryKey: [identityKey, "webhooks", "events"], queryFn: () => apiFetch<{ groups: Group[] }>(`${BASE}/events`).then((r) => r.groups), enabled: Boolean(identityKey) });
  const [adding, setAdding] = useState(false);
  const [secret, setSecret] = useState<string | null>(null);
  const items = endpoints.data ?? [];
  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="webhooks">
      <div className="flex items-center justify-between gap-2">
        <SectionLabel>Webhooks</SectionLabel>
        {!adding && <Button size="sm" onClick={() => setAdding(true)} data-testid="webhook-new-open">Add an endpoint</Button>}
      </div>
      <p className="max-w-3xl text-xs text-muted-foreground">
        Another system (billing, a practice system, a dashboard) is sent a short signed message when something happens here, instead of asking again and again.
        A message that fails is tried again for about a day. What people read, search and ask is never sent.
      </p>
      {secret && <SecretOnce secret={secret} onDone={() => setSecret(null)} />}
      {adding && <NewEndpoint groups={groups.data ?? []} onCancel={() => setAdding(false)} onMade={(s) => { setAdding(false); setSecret(s); }} />}
      {items.length > 0 ? (
        <ul className="divide-y divide-border" data-testid="webhook-list">{items.map((e) => <EndpointRow key={e.endpoint_id} endpoint={e} onSecret={setSecret} />)}</ul>
      ) : !adding && <p className="text-sm text-muted-foreground">No endpoints.</p>}
    </section>
  );
}
/** How a practice or billing system brings its clients and matters in (Admin → Integrations). Nothing to switch on. */
export function PracticeSync() {
  const example = `PUT /api/integrations/practice/elite/clients/C-1042
{ "name": "Tarn Valley Mills Ltd" }

PUT /api/integrations/practice/elite/matters/M-88317
{ "title": "Mill lease renewal", "client_source_id": "C-1042",
  "lead_email": "partner@yourfirm.example", "number": "88317", "status": "open" }`;
  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="practice-sync">
      <SectionLabel>Clients and matters from a practice system</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        A firm that opens clients and matters in its billing or practice system keeps doing so. That system sends each one here, and sends it again
        whenever it changes: the record is made the first time and brought up to date after that, with the other system&apos;s matter number.
      </p>
      <ol className="max-w-3xl list-decimal space-y-1 pl-5 text-sm">
        <li>Under Users &amp; roles, add a person for the system and give it only the role <span className="font-medium">Integration (service account)</span>.</li>
        <li>Issue that person an API key. The key works for these calls and nothing else: it cannot open a matter or a document.</li>
        <li>Have the system send the client first, then the matter. Send a matter again with <span className="font-mono text-xs">&quot;status&quot;: &quot;closed&quot;</span> when it closes there.</li>
      </ol>
      <pre className="max-w-3xl overflow-x-auto rounded-md bg-muted/50 p-3 text-xs" data-testid="practice-sync-example">{example}</pre>
      <p className="max-w-3xl text-xs text-muted-foreground">
        What arrives is still searched for conflicts. With no match it is live at once; with a possible match it waits for Risk, like one entered by hand.
        To tell the other system that the workspace exists, add a webhook above for matters.
      </p>
    </section>
  );
}
