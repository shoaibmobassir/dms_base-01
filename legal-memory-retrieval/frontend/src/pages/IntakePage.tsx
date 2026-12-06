/** Intake and conflicts: every mandate between "received" and "active", and who has it. */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { can, useMyAccess } from "@/api/access";
import { decideConflict, listConflictChecks, openMatter, type ConflictCheck, type ConflictHit } from "@/api/firm";
import { discardDraft, useDrafts, useOpsHome } from "@/api/ops";
import { Action } from "@/components/common/primitives";
import { fieldControl } from "@/components/common/Field";
import { Drawer, Empty, Facts, Loading, Page, PageBar, Panel, Pill, Tabs, useTab } from "@/components/ops/kit";
import { matterPath, OpsMessage, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

type Row = { key: string; stage: "draft" | "review" | "pending"; title: string; sub: string; since: string; owner: string; open: () => void };
const STAGES = [
  { key: "draft", label: "Draft", next: "Confirm the details" },
  { key: "review", label: "Conflict review", next: "A reviewer decides" },
  { key: "pending", label: "Awaiting activation", next: "Activate once cleared" },
] as const;

export function IntakePage() {
  const access = useMyAccess();
  const decides = can(access.data, "conflicts.decide");
  const { identityKey, me } = useApp();
  const navigate = useNavigate();
  const drafts = useDrafts();
  const home = useOpsHome();
  const checks = useQuery({ queryKey: [identityKey, "conflicts", decides ? "to_decide" : "mine"], queryFn: () => listConflictChecks(decides ? "to_decide" : "mine") });
  const [layout, setLayout] = useTab(["board", "table"] as const, "layout");
  const [check, setCheck] = useState<ConflictCheck | null>(null);
  const discard = useOpsMutation(discardDraft);
  const activate = useOpsMutation(openMatter, ["matters", "matter"]);

  const rows: Row[] = [
    ...(drafts.data ?? []).map((d) => ({ key: d.draft_id, stage: "draft" as const, title: String(d.extracted.matter_title ?? "Untitled instruction"),
      sub: `${String(d.extracted.client_name ?? "Client to confirm")} · from ${d.source}`, since: d.created_at, owner: me?.name ?? "You",
      open: () => navigate(`/ops/intake/${encodeURIComponent(d.draft_id)}`) })),
    ...(checks.data ?? []).filter((c) => c.status === "awaiting_risk").map((c) => ({ key: c.check_id, stage: "review" as const, title: c.names.join(" · "),
      sub: `${c.results.length} potential match(es)`, since: c.requested_at, owner: decides ? "You (reviewer)" : "Risk reviewer", open: () => setCheck(c) })),
    ...(home.data?.pending_openings ?? []).map((m) => ({ key: m.matter_id, stage: "pending" as const, title: m.title,
      sub: [m.client_name, m.matter_code].filter(Boolean).join(" · "), since: "", owner: "Matter lead", open: () => navigate(matterPath(m.matter_id)) })),
  ];
  const loading = drafts.isPending && checks.isPending && home.isPending;

  return (
    <Page>
      <PageBar title="Intake & conflicts" sub="Mandates between instruction and an active matter"
        actions={can(access.data, "matters.create") && <Action primary icon="add" to="/ops/new">New request</Action>}>
        <div className="mt-3"><Tabs label="Layout" value={layout} onChange={setLayout} items={[{ key: "board", label: "Pipeline" }, { key: "table", label: "Table", count: rows.length }]} /></div>
      </PageBar>
      <OpsMessage error={checks.error || home.error || discard.error || activate.error} onRetry={() => { void checks.refetch(); void home.refetch(); }} />
      {loading ? <Panel><Loading /></Panel> : layout === "board" ? (
        <div className="grid items-start gap-3 md:grid-cols-3">
          {STAGES.map((s) => {
            const mine = rows.filter((r) => r.stage === s.key);
            return (
              <section key={s.key} className="rounded-lg border border-border bg-paper p-2" aria-label={s.label}>
                <div className="flex items-baseline justify-between px-1.5 pb-2 pt-1">
                  <h2 className="text-[13px] font-bold text-ink">{s.label} <span className="ml-1 text-muted-foreground">{mine.length}</span></h2>
                  <span className="text-xs text-muted-foreground">{s.next}</span>
                </div>
                <div className="space-y-2">
                  {mine.map((r) => (
                    <button key={r.key} type="button" onClick={r.open} className="block w-full rounded-md border border-border bg-card p-3 text-left transition-colors hover:border-wine/40">
                      <span className="block text-[13px] font-semibold text-ink">{r.title}</span>
                      <span className="mt-0.5 block text-xs text-muted-foreground">{r.sub}</span>
                      <span className="mt-2 flex items-center justify-between text-xs"><Pill tone={s.key === "draft" ? "neutral" : "warning"}>{r.owner}</Pill>{r.since && <span className="text-muted-foreground">{formatDate(r.since)}</span>}</span>
                    </button>
                  ))}
                  {!mine.length && <p className="rounded-md border border-dashed border-border px-3 py-6 text-center text-xs text-muted-foreground">Nothing at this stage</p>}
                </div>
              </section>
            );
          })}
        </div>
      ) : (
        <Panel>
          {!rows.length ? <Empty icon="rule" title="No requests in progress" /> : (
            <div className="overflow-x-auto"><table className="ledger">
              <thead><tr><th>Request</th><th>Stage</th><th>With</th><th>Since</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.key} data-click onClick={r.open}>
                  <td><button type="button" className="text-left font-semibold" onClick={(e) => { e.stopPropagation(); r.open(); }}>{r.title}</button><span className="block text-xs text-muted-foreground">{r.sub}</span></td>
                  <td><Pill tone={r.stage === "draft" ? "neutral" : "warning"}>{STAGES.find((s) => s.key === r.stage)!.label}</Pill></td>
                  <td>{r.owner}</td><td>{r.since ? formatDate(r.since) : "—"}</td>
                </tr>))}</tbody>
            </table></div>
          )}
        </Panel>
      )}
      {(drafts.data?.length ?? 0) > 0 && (
        <p className="text-xs text-muted-foreground">Drafts are private to you until submitted.{" "}
          <button type="button" className="font-semibold text-wine hover:underline" onClick={() => discard.mutate(drafts.data![drafts.data!.length - 1].draft_id)}>Discard the oldest draft</button></p>
      )}
      {check && <ConflictReview check={check} decides={decides} onClose={() => setCheck(null)} />}
    </Page>
  );
}

