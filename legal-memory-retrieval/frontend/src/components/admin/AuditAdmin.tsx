import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch, authHeaders } from "@/api/client";
import { firmError } from "@/api/firm";
import { useAdminUsers } from "@/api/access";
import { EmptyState, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";

type Event = {
  seq: number; occurred_at: string; member_id: string | null; member_name: string | null; action: string; area: string; outcome: "success" | "denied" | "failure"
  object_type: string | null; object_id: string | null; document_title: string | null; matter_id: string | null; matter_number: string | null; matter_title: string | null
};
type Log = { items: Event[]; next_before_seq: number | null; areas: { value: string; label: string }[] };
type Usage = {
  totals: { actions: number; denied: number; people: number }
  people: { member_id: string; name: string | null; role: string | null; actions: number; views: number; downloads: number; denied: number; matters: number; days_active: number; last_at: string }[]
};
type Verify = { events: number; intact: boolean; first_broken_seq: number | null };

const selectClass = "h-9 rounded-md border border-border bg-background px-2 text-sm";

/** The audit trail on screen (plan 21, S16): filter it, page back through it, download it, and check it was not altered. */
export function AuditSection() {
  const { identityKey, toast } = useApp();
  const users = useAdminUsers();
  const [filters, setFilters] = useState({ since: "", until: "", member: "", matter: "", area: "", outcome: "", q: "" });
  const [applied, setApplied] = useState(filters);
  const [pages, setPages] = useState<number[]>([]);   // the before_seq of each page turned
  const [view, setView] = useState<"log" | "usage">("log");
  const before = pages[pages.length - 1];
  const query = (extra: Record<string, string | number | undefined> = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries({ ...applied, ...extra })) if (v !== "" && v !== undefined) p.set(k, String(v));
    return p.toString();
  };
  const log = useQuery({
    queryKey: [identityKey, "audit-log", applied, before],
    queryFn: () => apiFetch<Log>(`/api/audit/log?${query({ before_seq: before, limit: 100 })}`),
    enabled: Boolean(identityKey) && view === "log",
  });
  const usage = useQuery({
    queryKey: [identityKey, "audit-usage", applied.since, applied.until],
    queryFn: () => apiFetch<Usage>(`/api/audit/usage?${new URLSearchParams(Object.entries({ since: applied.since, until: applied.until }).filter(([, v]) => v)).toString()}`),
    enabled: Boolean(identityKey) && view === "usage",
  });
  const set = (k: keyof typeof filters) => (e: { target: { value: string } }) => setFilters((f) => ({ ...f, [k]: e.target.value }));
  const apply = () => { setApplied(filters); setPages([]); };

  const download = async () => {
    try {
      const res = await fetch(`/api/audit/log?${query({ limit: 5000, format: "csv" })}`, { headers: authHeaders(), credentials: "same-origin" });
      if (!res.ok) throw new Error("The download failed");
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "audit-trail.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(firmError(err));
    }
  };
  const verify = async () => {
    try {
      const r = await apiFetch<Verify>("/api/audit/log/verify");
      toast(r.intact ? `The trail is intact: ${r.events} entries checked, none altered or missing` : `The trail was altered or broken at entry ${r.first_broken_seq}`);
    } catch (err) {
      toast(firmError(err));
    }
  };

  const items = log.data?.items ?? [];
  return (
    <div className="space-y-4" data-testid="audit-admin">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Everything people did and were refused, kept for good and chained so that an altered or missing entry shows. Looking here is itself recorded.
      </p>
      <form className="flex flex-wrap items-end gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); apply(); }}>
        <label className="block">From<Input type="date" className="mt-1 h-9 w-40" value={filters.since} onChange={set("since")} data-testid="audit-since" /></label>
        <label className="block">To<Input type="date" className="mt-1 h-9 w-40" value={filters.until} onChange={set("until")} data-testid="audit-until" /></label>
        <label className="block">Who
          <select value={filters.member} onChange={set("member")} className={`${selectClass} mt-1 block`} data-testid="audit-member">
            <option value="">Anyone</option>
            {(users.data ?? []).map((u) => <option key={u.member_id} value={u.member_id}>{u.name}</option>)}
          </select>
        </label>
        <label className="block">About
          <select value={filters.area} onChange={set("area")} className={`${selectClass} mt-1 block`} data-testid="audit-area">
            <option value="">Everything</option>
            {(log.data?.areas ?? []).map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
          </select>
        </label>
        <label className="block">Outcome
          <select value={filters.outcome} onChange={set("outcome")} className={`${selectClass} mt-1 block`} data-testid="audit-outcome">
            <option value="">Any</option><option value="success">Done</option><option value="denied">Refused</option><option value="failure">Failed</option>
          </select>
        </label>
        <label className="block">Matter<Input className="mt-1 h-9 w-36" placeholder="Number" value={filters.matter} onChange={set("matter")} data-testid="audit-matter" /></label>
        <label className="block">Words<Input className="mt-1 h-9 w-40" value={filters.q} onChange={set("q")} data-testid="audit-q" /></label>
        <Button type="submit" size="sm" data-testid="audit-apply">Show</Button>
      </form>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <div className="flex rounded-md border border-border p-0.5" role="radiogroup" aria-label="View">
          {(["log", "usage"] as const).map((v) => (
            <button key={v} type="button" role="radio" aria-checked={view === v} onClick={() => setView(v)} data-testid={`audit-view-${v}`}
              className={`rounded px-3 py-1 ${view === v ? "bg-wine-soft font-medium text-wine" : "text-muted-foreground hover:bg-secondary"}`}>
              {v === "log" ? "Entries" : "Who did how much"}
            </button>
          ))}
        </div>
        <Button size="sm" variant="outline" onClick={() => void download()} data-testid="audit-download">Download as a spreadsheet</Button>
        <Button size="sm" variant="ghost" onClick={() => void verify()} data-testid="audit-verify">Check the trail is intact</Button>
      </div>

      {view === "log" && (log.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : log.isError ? (
        <EmptyState icon="lock" title="You cannot read the audit trail" />
      ) : items.length === 0 ? (
        <EmptyState icon="history" title="Nothing recorded matches" />
      ) : (
        <>
          <table className="w-full text-sm" data-testid="audit-log">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">When</th><th>Who</th><th>What</th><th>On</th><th>Matter</th></tr></thead>
            <tbody className="divide-y divide-border">
              {items.map((e) => (
                <tr key={e.seq} data-testid="audit-row" className={e.outcome === "denied" ? "text-destructive" : undefined}>
                  <td className="whitespace-nowrap py-1.5 pr-3 text-xs text-muted-foreground">{formatDateTime(e.occurred_at)}</td>
                  <td className="pr-3">{e.member_name ?? e.member_id ?? "Not signed in"}</td>
                  <td className="pr-3"><span className="text-sm" title={e.action}>{actionWords(e.action)}</span>{e.outcome !== "success" && <span className="ml-1 text-xs">({e.outcome === "denied" ? "refused" : "failed"})</span>}</td>
                  <td className="max-w-xs truncate pr-3 text-muted-foreground">{e.document_title ?? e.object_id ?? ""}</td>
                  <td className="max-w-xs truncate text-muted-foreground">{e.matter_number ? `${e.matter_number} · ` : ""}{e.matter_title ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" disabled={pages.length === 0} onClick={() => setPages(pages.slice(0, -1))} data-testid="audit-newer">Newer</Button>
            <Button size="sm" variant="outline" disabled={!log.data?.next_before_seq} data-testid="audit-older"
              onClick={() => log.data?.next_before_seq && setPages([...pages, log.data.next_before_seq])}>Older</Button>
          </div>
        </>
      ))}

      {view === "usage" && (usage.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : (
        <section>
          <SectionLabel>{usage.data?.totals.actions ?? 0} entries by {usage.data?.totals.people ?? 0} people; {usage.data?.totals.denied ?? 0} refused</SectionLabel>
          <table className="w-full text-sm" data-testid="audit-usage">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Person</th><th>Entries</th><th>Opened</th><th>Downloaded</th><th>Refused</th><th>Matters</th><th>Days active</th><th>Last</th></tr></thead>
            <tbody className="divide-y divide-border">
              {(usage.data?.people ?? []).map((p) => (
                <tr key={p.member_id}>
                  <td className="py-1.5">{p.name ?? p.member_id}{p.role ? <span className="text-xs text-muted-foreground"> · {p.role}</span> : null}</td>
                  <td>{p.actions}</td><td>{p.views}</td><td>{p.downloads}</td><td className={p.denied ? "text-destructive" : undefined}>{p.denied}</td>
                  <td>{p.matters}</td><td>{p.days_active}</td><td className="text-xs text-muted-foreground">{formatDateTime(p.last_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

/** "auth.sign_in" → "Sign-in: sign in"; the code stays in the tooltip for whoever investigates. */
const AREA: Record<string, string> = {
  auth: "Sign-in", document: "Document", access: "Access", matter: "Matter", client: "Client", records: "Records", admin: "Administration",
  share: "Sharing", workspace: "Workspace", project: "Project", calendar: "Calendar", keys: "Keys", mail: "Email", search: "Search", ask: "Ask the Firm",
};
function actionWords(code: string): string {
  const [area, ...rest] = code.split(".");
  const what = rest.join(" ").replace(/_/g, " ").trim();
  const head = AREA[area] ?? area.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  return what ? `${head}: ${what}` : head;
}
