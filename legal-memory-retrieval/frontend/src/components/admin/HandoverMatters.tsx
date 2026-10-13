import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { useAdminUsers } from "@/api/access";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";

type PlanRow = {
  matter_id: string; matter_number: string | null; title: string; status: string | null
  team_role: string | null; grant_level: string | null; other_team_role: string | null; other_grant_level: string | null; other_screened: boolean
};
const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
const selectClass = "h-9 rounded-md border border-border bg-background px-2 text-sm";

/**
 * Hand one person's matters to another (plan 21, S11b): someone leaves the firm or moves team. Shows what would
 * change first; nothing happens until it is confirmed with a reason.
 */
export function HandoverMatters() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const users = useAdminUsers();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [plan, setPlan] = useState<PlanRow[] | null>(null);
  const [reason, setReason] = useState("");
  const [keep, setKeep] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const people = (users.data ?? []).filter((u) => u.active !== false);
  const ready = from && to && from !== to;

  const preview = async () => {
    setBusy(true);
    setError(null);
    try {
      setPlan((await apiFetch<{ items: PlanRow[] }>("/api/access/handover/plan", json({ from_member: from, to_member: to }))).items);
    } catch (err) {
      setError(firmError(err));
      setPlan(null);
    } finally {
      setBusy(false);
    }
  };
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await apiFetch<{ moved: number; skipped: { matter_id: string; reason: string }[] }>(
        "/api/access/handover", json({ from_member: from, to_member: to, reason: reason.trim(), keep_from: keep }));
      await queryClient.invalidateQueries();
      toast(`${out.moved} ${out.moved === 1 ? "matter" : "matters"} handed over${out.skipped.length ? ` · ${out.skipped.length} skipped (screened)` : ""}`);
      setPlan(null);
      setReason("");
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="handover">
      <SectionLabel>Hand over matters</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        When someone leaves or moves team: the second person gets the first person's place on each matter (team role and personal access),
        and the first person's place ends. A matter the second person is screened from is skipped.
      </p>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <select value={from} onChange={(e) => { setFrom(e.target.value); setPlan(null); }} aria-label="From" className={selectClass} data-testid="handover-from">
          <option value="">From…</option>
          {people.map((p) => <option key={p.member_id} value={p.member_id}>{p.name}</option>)}
        </select>
        <span className="text-muted-foreground">to</span>
        <select value={to} onChange={(e) => { setTo(e.target.value); setPlan(null); }} aria-label="To" className={selectClass} data-testid="handover-to">
          <option value="">To…</option>
          {people.filter((p) => p.member_id !== from).map((p) => <option key={p.member_id} value={p.member_id}>{p.name}</option>)}
        </select>
        <Button size="sm" variant="outline" disabled={!ready || busy} onClick={() => void preview()} data-testid="handover-preview">See what would change</Button>
      </div>
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {plan && plan.length === 0 && <p className="text-sm text-muted-foreground" data-testid="handover-empty">This person has no place on any matter.</p>}
      {plan && plan.length > 0 && (
        <>
          <table className="w-full text-sm" data-testid="handover-plan">
            <thead className="text-left text-xs text-muted-foreground">
              <tr><th className="py-1.5">Matter</th><th>Their place</th><th>The other person now</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {plan.map((r) => (
                <tr key={r.matter_id}>
                  <td className="py-1.5">{r.matter_number ? `${r.matter_number} · ` : ""}{r.title}</td>
                  <td>{[r.team_role, r.grant_level && `${r.grant_level} access`].filter(Boolean).join(", ")}</td>
                  <td className={r.other_screened ? "text-destructive" : "text-muted-foreground"}>
                    {r.other_screened ? "Screened: will be skipped" : [r.other_team_role, r.other_grant_level && `${r.other_grant_level} access`].filter(Boolean).join(", ") || "Not on it"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-wrap items-center gap-2">
            <Input className="h-9 w-72" placeholder="Why? (recorded on every matter)" aria-label="Reason for the handover" maxLength={500}
              value={reason} onChange={(e) => setReason(e.target.value)} data-testid="handover-reason" />
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} data-testid="handover-keep" /> Keep the first person on these matters too
            </label>
            <Button size="sm" disabled={busy || reason.trim().length < 3} onClick={() => void confirm()} data-testid="handover-confirm">
              Hand over {plan.length} {plan.length === 1 ? "matter" : "matters"}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}
