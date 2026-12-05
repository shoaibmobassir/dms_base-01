/** My workspace: what needs this person today, seen as the role they are working in. */
import { Link } from "react-router-dom";
import { can, useMyAccess } from "@/api/access";
import { money, useOpsHome, useReceivables, useUnbilled, useWeek, type OpsHome } from "@/api/ops";
import { useSurface } from "@/api/surface";
import { Action } from "@/components/common/primitives";
import { PracticeAsk } from "@/components/ops/PracticeAsk";
import { Empty, Figures, Loading, Page, PageBar, Panel, Pill, QueueRow, Tabs, totals, useTab } from "@/components/ops/kit";
import { invoicePath, matterPath, OpsMessage } from "@/components/ops/shared";
import { dateKey, duration, shiftDay } from "@/components/ops/TimeEntryDialog";
import { dueLabel, formatDate } from "@/lib/format";

type View = "partner" | "associate" | "finance";
const VIEW_LABEL: Record<View, string> = { partner: "Partner", associate: "My work", finance: "Finance" };

export function OpsHomePage() {
  const home = useOpsHome();
  const access = useMyAccess();
  const { ops_assistant } = useSurface();
  const views: View[] = [];
  if (can(access.data, "billing.manage")) views.push("partner");
  views.push("associate");
  if (can(access.data, "finance.manage")) views.push("finance");
  const [view, setView] = useTab<View>(views, "view");

  return (
    <Page>
      <PageBar title="Firm overview" sub={`The practice in figures: approvals, unbilled work, money owed and deadlines · ${new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}`}
        actions={<>
          <Action icon="schedule" to="/time?new=1">Record time</Action>
          {can(access.data, "matters.create") && <Action primary icon="add" to="/ops/new">Open a matter</Action>}
        </>}>
        {views.length > 1 && <div className="mt-3"><Tabs label="View this workspace as" value={view} onChange={setView} items={views.map((v) => ({ key: v, label: VIEW_LABEL[v] }))} /></div>}
      </PageBar>
      {home.isPending ? <Panel><Loading rows={6} /></Panel> : home.isError ? <OpsMessage error={home.error} onRetry={() => void home.refetch()} /> : (
        <>
          {view === "partner" && <Partner data={home.data} />}
          {view === "associate" && <Associate data={home.data} />}
          {view === "finance" && <Finance />}
          {ops_assistant && view !== "associate" && <PracticeAsk />}
        </>
      )}
    </Page>
  );
}

function Partner({ data }: { data: OpsHome }) {
  const c = data.counts;
  return (
    <>
      <Figures items={[
        { label: "Awaiting your approval", value: c.invoices_awaiting_me, note: "invoices with you", to: "/billing?tab=queue" },
        { label: "Unbilled work", value: totals(data.unbilled.total_by_currency), note: `${totals(data.unbilled.stale_by_currency)} older than ${data.unbilled.older_than_days} days`, to: "/billing?tab=unbilled" },
        { label: "Outstanding", value: totals(data.receivables.outstanding_by_currency), note: `${c.clients_with_unpaid_invoices} client(s)`, to: "/payments" },
        { label: "Overdue", value: totals(data.receivables.overdue_by_currency), note: `${c.overdue_invoices} invoice(s)`, to: "/payments?show=overdue", tone: c.overdue_invoices ? "danger" : undefined },
        { label: "My open matters", value: c.active_matters, note: `${c.leading} you lead · ${c.new_this_month} new this month`, to: "/matters" },
      ]} />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <NeedsYou data={data} />
        <div className="space-y-4">
          <Attention data={data} />
          <Deadlines data={data} />
        </div>
      </div>
    </>
  );
}

function NeedsYou({ data }: { data: OpsHome }) {
  const n = data.invoices_awaiting_me.length + data.pending_openings.length + data.intake_drafts.length + data.pending_time.length;
  return (
    <Panel title="Needs you" hint={n ? `${n} item(s), decisions first` : undefined} action={<Link className="text-xs font-semibold text-wine hover:underline" to="/inbox">Inbox</Link>}>
      {n === 0 ? <Empty icon="task_alt" title="Nothing is waiting on you">Approvals, matter openings and pending time land here as they arrive.</Empty> : (
        <ul>
          {data.invoices_awaiting_me.map((i) => <QueueRow key={i.invoice_id} icon="receipt_long" tone="warning" to={invoicePath(i.invoice_id)}
            title={`${i.stage_label}: ${i.client_name ?? i.matter_title}`} detail={`${i.invoice_number} · ${i.matter_title}`} meta={money(i.total_minor, i.currency)} />)}
          {data.pending_openings.map((m) => <QueueRow key={m.matter_id} icon="rule" tone="warning" to={matterPath(m.matter_id)}
            title={`Waiting to open: ${m.title}`} detail={[m.client_name, m.matter_code].filter(Boolean).join(" · ")} />)}
          {data.intake_drafts.map((d) => <QueueRow key={d.draft_id} icon="mail" to={`/ops/intake/${encodeURIComponent(d.draft_id)}`}
            title={`Review draft: ${String(d.extracted.matter_title ?? d.extracted.client_name ?? "New instruction")}`} detail={`From ${d.source} · ${formatDate(d.created_at)}`} />)}
          {data.pending_time.map((p) => <QueueRow key={p.pending_id} icon="hourglass_top" tone="neutral" to="/time?tab=pending"
            title={`Time waiting for a matter code: ${p.label}`} detail={p.client_name} meta={duration(p.minutes)} />)}
        </ul>
      )}
    </Panel>
  );
}

