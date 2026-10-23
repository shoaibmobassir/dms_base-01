import { useAskReason } from "@/components/common/Confirm";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAdminUsers } from "@/api/access";
import { useClients } from "@/api/resources";
import { apiFetch } from "@/api/client";
import { MatterPicker } from "@/components/common/MatterPicker";
import { addClientScreen, decideRemoval, liftClientScreen, useClientScreens, useScreenRemovals } from "@/api/walls";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

const selectClass = "h-9 rounded-md border border-border bg-background px-2 text-sm";

function useAct() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<string | void>) => {
    setBusy(true);
    try {
      const done = await fn();
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes("walls") || JSON.stringify(q.queryKey).includes("matter-access") });
      if (done) toast(done);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change was not saved");
    } finally {
      setBusy(false);
    }
  };
  return { act, busy };
}

/** Requests to lift a screen that wait for a second person (plan 21, S11c). The person who asked cannot approve. */
export function ScreenRemovals() {
  const removals = useScreenRemovals();
  const { act, busy } = useAct();
  const items = removals.data ?? [];
  if (!items.length) return null;
  return (
    <section className="space-y-2 rounded-lg border border-border p-4" data-testid="screen-removals">
      <SectionLabel>Screens waiting to be lifted ({items.length})</SectionLabel>
      <p className="text-xs text-muted-foreground">Lifting a screen takes two people: one asks, another approves.</p>
      <ul className="divide-y divide-border">
        {items.map((r) => (
          <li key={r.request_id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm" data-testid="screen-removal">
            <span className="min-w-0">
              <span className="block">{r.name} · {r.scope === "client" ? "client" : "matter"} {r.scope_label ?? r.scope_id}</span>
              <span className="block text-xs text-muted-foreground">Asked by {r.requested_by_name ?? r.requested_by} on {formatDate(r.requested_at)}: {r.reason}</span>
            </span>
            {r.can_decide ? (
              <span className="flex gap-2">
                <Button size="sm" disabled={busy} data-testid="screen-removal-approve"
                  onClick={() => void act(() => decideRemoval(r.request_id, true).then(() => "Screen lifted"))}>Approve</Button>
                <Button size="sm" variant="outline" disabled={busy} data-testid="screen-removal-refuse"
                  onClick={() => void act(() => decideRemoval(r.request_id, false).then(() => "Request refused; the screen stays"))}>Refuse</Button>
              </span>
            ) : (
              <span className="text-xs text-muted-foreground">Waiting for a second person</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Client walls: a person screened from every matter of a client, including matters opened later. */
export function ClientWalls() {
  const screens = useClientScreens();
  const users = useAdminUsers();
  const [search, setSearch] = useState("");
  const clients = useClients({ q: search.trim() || undefined });
  const { act, busy } = useAct();
  const askReason = useAskReason();
  const [clientId, setClientId] = useState("");
  const [memberId, setMemberId] = useState("");
  const [reason, setReason] = useState("");
  const items = screens.data ?? [];

  const liftOne = async (clientId: string, memberId: string, name: string) => {
    const why = await askReason({ title: `Lift the client wall for ${name}?`, description: "The reason is recorded. If the firm asks for two people, a second person approves.", confirmLabel: "Lift wall" });
    if (!why) return;
    void act(() => liftClientScreen(clientId, memberId, why).then((r) => (r.lifted ? "Client wall lifted" : "Asked: a second person must approve before the wall is lifted")));
  };

  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="client-walls">
      <SectionLabel>Client walls</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        A person behind a client wall cannot see any matter of that client, including matters opened later, and cannot be put on one.
      </p>
      {items.length > 0 && (
        <table className="w-full text-sm" data-testid="client-walls-list">
          <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Client</th><th>Person</th><th className="hidden md:table-cell">Reason</th><th className="hidden sm:table-cell">Since</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody className="divide-y divide-border">
            {items.map((s) => (
              <tr key={`${s.client_id}:${s.member_id}`} data-testid="client-wall-row">
                <td className="py-1.5 pr-2">{s.client_name}</td>
                <td className="pr-2">{s.name}
                  {/* On a phone the reason and date ride under the name instead of running off the screen. */}
                  <span className="block text-xs text-muted-foreground md:hidden">{s.reason}<span className="sm:hidden"> · since {formatDate(s.created_at)}</span></span>
                </td>
                <td className="hidden max-w-xs truncate text-muted-foreground md:table-cell" title={s.reason}>{s.reason}</td>
                <td className="hidden text-muted-foreground sm:table-cell">{formatDate(s.created_at)}</td>
                <td className="text-right">
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => void liftOne(s.client_id, s.member_id, s.name)} data-testid="client-wall-lift">Lift</Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
        e.preventDefault();
        void act(() => addClientScreen(clientId, memberId, reason.trim()).then(() => { setReason(""); setMemberId(""); return "Client wall put up"; }));
      }}>
        <Input className="h-9 w-40" placeholder="Find a client" aria-label="Find a client" value={search} onChange={(e) => setSearch(e.target.value)} data-testid="client-wall-search" />
        <select value={clientId} onChange={(e) => setClientId(e.target.value)} aria-label="Client" className={selectClass} data-testid="client-wall-client">
          <option value="">Client…</option>
          {(clients.data?.items ?? []).map((c) => <option key={c.client_id} value={c.client_id}>{c.client_number ? `${c.client_number} · ` : ""}{c.name}</option>)}
        </select>
        <select value={memberId} onChange={(e) => setMemberId(e.target.value)} aria-label="Person to screen" className={selectClass} data-testid="client-wall-person">
          <option value="">Person…</option>
          {(users.data ?? []).filter((u) => u.active !== false).map((u) => <option key={u.member_id} value={u.member_id}>{u.name}</option>)}
        </select>
        <Input className="h-9 w-64" placeholder="Why? (recorded)" aria-label="Reason for the client wall" maxLength={500} value={reason}
          onChange={(e) => setReason(e.target.value)} data-testid="client-wall-reason" />
        <Button type="submit" size="sm" disabled={busy || !clientId || !memberId || reason.trim().length < 3} data-testid="client-wall-add">Put up wall</Button>
      </form>
    </section>
  );
}

type BulkResult = { action: string; done: number; failed: number; results: { matter_id: string; ok: boolean; error?: string }[] };
const ACTIONS = [
  { value: "grant:read", label: "Give read access" }, { value: "grant:edit", label: "Give edit access" }, { value: "grant:manage", label: "Give manage access" },
  { value: "revoke", label: "Take their access away" }, { value: "screen", label: "Screen them off" }, { value: "unscreen", label: "Lift their screen" },
] as const;

/** The same grant or screen for one person on several matters at once (Risk). One matter failing does not stop the rest. */
export function BulkAccess() {
  const users = useAdminUsers();
  const { act, busy } = useAct();
  const [matters, setMatters] = useState<{ matter_id: string; label: string }[]>([]);
  const [memberId, setMemberId] = useState("");
  const [action, setAction] = useState<string>("grant:read");
  const [reason, setReason] = useState("");
  const [result, setResult] = useState<BulkResult | null>(null);
  const label = (id: string) => matters.find((m) => m.matter_id === id)?.label ?? id;

  const apply = () => act(async () => {
    const [verb, level] = action.split(":");
    const out = await apiFetch<BulkResult>("/api/access/bulk", {
      method: "POST",
      body: JSON.stringify({ matter_ids: matters.map((m) => m.matter_id), action: verb, level: level ?? "read", principal_id: memberId, reason: reason.trim() }),
    });
    setResult(out);
    return out.failed ? `${out.done} done, ${out.failed} not done: see the list` : `Done on ${out.done} ${out.done === 1 ? "matter" : "matters"}`;
  });

  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="bulk-access">
      <SectionLabel>One change on several matters</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        Give, take away or screen one person on a list of matters in one step. Each matter gets its own entry in the audit trail.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="w-72">
          <MatterPicker value={null} placeholder="Add a matter to the list" testId="bulk-access-matter"
            onChange={(m) => { if (m && !matters.some((x) => x.matter_id === m.matter_id)) { setMatters([...matters, { matter_id: m.matter_id, label: m.title }]); setResult(null); } }} />
        </div>
        {matters.map((m) => (
          <span key={m.matter_id} className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-0.5 text-xs" data-testid="bulk-access-chip">
            {m.label}
            <button type="button" aria-label={`Remove ${m.label}`} className="text-muted-foreground hover:text-foreground" onClick={() => setMatters(matters.filter((x) => x.matter_id !== m.matter_id))}>×</button>
          </span>
        ))}
      </div>
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); void apply(); }}>
        <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="What to do" className={selectClass} data-testid="bulk-access-action">
          {ACTIONS.map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
        </select>
        <select value={memberId} onChange={(e) => setMemberId(e.target.value)} aria-label="Person" className={selectClass} data-testid="bulk-access-person">
          <option value="">Person…</option>
          {(users.data ?? []).filter((u) => u.active !== false).map((u) => <option key={u.member_id} value={u.member_id}>{u.name}</option>)}
        </select>
        <Input className="h-9 w-64" placeholder="Why? (recorded on every matter)" aria-label="Reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="bulk-access-reason" />
        <Button type="submit" size="sm" disabled={busy || !matters.length || !memberId || reason.trim().length < 3} data-testid="bulk-access-apply">
          Apply to {matters.length} {matters.length === 1 ? "matter" : "matters"}
        </Button>
      </form>
      {result && result.failed > 0 && (
        <ul className="space-y-0.5 text-xs" data-testid="bulk-access-failed">
          {result.results.filter((r) => !r.ok).map((r) => <li key={r.matter_id} className="text-destructive">{label(r.matter_id)}: {r.error}</li>)}
        </ul>
      )}
    </section>
  );
}

