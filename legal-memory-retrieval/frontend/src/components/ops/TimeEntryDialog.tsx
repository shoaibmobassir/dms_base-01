import { useState } from "react";
import { can, useMyAccess } from "@/api/access";
import { createPending, recordTime, startTimer, updateTime, usePickable, type TimeEntry } from "@/api/ops";
import { useMatter } from "@/api/resources";
import { Field, fieldControl } from "@/components/common/Field";
import { SearchPicker, type PickerOption } from "@/components/common/SearchPicker";
import { OpsMessage, Status, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";

export function dateKey(date = new Date()) {
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
}

export function shiftDay(date: string, days: number) {
  const local = new Date(`${date}T12:00:00`);
  local.setDate(local.getDate() + days);
  return dateKey(local);
}

export function duration(minutes: number) {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h && m ? `${h}h ${m}m` : h ? `${h}h` : `${m}m`;
}

/** "2.5h solar: reviewed notice" → duration, matter words, narrative, date. */
export function parseQuick(text: string) {
  let rest = text.trim();
  let date = dateKey();
  if (/\byesterday\b/i.test(rest)) { date = shiftDay(date, -1); rest = rest.replace(/\byesterday\b/i, "").trim(); }
  rest = rest.replace(/\btoday\b/i, "").trim();
  const m = /^(\d{1,2}):([0-5]\d)\b|^(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b/i.exec(rest);
  let minutes: number | null = null;
  if (m) {
    minutes = m[1] !== undefined ? Number(m[1]) * 60 + Number(m[2]) : Math.round(Number(m[3]) * (m[4].toLowerCase().startsWith("h") ? 60 : 1));
    rest = rest.slice(m[0].length).replace(/^\s*(for|on)\b/i, "").trim();
  }
  if (!minutes || minutes > 1440) minutes = null;
  const split = /\s*[:—–]\s*|\s+-\s+/.exec(rest);
  const query = (split ? rest.slice(0, split.index) : rest).trim();
  return { minutes, date, query, narrative: split ? rest.slice(split.index + split[0].length).trim() : "" };
}

export function TimeEntryDialog({ onClose, onSaved, matterId, pendingId, initialDate, entry }: {
  onClose: () => void; onSaved?: (date: string) => void; matterId?: string; pendingId?: string; initialDate?: string; entry?: TimeEntry;
}) {
  const me = useMyAccess();
  const { toast } = useApp();
  const preset = matterId || pendingId;
  const matter = useMatter(matterId ?? "");
  const matterCode = matter.data?.matter.matter_code;
  const picks = usePickable(matterId ? matterCode ?? "" : "");
  const [chosen, setChosen] = useState<PickerOption | null>(null);
  const preselected = preset ? picks.data?.find((p) => p.matter_id === preset || p.pending_id === preset) : undefined;
  const option = chosen ?? (preselected ? { id: preselected.kind === "pending" ? `pending:${preselected.pending_id}` : `matter:${preselected.matter_id}`, title: preselected.title } : null);
  const [workDate, setWorkDate] = useState(entry?.work_date ?? initialDate ?? dateKey());
  const [h, setHours] = useState(entry ? String(Math.floor(entry.minutes / 60)) : "");
  const [m, setMinutes] = useState(entry ? String(entry.minutes % 60) : "");
  const [narrative, setNarrative] = useState(entry?.narrative ?? "");
  const [billable, setBillable] = useState(entry?.billable ?? true);
  const [pendingMode, setPendingMode] = useState(false);
  const [pendingLabel, setPendingLabel] = useState("");
  const [pendingClient, setPendingClient] = useState("");
  const save = useOpsMutation(recordTime);
  const edit = useOpsMutation((values: Partial<TimeEntry>) => updateTime(entry!.entry_id, values, entry!.row_version));
  const timer = useOpsMutation(startTimer);
  const pending = useOpsMutation(createPending);
  const busy = save.isPending || edit.isPending || timer.isPending || pending.isPending;
  const minutes = Number(h) * 60 + Number(m);
  const selectedId = option?.id;
  const target = selectedId?.startsWith("pending:")
    ? { pending_id: selectedId.slice("pending:".length) }
    : { matter_id: selectedId?.slice("matter:".length) };

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose(); }}>
      <DialogContent className="max-w-xl">
        <div className="pr-8">
          <DialogTitle>{entry ? "Edit time entry" : "Record time"}</DialogTitle>
          <DialogDescription className="mt-1">Save work against an authorized matter or a pending mandate.</DialogDescription>
        </div>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          if (pendingMode) {
            if (!pendingLabel.trim()) return;
            const made = await pending.mutateAsync({ label: pendingLabel.trim(), client_name: pendingClient.trim() }).catch(() => null);
            if (made) {
              setChosen({ id: `pending:${made.pending_id}`, title: made.label, subtitle: "Pending matter" });
              setPendingMode(false);
              setPendingLabel("");
              setPendingClient("");
            }
            return;
          }
          if (!(entry || selectedId) || !Number.isInteger(minutes) || minutes <= 0) return;
          const fields = { minutes, work_date: workDate, narrative: narrative.trim(), billable };
          const saved = entry ? await edit.mutateAsync(fields).catch(() => null) : await save.mutateAsync({ ...target, ...fields }).catch(() => null);
          if (saved) { toast(entry ? "Time entry updated" : "Time recorded"); onSaved?.(saved.work_date); onClose(); }
        }}>
          {entry ? (
            <div className="rounded-md border border-border p-3 text-sm font-semibold">{entry.matter_title ?? "Time entry"}</div>
          ) : pendingMode ? (
            <div className="space-y-3 rounded-md border border-border p-3">
              <Field label="Pending matter name">{(f) => <input {...f} required maxLength={200} className={fieldControl} value={pendingLabel} onChange={(e) => setPendingLabel(e.target.value)} />}</Field>
              <Field label="Client name (optional)">{(f) => <input {...f} maxLength={200} className={fieldControl} value={pendingClient} onChange={(e) => setPendingClient(e.target.value)} />}</Field>
            </div>
          ) : (
            <>
              <SearchPicker selectedId={selectedId ?? null} selectedLabel={option?.title ?? null} onSelect={setChosen}
                label="Matter" placeholder="Search by matter, client or code" emptyLabel="Select a matter" testId="time-matter" disabled={busy}
                useOptions={(q) => {
                  const choices = usePickable(q);
                  return {
                    isPending: choices.isPending,
                    options: choices.data?.map((p) => ({
                      id: p.kind === "pending" ? `pending:${p.pending_id}` : `matter:${p.matter_id}`,
                      title: p.title,
                      subtitle: [p.kind === "pending" ? "Pending matter" : p.matter_code, p.client_name].filter(Boolean).join(" · "),
                    })) ?? [],
                  };
                }} />
              <OpsMessage error={picks.error} onRetry={() => void picks.refetch()} />
              {can(me.data, "time.record") && <Button size="sm" type="button" variant="ghost" onClick={() => setPendingMode(true)}>Create pending matter</Button>}
            </>
          )}
          {!pendingMode && (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-[1.5fr_1fr_1fr]">
                <Field label="Work date" className="col-span-2 sm:col-span-1">
                  {(f) => <input {...f} type="date" required className={fieldControl} value={workDate} onChange={(e) => setWorkDate(e.target.value)} />}
                </Field>
                <Field label="Hours">{(f) => <input {...f} type="number" min="0" max="24" step="1" placeholder="0" className={fieldControl} value={h} onChange={(e) => setHours(e.target.value)} />}</Field>
                <Field label="Minutes">{(f) => <input {...f} type="number" min="0" max="59" step="1" placeholder="0" className={fieldControl} value={m} onChange={(e) => setMinutes(e.target.value)} />}</Field>
              </div>
              <Field label="Work description">{(f) => <textarea {...f} rows={3} className={fieldControl} value={narrative} onChange={(e) => setNarrative(e.target.value)} />}</Field>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={billable} onChange={(e) => setBillable(e.target.checked)} /> Billable</label>
              {entry?.pending && <Status tone="warning">Pending matter</Status>}
            </>
          )}
          <OpsMessage error={save.error || edit.error || timer.error || pending.error} />
          <div className="flex flex-wrap justify-between gap-2 border-t border-border pt-4">
            {!entry && !pendingMode && billable && workDate === dateKey() && (
              <Button type="button" variant="outline" disabled={!selectedId || busy} onClick={async () => {
                const started = await timer.mutateAsync({ ...target, narrative: narrative.trim() }).catch(() => null);
                if (started) { toast("Timer started"); onSaved?.(started.work_date); onClose(); }
              }}>Start timer</Button>
            )}
            <div className="ml-auto flex flex-wrap gap-2">
              <Button type="button" variant="ghost" disabled={busy}
                onClick={pendingMode ? () => { setPendingMode(false); pending.reset(); } : onClose}>Cancel</Button>
              <Button disabled={busy || (pendingMode ? !pendingLabel.trim() : !(entry || selectedId) || minutes <= 0)}>
                {busy ? "Saving…" : pendingMode ? "Create pending matter" : entry ? "Save changes" : "Save time"}
              </Button>
            </div>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
