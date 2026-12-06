import { useMediaQuery } from "@/lib/use-media-query";
/** Timesheet: a week as a grid of matters by day; click a cell to add time there. */
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { deleteTime, money, recordTime, stopTimer, usePending, usePickable, useWeek, type TimeEntry } from "@/api/ops";
import { useConfirm } from "@/components/common/Confirm";
import { Icon } from "@/components/common/primitives";
import { Empty, Figures, Loading, Page, PageBar, Panel, Pill, Tabs, useTab } from "@/components/ops/kit";
import { matterPath, OpsMessage, useOpsMutation } from "@/components/ops/shared";
import { dateKey, duration, parseQuick, shiftDay, TimeEntryDialog } from "@/components/ops/TimeEntryDialog";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { formatDate } from "@/lib/format";

const mondayOf = (d: string) => shiftDay(d, -((new Date(`${d}T12:00:00`).getDay() + 6) % 7));
const keyOf = (e: TimeEntry) => e.matter_id ?? `pending:${e.pending_id}`;

export function TimePage() {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useTab(["week", "pending"] as const);
  const chosenDay = params.get("day");
  const [start, setStart] = useState(() => mondayOf(chosenDay ?? dateKey()));
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(start, i));
  // A phone shows one day at a time: today, when this week holds it.
  const phone = useMediaQuery("(max-width: 639px)");
  const day = chosenDay ?? (phone && days.includes(dateKey()) ? dateKey() : null);
  const week = useWeek(start, days[6]);
  const pending = usePending();
  const confirm = useConfirm();
  const { toast } = useApp();
  const [dialog, setDialog] = useState<{ date?: string; matterId?: string; pendingId?: string; entry?: TimeEntry } | null>(
    params.get("new") ? { matterId: params.get("matter") ?? undefined, pendingId: params.get("pending") ?? undefined } : null,
  );
  const stop = useOpsMutation(() => stopTimer());
  const remove = useOpsMutation(deleteTime);
  const items = week.data?.items ?? [];
  const shown = day ? items.filter((e) => e.work_date === day) : items;
  const rows = [...new Map(items.map((e) => [keyOf(e), e])).values()];
  const cell = (key: string, d: string) => items.filter((e) => keyOf(e) === key && e.work_date === d).reduce((a, e) => a + e.minutes, 0);
  const byDay = week.data?.minutes_by_day ?? {};
  const pickDay = (d: string) => setParams((p) => { if (p.get("day") === d) p.delete("day"); else p.set("day", d); return p; }, { replace: true });
  const close = () => { setDialog(null); setParams((p) => { p.delete("new"); p.delete("matter"); p.delete("pending"); return p; }, { replace: true }); };

  return (
    <Page>
      <PageBar title="Time" sub={`${formatDate(start)} to ${formatDate(days[6])}`}
        actions={<>
          <div className="flex items-center rounded-md border border-border bg-card">
            <button type="button" aria-label="Previous week" className="px-2 py-1.5 hover:text-wine" onClick={() => setStart(shiftDay(start, -7))}><Icon name="chevron_left" style={{ fontSize: 18 }} /></button>
            <button type="button" className="border-x border-border px-3 py-1.5 text-[13px] font-semibold hover:text-wine" onClick={() => setStart(mondayOf(dateKey()))}>This week</button>
            <button type="button" aria-label="Next week" className="px-2 py-1.5 hover:text-wine" onClick={() => setStart(shiftDay(start, 7))}><Icon name="chevron_right" style={{ fontSize: 18 }} /></button>
          </div>
          <Button onClick={() => setDialog({})}><Icon name="add" style={{ fontSize: 16 }} />Record time</Button>
        </>}>
        <div className="mt-3"><Tabs label="Timesheet views" value={tab} onChange={setTab} items={[{ key: "week", label: "Week" }, { key: "pending", label: "Pending matters", count: pending.data?.length }]} /></div>
      </PageBar>
      <OpsMessage error={week.error || stop.error || remove.error} onRetry={() => void week.refetch()} />

      {tab === "pending" ? (
        <Panel title="Time waiting for a matter code" hint="Kept with its author, date and narrative until the matter opens and you move it across.">
          {pending.isPending ? <Loading /> : !pending.data?.length ? <Empty icon="hourglass_empty" title="No pending matters">Start one from “Record time” when the matter has no code yet.</Empty> : (
            <div className="overflow-x-auto"><table className="ledger">
              <thead><tr><th>Pending matter</th><th>Client</th><th>Since</th><th className="num">Time</th><th /></tr></thead>
              <tbody>{pending.data.map((p) => (
                <tr key={p.pending_id}>
                  <td className="font-semibold">{p.label}</td><td>{p.client_name || "—"}</td><td>{formatDate(p.created_at)}</td><td className="num font-semibold">{duration(p.minutes)}</td>
                  <td className="num"><Button size="sm" variant="outline" onClick={() => setDialog({ pendingId: p.pending_id })}>Add time</Button></td>
                </tr>))}</tbody>
            </table></div>
          )}
          <p className="border-t border-border px-3.5 py-2 text-xs text-muted-foreground">To move this time, open the matter once it is active and confirm the transfer on its Overview.</p>
        </Panel>
      ) : (
        <>
          <Figures items={[
            { label: "Recorded", value: duration(week.data?.total_minutes ?? 0) },
            { label: "Billable", value: duration(week.data?.billable_minutes ?? 0) },
            { label: "Of a 40h week", value: `${Math.round(((week.data?.total_minutes ?? 0) / 2400) * 100)}%` },
          ]} />
          {week.data?.running && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-wine/30 bg-wine-soft px-3.5 py-2.5 text-[13px] text-wine">
              <Icon name="timer" style={{ fontSize: 18 }} />
              <span className="min-w-0 flex-1 font-semibold">Timer running on {week.data.running.matter_title ?? "a pending matter"}{week.data.running.running_minutes != null && ` · ${duration(week.data.running.running_minutes)}`}</span>
              <Button size="sm" disabled={stop.isPending} onClick={() => stop.mutate(undefined)}>Stop and save</Button>
            </div>
          )}
          <QuickLine />
          {/* The week grid is a desk view; on a phone, pick a day and read its entries below. */}
          <Panel className="max-sm:hidden">
            {week.isPending ? <Loading rows={5} /> : (
              <div className="overflow-x-auto"><table className="ledger" data-testid="week-grid">
                <thead><tr>
                  <th className="min-w-56">Matter</th>
                  {days.map((d) => (
                    <th key={d} className="!px-1 !text-center">
                      <button type="button" aria-pressed={day === d} onClick={() => pickDay(d)} className={cn("w-full rounded px-1 py-0.5 hover:text-wine", d === dateKey() && "text-wine", day === d && "bg-wine-soft text-wine")}>
                        {new Date(`${d}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric" })}
                      </button>
                    </th>))}
                  <th className="num">Total</th>
                </tr></thead>
                <tbody>
                  {rows.map((r) => {
                    const key = keyOf(r);
                    return (
                      <tr key={key}>
                        <td>
                          {r.matter_id ? <Link to={matterPath(r.matter_id)} className="font-semibold hover:text-wine">{r.matter_title}</Link> : <span className="font-semibold">{r.matter_title}</span>}
                          <span className="block text-xs text-muted-foreground">{r.pending ? <Pill tone="warning">Pending matter</Pill> : <span className="font-mono-id">{r.matter_code}</span>}</span>
                        </td>
                        {days.map((d) => {
                          const m = cell(key, d);
                          return (
                            <td key={d} className="!px-1 !py-1 text-center">
                              <button type="button" aria-label={`Add time to ${r.matter_title} on ${formatDate(d)}`}
                                onClick={() => setDialog(r.matter_id ? { matterId: r.matter_id, date: d } : { pendingId: r.pending_id!, date: d })}
                                className={cn("h-9 w-full min-w-12 rounded border border-transparent text-[13px] hover:border-wine/50 hover:bg-card", m ? "bg-wine-soft/60 font-semibold" : "text-muted-foreground/60")}>
                                {m ? +(m / 60).toFixed(2) : "+"}
                              </button>
                            </td>
                          );
                        })}
                        <td className="num font-bold">{duration(items.filter((e) => keyOf(e) === key).reduce((a, e) => a + e.minutes, 0))}</td>
                      </tr>
                    );
                  })}
                  {rows.length > 0 && (
                    <tr><td className="font-bold">Day total</td>{days.map((d) => <td key={d} className="!px-1 text-center font-bold">{byDay[d] ? +(byDay[d] / 60).toFixed(2) : "–"}</td>)}<td className="num font-bold text-wine">{duration(week.data?.total_minutes ?? 0)}</td></tr>
                  )}
                </tbody>
              </table></div>
            )}
            {!week.isPending && rows.length === 0 && <Empty icon="schedule" title="Nothing recorded this week">Type a line above, or use “Record time”.</Empty>}
          </Panel>
          <div className="flex gap-1 sm:hidden" role="group" aria-label="Filter entries by work day">
            {days.map((d) => {
              const dt = new Date(`${d}T12:00:00`);
              const m = byDay[d] ?? 0;
              return (
                <button key={d} type="button" aria-pressed={day === d} onClick={() => pickDay(d)}
                  aria-label={`${dt.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}${m ? `, ${duration(m)}` : ""}`}
                  className={cn("flex flex-1 flex-col items-center rounded border border-border py-1 text-[11px] leading-4", day === d && "border-wine bg-wine-soft text-wine", d === dateKey() && day !== d && "font-semibold")}>
                  <span>{dt.toLocaleDateString("en-GB", { weekday: "short" }).slice(0, 2)}</span>
                  <span className="text-[13px] font-semibold tabular-nums">{dt.getDate()}</span>
                  <span className="tabular-nums text-muted-foreground">{m ? +(m / 60).toFixed(1) : "·"}</span>
                </button>
              );
            })}
          </div>
          {shown.length === 0 && !week.isPending && <p className="text-sm text-muted-foreground sm:hidden">Nothing recorded {day ? `on ${formatDate(day)}` : "this week"}.</p>}
          {shown.length > 0 && (
            <Panel title={day ? `Entries on ${formatDate(day)}` : "Entries"}>
              <div className="overflow-x-auto"><table className="ledger">
                <thead><tr><th>Date</th><th>Matter</th><th>Work</th><th className="num">Time</th><th className="num">Value</th><th /></tr></thead>
                <tbody>{shown.map((e) => (
                  <tr key={e.entry_id}>
                    <td className="whitespace-nowrap">{formatDate(e.work_date)}</td>
                    <td>{e.matter_title}</td>
                    <td>{e.narrative || <span className="text-muted-foreground">No description</span>}{!e.billable && <> <Pill>Non-billable</Pill></>}</td>
                    <td className="num font-semibold">{duration(e.minutes)}</td>
                    <td className="num">{e.value_minor ? money(e.value_minor, e.currency) : "—"}</td>
                    <td className="num whitespace-nowrap">
                      {e.status !== "recorded" ? <Pill tone="success">{e.status === "billed" ? "Billed" : "Written off"}</Pill> : <>
                        <Button size="sm" variant="ghost" onClick={() => setDialog({ entry: e })}>Edit</Button>
                        <Button size="sm" variant="ghost" aria-label={`Delete ${duration(e.minutes)} on ${e.matter_title}`} onClick={async () => {
                          if (await confirm({ title: "Delete this time entry?", description: `${duration(e.minutes)} on ${e.matter_title}`, confirmLabel: "Delete", destructive: true }))
                            remove.mutate(e.entry_id, { onSuccess: () => toast("Time entry deleted") });
                        }}><Icon name="delete" style={{ fontSize: 16 }} /></Button>
                      </>}
                    </td>
                  </tr>))}</tbody>
              </table></div>
            </Panel>
          )}
        </>
      )}
      {dialog && <TimeEntryDialog onClose={close} matterId={dialog.matterId} pendingId={dialog.pendingId} initialDate={dialog.date} entry={dialog.entry} onSaved={(d) => setStart(mondayOf(d))} />}
    </Page>
  );
}

/** "2.5h abc solar reviewed the notice": the duration and matter are read, shown, and saved only on confirm. */
function QuickLine() {
  const [text, setText] = useState("");
  const parsed = parseQuick(text);
  const picks = usePickable(parsed.query);
  const match = parsed.query.length > 1 ? picks.data?.[0] : undefined;
  const { toast } = useApp();
  const save = useOpsMutation(recordTime);
  const ready = !!(parsed.minutes && match);
  return (
    <form className="rounded-lg border border-border bg-card p-2" onSubmit={(e) => {
      e.preventDefault();
      if (!ready || save.isPending) return;
      save.mutate({ ...(match!.kind === "pending" ? { pending_id: match!.pending_id } : { matter_id: match!.matter_id }), minutes: parsed.minutes!, narrative: parsed.narrative, work_date: parsed.date, billable: true },
        { onSuccess: () => { setText(""); toast("Time recorded"); } });
    }}>
      <div className="flex items-center gap-2">
        <Icon name="bolt" className="ml-1 text-wine" style={{ fontSize: 18 }} />
        <input aria-label="Quick record" data-testid="quick-line" value={text} onChange={(e) => setText(e.target.value)}
          className="min-w-0 flex-1 bg-transparent py-1 text-[13px] outline-none placeholder:text-muted-foreground"
          placeholder="Quick record: 2.5h solar: reviewed the show-cause notice   (add “yesterday” for yesterday)" />
        <Button size="sm" disabled={!ready || save.isPending}>Save</Button>
      </div>
      {text && (
        <p className="border-t border-border px-2 pt-1.5 text-xs text-muted-foreground" aria-live="polite">
          {parsed.minutes ? <strong className="text-foreground">{duration(parsed.minutes)}</strong> : "Start with a duration (1.5h, 90m, 1:30)"}
          {" · "}{match ? <strong className="text-foreground">{match.title}{match.matter_code ? ` (${match.matter_code})` : ""}</strong>
            : parsed.query.length > 1 && picks.isSuccess
              ? <span className="text-[var(--color-text-warning)]">No matter you can record on matches “{parsed.query}”. You can record time only on matters you are on; ask the matter's lead to add you.</span>
              : "then the matter name or code, a colon, and what you did"}
          {" · "}{formatDate(parsed.date)}{parsed.narrative && ` · “${parsed.narrative}”`}
        </p>
      )}
      <OpsMessage error={save.error} />
    </form>
  );
}