function Attention({ data }: { data: OpsHome }) {
  return (
    <Panel title="Matters needing attention" hint="Why each one is flagged">
      {data.flagged_matters.length === 0 ? <Empty icon="verified" title="No matter you lead is flagged" /> : (
        <ul>{data.flagged_matters.slice(0, 6).map((m) => <QueueRow key={m.matter_id} icon={m.rag === "red" ? "error" : "warning"} tone={m.rag === "red" ? "danger" : "warning"}
          to={matterPath(m.matter_id)} title={m.title} detail={m.reasons.join(" · ")} />)}</ul>
      )}
    </Panel>
  );
}

function Deadlines({ data }: { data: OpsHome }) {
  return (
    <Panel title="Next 30 days" action={<Link className="text-xs font-semibold text-wine hover:underline" to="/calendar">Calendar</Link>}>
      {data.deadlines.length === 0 ? <Empty icon="event_available" title="No dates in the next 30 days">Add key dates on a matter to see them here.</Empty> : (
        <ul>{data.deadlines.slice(0, 6).map((d) => (
          <li key={d.deadline_id} className="border-b border-border/60 last:border-0">
            <Link to={matterPath(d.matter_id)} className="flex items-center gap-3 px-3.5 py-2 hover:bg-wine-soft/40">
              <span className="flex w-10 shrink-0 flex-col items-center rounded border border-border leading-tight">
                <span className="text-[10px] font-bold uppercase text-wine">{new Date(`${d.due_on}T12:00:00`).toLocaleDateString("en-GB", { month: "short" })}</span>
                <span className="text-sm font-bold tabular-nums">{d.due_on.slice(8, 10)}</span>
              </span>
              <span className="min-w-0 flex-1"><span className="block truncate text-[13px] font-semibold">{d.label}</span><span className="block truncate text-xs text-muted-foreground">{d.matter_title}</span></span>
              <Pill tone={d.days_left < 0 ? "danger" : d.days_left <= 7 ? "warning" : "neutral"}>{dueLabel(d.due_on)}</Pill>
            </Link>
          </li>
        ))}</ul>
      )}
    </Panel>
  );
}

function Associate({ data }: { data: OpsHome }) {
  const week = useWeek();
  const monday = week.data?.start ?? shiftDay(dateKey(), -((new Date().getDay() + 6) % 7));
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(monday, i));
  const max = Math.max(480, ...Object.values(data.my_week.minutes_by_day));
  return (
    <>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Panel title="This week" hint={`${duration(data.my_week.total_minutes)} recorded · ${duration(data.my_week.billable_minutes)} billable`}
          action={<Action to="/time" icon="calendar_view_week">Timesheet</Action>}>
          <div className="grid grid-cols-7 gap-2 px-3.5 pb-3 pt-4">
            {days.map((d) => {
              const m = data.my_week.minutes_by_day[d] ?? 0;
              return (
                <Link key={d} to={`/time?day=${d}`} className="group flex flex-col items-center gap-1.5" aria-label={`${formatDate(d)}: ${duration(m)}`}>
                  <span className="text-xs font-semibold tabular-nums">{m ? duration(m) : "–"}</span>
                  <span className="flex h-24 w-full items-end overflow-hidden rounded bg-secondary/70 group-hover:bg-wine-soft">
                    <span className="w-full rounded-t bg-wine-fill" style={{ height: `${(m / max) * 100}%` }} />
                  </span>
                  <span className={d === dateKey() ? "text-xs font-bold text-wine" : "text-xs text-muted-foreground"}>{new Date(`${d}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short" })}</span>
                </Link>
              );
            })}
          </div>
        </Panel>
        <Deadlines data={data} />
      </div>
      <NeedsYou data={data} />
    </>
  );
}

function Finance() {
  const rec = useReceivables(false);
  const unb = useUnbilled(false);
  if (rec.isError) return <OpsMessage error={rec.error} onRetry={() => void rec.refetch()} />;
  if (rec.isPending || unb.isPending) return <Panel><Loading /></Panel>;
  return (
    <>
      <Figures items={[
        { label: "Outstanding", value: totals(rec.data.outstanding_by_currency), to: "/payments" },
        { label: "Overdue", value: totals(rec.data.overdue_by_currency), to: "/payments?show=overdue", tone: Object.keys(rec.data.overdue_by_currency).length ? "danger" : undefined },
        { label: "Unbilled work", value: totals(unb.data?.total_by_currency), to: "/billing?tab=unbilled" },
        { label: "Open invoices", value: rec.data.items.length, to: "/payments" },
      ]} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Panel title="Collect first" hint="Oldest due dates first">
          {rec.data.items.length === 0 ? <Empty icon="payments" title="No invoices are outstanding" /> : (
            <ul>{rec.data.items.slice(0, 8).map((i) => <QueueRow key={i.invoice_id} icon={i.overdue ? "error" : "schedule"} tone={i.overdue ? "danger" : "neutral"} to={invoicePath(i.invoice_id)}
              title={i.client_name ?? i.matter_title} detail={`${i.invoice_number} · ${i.overdue ? `${i.days_overdue}d overdue` : `due ${formatDate(i.due_on)}`}`} meta={money(i.balance_minor, i.currency)} />)}</ul>
          )}
        </Panel>
        <Panel title="Ready to bill" hint="Largest unbilled value first">
          {!unb.data?.items.length ? <Empty icon="receipt_long" title="No unbilled hourly or capped work" /> : (
            <ul>{unb.data.items.slice(0, 8).map((m) => <QueueRow key={m.matter_id} icon="request_quote" to="/billing?tab=unbilled"
              title={m.client_name ?? m.title} detail={`${m.title} · ${m.hours} h since ${formatDate(m.oldest)}`} meta={money(m.value_minor, m.currency)} />)}</ul>
          )}
        </Panel>
      </div>
    </>
  );
}
