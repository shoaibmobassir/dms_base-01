import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import {
  createHold, decide, deleteSchedule, propose, releaseHold, saveSchedule, useDispositions, useDue, useHolds, useSchedules, type Schedule,
} from "@/api/records";
import { MatterPicker } from "@/components/common/MatterPicker";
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
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("records") || q.queryKey.includes("matter") });
      if (done) toast(done);
      return true;
    } catch (err) {
      toast(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { act, busy };
}

/** Records management (plan 21, S14): what is due, disposals waiting for a second person, legal holds, retention schedules. */
export function RecordsSection() {
  return (
    <div className="space-y-8" data-testid="records-admin">
      <DueAndDisposals />
      <Holds />
      <Schedules />
    </div>
  );
}

function DueAndDisposals() {
  const due = useDue();
  const waiting = useDispositions();
  const { act, busy } = useAct();
  const confirm = useConfirm();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const items = due.data ?? [];
  const proposals = waiting.data ?? [];
  const open = items.filter((m) => !m.pending_disposition_id);
  const toggle = (id: string) => setChosen((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });
  const proposeMany = async (action: "destroy" | "keep") => {
    const ids = open.filter((m) => chosen.has(m.matter_id)).map((m) => m.matter_id);
    if (!ids.length) return;
    const ok = await confirm({
      title: action === "destroy" ? `Propose destroying the documents of ${ids.length} ${ids.length === 1 ? "matter" : "matters"}?` : `Propose keeping ${ids.length} ${ids.length === 1 ? "matter" : "matters"} for review?`,
      description: "Nothing happens yet: a second person must approve each one.",
      confirmLabel: action === "destroy" ? "Propose destroying" : "Propose keeping",
      destructive: action === "destroy",
    });
    if (!ok) return;
    const done = await act(async () => { for (const id of ids) await propose(id, action); }, `${ids.length} proposed: a second person must approve`);
    if (done) setChosen(new Set());
  };
  return (
    <section className="space-y-3">
      <SectionLabel>Due for a decision ({items.length})</SectionLabel>
      <p className="max-w-3xl text-sm text-muted-foreground">
        Closed matters whose retention period has ended, and that are not under a legal hold. Destroying takes two people: one proposes, another approves.
        The documents are then removed for good; the matter's shell and a certificate remain.
      </p>
      {proposals.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border" data-testid="records-proposals">
          {proposals.map((p) => (
            <li key={p.disposition_id} className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm" data-testid="records-proposal">
              <span>
                <span className="block font-medium">{p.matter_number ? `${p.matter_number} · ` : ""}{p.matter_title}</span>
                <span className="block text-xs text-muted-foreground">
                  {p.action === "destroy" ? "Destroy the documents" : "Keep for further review"} · proposed by {p.proposed_by_name ?? "someone"} on {formatDate(p.proposed_at)}{p.note ? ` · ${p.note}` : ""}
                </span>
              </span>
              {p.can_decide ? (
                <span className="flex gap-2">
                  <Button size="sm" variant={p.action === "destroy" ? "destructive" : "default"} disabled={busy} data-testid="records-approve"
                    onClick={async () => {
                      if (p.action === "destroy" && !(await confirm({ title: `Destroy every document of ${p.matter_title}?`, description: "This cannot be undone. The matter's shell and a certificate remain.", confirmLabel: "Destroy documents" }))) return;
                      void act(() => decide(p.disposition_id, true), p.action === "destroy" ? "Documents destroyed; the certificate is on record" : "Kept for further review");
                    }}>
                    Approve
                  </Button>
                  <Button size="sm" variant="outline" disabled={busy} data-testid="records-refuse" onClick={() => void act(() => decide(p.disposition_id, false), "Refused: kept for another year")}>
                    Refuse
                  </Button>
                </span>
              ) : (
                <span className="text-xs text-muted-foreground">Waiting for a second person</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground" data-testid="records-due-empty">Nothing is due.</p>
      ) : (
        <>
          {chosen.size > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-md bg-wine-soft/50 px-3 py-2 text-sm" role="toolbar" aria-label="Selected matters" data-testid="records-bulk">
              <span className="mr-2 font-medium text-wine">{chosen.size} selected</span>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void proposeMany("destroy")} data-testid="records-bulk-destroy">Propose destroying</Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void proposeMany("keep")} data-testid="records-bulk-keep">Propose keeping</Button>
              <button type="button" className="ml-auto text-muted-foreground hover:text-foreground" onClick={() => setChosen(new Set())}>Clear</button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="records-due">
              <thead className="text-left text-xs text-muted-foreground">
                <tr>
                  <th className="w-10 py-2 pl-1">
                    <input type="checkbox" aria-label="Select every matter not yet proposed" className="h-4 w-4 accent-[var(--wine)]"
                      checked={open.length > 0 && open.every((m) => chosen.has(m.matter_id))}
                      onChange={(e) => setChosen(e.target.checked ? new Set(open.map((m) => m.matter_id)) : new Set())} />
                  </th>
                  <th className="py-2 pr-3 font-medium">Matter</th>
                  <th className="px-3 py-2 font-medium">Closed</th>
                  <th className="px-3 py-2 font-medium">Due since</th>
                  <th className="px-3 py-2 font-medium">Schedule</th>
                  <th className="px-3 py-2 text-right font-medium">Documents</th>
                  <th className="w-44 py-2 pl-3 text-right font-medium">Propose</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((m) => (
                  <tr key={m.matter_id} data-testid="records-due-row">
                    <td className="py-2 pl-1">
                      {!m.pending_disposition_id && (
                        <input type="checkbox" aria-label={`Select ${m.title}`} className="h-4 w-4 accent-[var(--wine)]"
                          checked={chosen.has(m.matter_id)} onChange={() => toggle(m.matter_id)} />
                      )}
                    </td>
                    <td className="py-2 pr-3">{m.matter_number ? `${m.matter_number} · ` : ""}{m.title}<span className="block text-xs text-muted-foreground">{m.client_name}</span></td>
                    <td className="whitespace-nowrap px-3 text-muted-foreground">{m.closed_date ? formatDate(m.closed_date) : ""}</td>
                    <td className="whitespace-nowrap px-3">{formatDate(m.retention_due)}</td>
                    <td className="px-3 text-muted-foreground">{m.schedule_name ?? "Set by hand"}</td>
                    <td className="px-3 text-right tabular-nums">{m.documents}</td>
                    <td className="whitespace-nowrap pl-3 text-right">
                      {m.pending_disposition_id ? <span className="text-xs text-muted-foreground">Proposed</span> : (
                        <span className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" className="h-8 text-destructive" disabled={busy} data-testid="records-propose-destroy" title="Propose destroying the documents; a second person approves"
                            onClick={async () => {
                              if (await confirm({ title: `Propose destroying the documents of “${m.title}”?`, description: "Nothing is destroyed yet: a second person must approve. The matter's shell and a certificate remain.", confirmLabel: "Propose destroying" }))
                                void act(() => propose(m.matter_id, "destroy"), `Destroying “${m.title}” proposed: a second person must approve`);
                            }}>Destroy…</Button>
                          <Button size="sm" variant="ghost" className="h-8" disabled={busy} data-testid="records-propose-keep" title="Propose keeping the matter for review; a second person approves"
                            onClick={() => void act(() => propose(m.matter_id, "keep"), "Proposed: a second person must approve")}>Keep</Button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function Holds() {
  const holds = useHolds();
  const { act, busy } = useAct();
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  const [matter, setMatter] = useState<string | null>(null);
  const askReason = useAskReason();
  const items = holds.data ?? [];
  const release = async (id: string, label: string) => {
    const why = await askReason({ title: `Release the hold “${label}”?`, description: "Its matters go back to their retention schedules. The reason is recorded.", confirmLabel: "Release hold" });
    if (why) void act(() => releaseHold(id, why), "Hold released");
  };
  return (
    <section className="space-y-3">
      <SectionLabel>Legal holds ({items.length})</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        Nothing in a matter under a hold can be deleted, archived or destroyed, by anyone, until the hold is released. Work on the matter goes on.
      </p>
      {items.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border" data-testid="records-holds">
          {items.map((h) => (
            <li key={h.hold_id} className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm" data-testid="records-hold">
              <span>
                <span className="block font-medium">{h.name}</span>
                <span className="block text-xs text-muted-foreground">{h.matters} {h.matters === 1 ? "matter" : "matters"} · since {formatDate(h.created_at)} · {h.reason}</span>
              </span>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void release(h.hold_id, h.name)} data-testid="records-hold-release">Release</Button>
            </li>
          ))}
        </ul>
      )}
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
        e.preventDefault();
        void act(() => createHold(name.trim(), reason.trim(), matter ? [matter] : []), "Hold placed").then((ok) => { if (ok) { setName(""); setReason(""); setMatter(null); } });
      }}>
        <label className="space-y-1 text-xs font-medium"><span className="block">Name of the hold</span>
          <Input className="h-9 w-56" placeholder="e.g. Cascade investigation" maxLength={160} value={name} onChange={(e) => setName(e.target.value)} data-testid="records-hold-name" /></label>
        <label className="space-y-1 text-xs font-medium"><span className="block">Why (recorded)</span>
          <Input className="h-9 w-64" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="records-hold-reason" /></label>
        <div className="w-64"><MatterPicker value={matter} onChange={(m) => setMatter(m?.matter_id ?? null)} placeholder="A matter to hold" testId="records-hold-matter" /></div>
        <Button type="submit" size="sm" disabled={busy || name.trim().length < 2 || reason.trim().length < 3 || !matter} data-testid="records-hold-add">Place hold</Button>
      </form>
    </section>
  );
}

function Schedules() {
  const schedules = useSchedules();
  const { act, busy } = useAct();
  const [name, setName] = useState("");
  const [years, setYears] = useState("7");
  const [action, setAction] = useState<Schedule["action"]>("review");
  const [types, setTypes] = useState("");
  const items = schedules.data ?? [];
  return (
    <section className="space-y-3">
      <SectionLabel>Retention schedules</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        How long a matter is kept after it closes, by matter type, and what happens then. A matter takes its schedule when it closes; the default covers every other type.
      </p>
      <table className="w-full text-sm" data-testid="records-schedules">
        <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Schedule</th><th>Kept for</th><th>Then</th><th>Matter types</th><th>Matters</th><th /></tr></thead>
        <tbody className="divide-y divide-border">
          {items.map((s) => (
            <tr key={s.schedule_id} data-testid="records-schedule-row">
              <td className="py-1.5">{s.name}{s.is_default && <span className="ml-2 rounded bg-secondary px-1.5 py-0.5 text-xs text-muted-foreground">Default</span>}</td>
              <td>
                <input type="number" min={0} max={100} defaultValue={s.years} aria-label={`Years kept under ${s.name}`} disabled={busy} data-testid="records-schedule-years"
                  className="h-8 w-16 rounded-md border border-border bg-background px-2 text-sm"
                  onBlur={(e) => { const n = Number(e.target.value); if (Number.isInteger(n) && n !== s.years) void act(() => saveSchedule({ years: n }, s.schedule_id), "Schedule changed; due dates follow"); }} />
                <span className="ml-1 text-xs text-muted-foreground">years from {s.starts_from === "opened" ? "opening" : "closing"}</span>
              </td>
              <td>{s.action === "destroy" ? "Destroy" : "Review"}</td>
              <td className="text-muted-foreground">{s.matter_types.join(", ") || (s.is_default ? "Every other type" : "None")}</td>
              <td>{s.matters}</td>
              <td className="text-right">
                {!s.is_default && s.matters === 0 && (
                  <Button size="sm" variant="ghost" className="h-7 text-destructive" disabled={busy} data-testid="records-schedule-delete"
                    onClick={() => void act(() => deleteSchedule(s.schedule_id), "Schedule deleted")}>Delete</Button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
        e.preventDefault();
        void act(() => saveSchedule({ name: name.trim(), years: Number(years), action, matter_types: types.split(",").map((t) => t.trim()).filter(Boolean) }), "Schedule added")
          .then((ok) => { if (ok) { setName(""); setTypes(""); } });
      }}>
        <Input className="h-9 w-48" placeholder="Name of a new schedule" aria-label="Name of a new schedule" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="records-schedule-name" />
        <Input className="h-9 w-20" type="number" min={0} max={100} aria-label="Years kept" value={years} onChange={(e) => setYears(e.target.value)} data-testid="records-schedule-new-years" />
        <select value={action} onChange={(e) => setAction(e.target.value as Schedule["action"])} aria-label="What happens then" className={selectClass} data-testid="records-schedule-action">
          <option value="review">then review</option>
          <option value="destroy">then destroy</option>
        </select>
        <Input className="h-9 w-64" placeholder="Matter types, separated by commas" aria-label="Matter types" value={types} onChange={(e) => setTypes(e.target.value)} data-testid="records-schedule-types" />
        <Button type="submit" size="sm" disabled={busy || name.trim().length < 2 || !Number.isInteger(Number(years))} data-testid="records-schedule-add">Add schedule</Button>
      </form>
    </section>
  );
}
