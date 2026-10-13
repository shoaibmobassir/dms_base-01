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
  const items = due.data ?? [];
  const proposals = waiting.data ?? [];
  return (
    <section className="space-y-3">
      <SectionLabel>Due for a decision ({items.length})</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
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
                    onClick={() => {
                      if (p.action !== "destroy" || window.confirm(`Destroy every document of ${p.matter_title}? This cannot be undone.`))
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
        <table className="w-full text-sm" data-testid="records-due">
          <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Matter</th><th>Closed</th><th>Due since</th><th>Schedule</th><th>Documents</th><th /></tr></thead>
          <tbody className="divide-y divide-border">
            {items.map((m) => (
              <tr key={m.matter_id} data-testid="records-due-row">
                <td className="py-1.5">{m.matter_number ? `${m.matter_number} · ` : ""}{m.title}<span className="block text-xs text-muted-foreground">{m.client_name}</span></td>
                <td className="text-muted-foreground">{m.closed_date ? formatDate(m.closed_date) : ""}</td>
                <td>{formatDate(m.retention_due)}</td>
                <td className="text-muted-foreground">{m.schedule_name ?? "Set by hand"}</td>
                <td>{m.documents}</td>
                <td className="text-right">
                  {m.pending_disposition_id ? <span className="text-xs text-muted-foreground">Proposed</span> : (
                    <span className="flex justify-end gap-1.5">
                      <Button size="sm" variant="outline" className="h-7" disabled={busy} data-testid="records-propose-destroy"
                        onClick={() => void act(() => propose(m.matter_id, "destroy"), "Proposed: a second person must approve")}>Propose destroying</Button>
                      <Button size="sm" variant="ghost" className="h-7" disabled={busy} data-testid="records-propose-keep"
                        onClick={() => void act(() => propose(m.matter_id, "keep"), "Proposed: a second person must approve")}>Keep</Button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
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
  const items = holds.data ?? [];
  const release = (id: string, label: string) => {
    const why = window.prompt(`Release the hold “${label}”? Its matters go back to their retention schedules. Say why (recorded).`);
    if (why && why.trim().length >= 3) void act(() => releaseHold(id, why.trim()), "Hold released");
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
              <Button size="sm" variant="outline" disabled={busy} onClick={() => release(h.hold_id, h.name)} data-testid="records-hold-release">Release</Button>
            </li>
          ))}
        </ul>
      )}
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
        e.preventDefault();
        void act(() => createHold(name.trim(), reason.trim(), matter ? [matter] : []), "Hold placed").then((ok) => { if (ok) { setName(""); setReason(""); setMatter(null); } });
      }}>
        <Input className="h-9 w-56" placeholder="Name of the hold" aria-label="Name of the hold" maxLength={160} value={name} onChange={(e) => setName(e.target.value)} data-testid="records-hold-name" />
        <Input className="h-9 w-64" placeholder="Why? (recorded)" aria-label="Reason for the hold" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="records-hold-reason" />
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
              <td className="py-1.5">{s.name}{s.is_default && <span className="ml-2 rounded bg-secondary px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">Default</span>}</td>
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