function ConflictReview({ check, decides, onClose }: { check: ConflictCheck; decides: boolean; onClose: () => void }) {
  const [notes, setNotes] = useState("");
  const decide = useOpsMutation((decision: "clear" | "conflict" | "waived") => decideConflict(check.check_id, decision, notes.trim()), ["conflicts", "clients", "matters", "my-work"]);
  const act = (d: "clear" | "conflict" | "waived") => decide.mutate(d, { onSuccess: onClose });
  return (
    <Drawer open onClose={onClose} title="Conflict review" sub={`Requested ${formatDate(check.requested_at)}${check.requested_by_name ? ` by ${check.requested_by_name}` : ""}`}
      footer={decides && <>
        <Button variant="outline" disabled={decide.isPending || !notes.trim()} onClick={() => act("conflict")}>Record conflict</Button>
        <Button variant="outline" disabled={decide.isPending || !notes.trim()} onClick={() => act("waived")}>Waive</Button>
        <Button disabled={decide.isPending || !notes.trim()} onClick={() => act("clear")}>Clear</Button>
      </>}>
      <div className="space-y-4">
        <Facts items={[["Names checked", check.names.join(", ")], ["Purpose", check.purpose || "—"]]} />
        <div>
          <h3 className="mb-2 text-xs font-bold text-muted-foreground">{check.results.length ? `${check.results.length} possible ${check.results.length === 1 ? "match" : "matches"}` : "No matches found in searched records"}</h3>
          <ul className="space-y-2">{check.results.map((h, i) => <Hit key={i} hit={h} />)}</ul>
        </div>
        {decides ? (
          <label className="block text-xs font-semibold text-muted-foreground">Reasons for the decision
            <textarea className={`${fieldControl} mt-1 min-h-24 font-normal`} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        ) : <p className="rounded-md bg-warning-soft px-3 py-2 text-xs text-warning-ink">Waiting for someone who decides conflicts.</p>}
        <OpsMessage error={decide.error} />
        <p className="text-xs text-muted-foreground">A search result is not a legal determination. <Link className="text-wine hover:underline" to="/clients">Open the client register</Link></p>
      </div>
    </Drawer>
  );
}

function Hit({ hit }: { hit: ConflictHit }) {
  if (hit.kind === "adverse_party" && "redacted" in hit && hit.redacted)
    return <li className="rounded-md border border-border p-3 text-[13px]"><Pill tone="warning">Restricted</Pill><p className="mt-1 text-muted-foreground">{hit.note}</p></li>;
  const norm = (v: string) => v.toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(/\b(pvt|private|ltd|limited|llp|pte|inc|co)\b/g, "").trim();
  const shown = hit.kind === "existing_client" ? hit.name : "opposing_party" in hit ? hit.opposing_party : (hit as { query: string }).query;
  const exact = ("score" in hit && hit.score >= 0.99) || norm(String(shown ?? "")) === norm((hit as { query: string }).query);
  return (
    <li className="rounded-md border border-border p-3 text-[13px]">
      <div className="flex items-center justify-between gap-2">
        <strong>{shown}</strong>
        <Pill tone={exact ? "danger" : "warning"}>{exact ? "Same name" : "Similar name"}</Pill>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        Searched “{(hit as { query: string }).query}” ·{" "}
        {hit.kind === "existing_client"
          ? <>existing client{"client_id" in hit && hit.client_id ? <> <Link className="text-wine hover:underline" to={`/clients/${encodeURIComponent(hit.client_id)}`}>{hit.name}</Link></> : null} ({hit.status})</>
          : "matter_code" in hit
            ? <>the other side on <Link className="text-wine hover:underline" to={`/matters/${encodeURIComponent((hit as { matter_id: string }).matter_id)}`}>{hit.matter_code} {hit.title}</Link> for {hit.client_name}</>
            : "the other side on a matter"}
      </p>
    </li>
  );
}
