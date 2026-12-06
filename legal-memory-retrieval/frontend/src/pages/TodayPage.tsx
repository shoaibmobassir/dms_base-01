/**
 * Home: what to do now. One box to ask, then what is waiting on you, your dates, your matters, and (for people
 * who handle money) where the firm's money stands. Sections follow the signed-in person's role.
 */
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ClipboardCheck,
  FileSignature,
  Hourglass,
  KeyRound,
  MessageSquare,
  ReceiptText,
  ShieldQuestion,
  Plus,
  Clock,
} from "lucide-react";
import { Button } from "@astryxdesign/core/Button";
import { List, ListItem } from "@astryxdesign/core/List";
import { Badge } from "@astryxdesign/core/Badge";
import { Table } from "@astryxdesign/core/Table";
import { Text } from "@astryxdesign/core/Text";
import { can, useMyAccess } from "@/api/access";
import { getMyWork, type MyWork } from "@/api/firm";
import { listAskHistory, useQuestionIdeas } from "@/api/ask";
import { useOpsHome, type OpsHome } from "@/api/ops";
import { useRecentConversations } from "@/api/resources";
import { useRecentDocuments } from "@/api/personal";
import { useSurface } from "@/api/surface";
import { totals } from "@/components/ops/kit";
import { invoicePath, matterPath } from "@/components/ops/shared";
import { dateKey, duration, shiftDay } from "@/components/ops/TimeEntryDialog";
import { AskBox } from "@/components/ux/AskBox";
import { Block, Figure, FigureRow, MoreLink, PageTitle, px, Quiet, RowsLoading, SectionHead } from "@/components/ux/ui";
import { useApp } from "@/context/AppContext";
import { apiFetch } from "@/api/client";
import type { CalItem } from "@/pages/CalendarPage";
import { dueLabel, formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useMediaQuery } from "@/lib/use-media-query";

const MONEY_PERMISSIONS = ["billing.manage", "finance.manage", "ops.firm_view"];

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export type Waiting = { key: string; icon: ReactNode; title: string; detail?: string; to: string; tone?: "danger" | "warning"; meta?: string };

export function waitingItems(w: MyWork | undefined, ops: OpsHome | undefined): Waiting[] {
  const out: Waiting[] = [];
  for (const d of w?.due ?? []) {
    if (d.overdue && d.can_act !== false)
      out.push({ key: `due-${d.deadline_id}`, icon: <AlertTriangle size={16} />, tone: "danger", title: `Missed: ${d.title}`,
        detail: d.matter_title ?? d.matter_number ?? d.matter_code, to: `/matters/${d.matter_id}?tab=deadlines`, meta: formatDate(d.due_date) });
  }
  for (const c of w?.decisions.conflict_checks ?? [])
    out.push({ key: `cc-${c.check_id}`, icon: <ShieldQuestion size={16} />, tone: "warning", title: "Conflict check to decide",
      detail: c.names.join(", "), to: "/ops/intake?view=conflicts", meta: formatDate(c.requested_at) });
  for (const r of w?.decisions.access_requests ?? [])
    out.push({ key: `ar-${r.request_id}`, icon: <KeyRound size={16} />, title: `${r.requester_name ?? "Someone"} asks for ${r.level} access`,
      detail: r.matter_title ?? r.matter_number ?? r.matter_code, to: `/matters/${r.matter_id}?tab=team` });
  for (const inv of ops?.invoices_awaiting_me ?? [])
    out.push({ key: `inv-${inv.invoice_id}`, icon: <ReceiptText size={16} />, title: `Approve bill ${inv.invoice_number}`,
      detail: [inv.client_name, inv.matter_title].filter(Boolean).join(" · "), to: invoicePath(inv.invoice_id), meta: inv.stage_label });
  for (const p of ops?.pending_openings ?? [])
    out.push({ key: `po-${p.matter_id}`, icon: <ClipboardCheck size={16} />, title: `Waiting to open: ${p.title}`,
      detail: [p.client_name, p.matter_code].filter(Boolean).join(" · "), to: matterPath(p.matter_id) });
  for (const d of ops?.intake_drafts ?? [])
    out.push({ key: `dr-${d.draft_id}`, icon: <FileSignature size={16} />, title: `New matter request (${d.source})`,
      detail: String((d.extracted as { title?: string }).title ?? "Check the details and open it"), to: `/ops/intake/${d.draft_id}`, meta: formatDate(d.created_at) });
  for (const p of ops?.pending_time ?? [])
    out.push({ key: `pt-${p.pending_id}`, icon: <Hourglass size={16} />, title: `Time waiting for a matter: ${p.label}`,
      detail: p.client_name, to: "/time?tab=pending", meta: duration(p.minutes) });
  for (const c of w?.comments ?? [])
    out.push({ key: `cm-${c.comment_id}`, icon: <MessageSquare size={16} />, title: `${c.author_name ?? "A colleague"} commented on ${c.title}`,
      detail: c.body, to: `/documents/${c.document_id}` });
  return out;
}

/** What is waiting on the signed-in person: the one list Home, the Inbox and the sidebar count all use. */
export function useWaiting() {
  const { identityKey } = useApp();
  const surface = useSurface();
  const work = useQuery({ queryKey: [identityKey, "my-work"], queryFn: getMyWork, enabled: Boolean(identityKey) });
  const ops = useOpsHome(!!surface.matter_ops);
  const items = waitingItems(work.data, surface.matter_ops ? ops.data : undefined);
  return { items, work, ops, isPending: work.isPending };
}

export function TodayPage() {
  const { me } = useApp();
  const surface = useSurface();
  const access = useMyAccess();
  const navigate = useNavigate();
  const { items: waiting, work, ops } = useWaiting();
  const opsData = surface.matter_ops ? ops.data : undefined;
  const ideas = useQuestionIdeas(3);
  const seesMoney = surface.matter_ops && MONEY_PERMISSIONS.some((p) => can(access.data, p));
  const first = (me?.name ?? "").split(" ")[0];

  const practiceQs = surface.assistant && surface.matter_ops
    ? (seesMoney ? ["Which invoices are overdue?", "Where do we have unbilled work?"] : ["What deadlines do I have this week?", "How many hours have I recorded this week?"])
    : [];
  const suggestions = [...practiceQs, ...(ideas ?? [])].slice(0, 4);
  const today = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const missed = waiting.filter((w) => w.tone === "danger").length;
  const summary = [
    today,
    waiting.length ? `${waiting.length} waiting on you` : "nothing waiting on you",
    missed ? `${missed} missed date${missed > 1 ? "s" : ""}` : null,
  ].filter(Boolean).join(" · ");

  return (
    <div data-testid="today">
      <PageTitle
        title={first ? `${greeting()}, ${first}` : greeting()}
        sub={summary}
        actions={surface.matter_ops ? (
          <>
            <Button label="Record time" icon={<Clock size={15} />} onClick={() => navigate("/time?new=1")} />
            {can(access.data, "matters.create") && <Button label="New matter" variant="primary" icon={<Plus size={15} />} onClick={() => navigate("/ops/new")} />}
          </>
        ) : undefined}
      />

      <div className="mb-8">
        <AskBox suggestions={suggestions} testId="ask" />
      </div>

      <div className="grid grid-cols-1 gap-x-8 gap-y-8 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-8">
          <section aria-labelledby="h-waiting" data-testid="home-waiting">
            <SectionHead id="h-waiting" title="Waiting on you" count={waiting.length} action={surface.matter_ops ? <MoreLink to="/inbox">Inbox</MoreLink> : undefined} />
            <Block>
              {work.isPending ? <RowsLoading rows={3} /> : waiting.length === 0 ? (
                <Quiet>Nothing needs you right now. New decisions, missed dates and bills to approve appear here.</Quiet>
              ) : (
                <List hasDividers density="compact">
                  {waiting.slice(0, 8).map((w) => (
                    <ListItem key={w.key} href={w.to}
                      startContent={<span className={cn("flex size-7 items-center justify-center rounded-md",
                        w.tone === "danger" ? "bg-[var(--color-error-muted)] text-[var(--color-text-error)]"
                          : w.tone === "warning" ? "bg-[var(--color-warning-muted)] text-[var(--color-text-warning)]"
                          : "bg-[var(--color-background-muted)] text-[var(--color-text-secondary)]")}>{w.icon}</span>}
                      label={w.title}
                      description={w.detail}
                      endContent={w.meta ? <Text type="supporting" color="secondary" hasTabularNumbers>{w.meta}</Text> : undefined}
                    />
                  ))}
                </List>
              )}
            </Block>
            {waiting.length > 8 && <div className="mt-2"><MoreLink to="/inbox">{waiting.length - 8} more in Inbox</MoreLink></div>}
          </section>

          {seesMoney && opsData && <Money data={opsData} />}

          <MyMatters work={work.data} loading={work.isPending} />
        </div>

        <aside className="min-w-0 space-y-8">
          <ComingUp />
          {surface.matter_ops && opsData && <MyWeek data={opsData} />}
          <Recent />
        </aside>
      </div>
    </div>
  );
}

function MyMatters({ work, loading }: { work?: MyWork; loading: boolean }) {
  const rows = (work?.matters ?? []).slice(0, 8);
  const wide = useMediaQuery("(min-width: 768px)");
  return (
    <section aria-labelledby="h-matters" data-testid="home-matters">
      <SectionHead id="h-matters" title="Your matters" count={work?.matters.length} action={<MoreLink to="/matters?mine=1">All matters</MoreLink>} />
      <Block>
        {loading ? <RowsLoading rows={4} /> : rows.length === 0 ? (
          <Quiet action={<MoreLink to="/matters">Browse matters</MoreLink>}>You are not on any matter yet.</Quiet>
        ) : !wide ? (
          <List hasDividers density="compact">
            {rows.map((m) => (
              <ListItem key={m.matter_id} href={matterPath(m.matter_id)} label={m.title}
                description={[m.client_name, m.next_due ? `next ${dueLabel(m.next_due)}` : null].filter(Boolean).join(" · ")}
                endContent={<StatusBadge status={m.status} />} />
            ))}
          </List>
        ) : (
          <Table
            density="compact"
            hasHover
            data={rows}
            idKey="matter_id"
            columns={[
              { key: "title", header: "Matter", renderCell: (m) => (
                <Link to={matterPath(m.matter_id)} className="block min-w-0 hover:underline">
                  <span className="block truncate font-medium text-[var(--color-text-primary)]">{m.title}</span>
                  <span className="block truncate text-[12px] text-[var(--color-text-secondary)]">{[m.matter_code, m.client_name].filter(Boolean).join(" · ")}</span>
                </Link>
              ) },
              { key: "role_on_matter", header: "Your role", width: px(120), renderCell: (m) => <Text type="supporting" color="secondary">{m.role_on_matter}</Text> },
              { key: "next_due", header: "Next date", width: px(130), renderCell: (m) => m.next_due
                ? <Text type="supporting" hasTabularNumbers>{dueLabel(m.next_due)}</Text>
                : <Text type="supporting" color="secondary">—</Text> },
              { key: "status", header: "Status", width: px(100), renderCell: (m) => <StatusBadge status={m.status} /> },
            ]}
          />
        )}
      </Block>
    </section>
  );
}

export function StatusBadge({ status }: { status?: string | null }) {
  const s = (status ?? "").toLowerCase();
  const variant = s === "open" || s === "active" ? "success" : s === "pending" || s === "on hold" || s === "on_hold" ? "warning" : s === "restricted" ? "error" : "neutral";
  return <Badge variant={variant} label={status ? status[0].toUpperCase() + status.slice(1).replace("_", " ") : "—"} />;
}

function ComingUp() {
  // The calendar's own "My dates" (court dates, hearings, events and MatterOps deadlines on my matters), so Home and
  // the Calendar always list the same dates.
  const { identityKey } = useApp();
  const from = dateKey();
  const to = shiftDay(from, 14);
  const cal = useQuery({
    queryKey: [identityKey, "calendar", "mine", from, to],
    queryFn: () => apiFetch<{ items: CalItem[] }>(`/api/calendar?from=${from}&to=${to}&scope=mine`),
    enabled: Boolean(identityKey),
  });
  const items = (cal.data?.items ?? []).filter((d) => d.status === "open").slice(0, 6);
  const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`);
  return (
    <section aria-labelledby="h-dates" data-testid="home-dates">
      <SectionHead id="h-dates" title="Coming up" hint="Next 14 days on your matters" action={<MoreLink to="/calendar">Calendar</MoreLink>} />
      <Block>
        {cal.isPending ? <RowsLoading rows={3} /> : items.length === 0 ? (
          <Quiet>No dates in the next 14 days on your matters.</Quiet>
        ) : (
          <List hasDividers density="compact">
            {items.map((d) => (
              <ListItem key={`${d.source}-${d.id}`} href={d.matter_id ? `/matters/${d.matter_id}?tab=deadlines` : "/calendar"}
                startContent={<span className="w-10 shrink-0 text-center"><span className="block text-[11px] font-semibold uppercase leading-3 text-[var(--color-text-accent)]">{day(d.start).toLocaleDateString("en-IN", { month: "short" })}</span><span className="block text-[17px] font-semibold tabular-nums leading-5">{day(d.start).getDate()}</span></span>}
                label={d.title}
                description={[d.kind.replace(/_/g, " "), d.matter_title].filter(Boolean).join(" · ")} />
            ))}
          </List>
        )}
      </Block>
    </section>
  );
}

function MyWeek({ data }: { data: OpsHome }) {
  const navigate = useNavigate();
  const w = data.my_week;
  const start = shiftDay(dateKey(), -((new Date().getDay() + 6) % 7));
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(start, i));
  const max = Math.max(60, ...days.map((d) => w.minutes_by_day[d] ?? 0));
  return (
    <section aria-labelledby="h-week" data-testid="home-week">
      <SectionHead id="h-week" title="Your week" action={<MoreLink to="/time">Timesheet</MoreLink>} />
      <Block>
        <div className="flex items-end justify-between gap-4 px-4 pt-3">
          <div>
            <span className="block text-[20px] font-semibold tabular-nums leading-6">{duration(w.total_minutes)}</span>
            <span className="text-[12px] text-[var(--color-text-secondary)]">{duration(w.billable_minutes)} billable</span>
          </div>
          {w.running ? <Badge variant="success" label="Timer running" /> : <Button size="sm" label="Add time" onClick={() => navigate("/time?new=1")} />}
        </div>
        <div className="flex h-16 items-end gap-1.5 px-4 pb-3 pt-2" aria-label="Hours by day this week">
          {days.map((d) => {
            const m = w.minutes_by_day[d] ?? 0;
            const isToday = d === dateKey();
            return (
              <div key={d} className="flex flex-1 flex-col items-center gap-1" title={`${new Date(`${d}T12:00:00`).toLocaleDateString("en-IN", { weekday: "long" })}: ${duration(m)}`}>
                <div className={cn("w-full rounded-sm", isToday ? "bg-[var(--color-accent)]" : "bg-[var(--color-border-emphasized)]")} style={{ height: `${Math.max(3, (m / max) * 40)}px` }} />
                <span className={cn("text-[10px]", isToday ? "font-semibold text-[var(--color-text-accent)]" : "text-[var(--color-text-secondary)]")}>
                  {new Date(`${d}T12:00:00`).toLocaleDateString("en-IN", { weekday: "narrow" })}
                </span>
              </div>
            );
          })}
        </div>
      </Block>
    </section>
  );
}

function Money({ data }: { data: OpsHome }) {
  const c = data.counts;
  return (
    <section aria-labelledby="h-money" data-testid="home-money">
      <SectionHead id="h-money" title="Money" hint={data.scope === "firm" ? "Across the firm" : "On your matters"} action={<MoreLink to="/billing">Billing</MoreLink>} />
      <FigureRow>
        <Figure label="Bills to approve" value={c.invoices_awaiting_me} note="with you" to="/billing?tab=queue" />
        <Figure label="Not yet billed" value={totals(data.unbilled.total_by_currency)} note={`${totals(data.unbilled.stale_by_currency)} older than ${data.unbilled.older_than_days} days`} to="/billing?tab=unbilled" />
        <Figure label="Owed to the firm" value={totals(data.receivables.outstanding_by_currency)} note={`${c.clients_with_unpaid_invoices} client${c.clients_with_unpaid_invoices === 1 ? "" : "s"}`} to="/billing?tab=payments" />
        <Figure label="Overdue" value={totals(data.receivables.overdue_by_currency)} note={`${c.overdue_invoices} bill${c.overdue_invoices === 1 ? "" : "s"}`} to="/billing?tab=payments&show=overdue" tone={c.overdue_invoices ? "danger" : undefined} />
      </FigureRow>
    </section>
  );
}

function Recent() {
  const { identityKey } = useApp();
  const surface = useSurface();
  const docs = useRecentDocuments(5);
  const convos = useRecentConversations();
  const questions = useQuery({ queryKey: [identityKey, "ask-history"], queryFn: () => listAskHistory(), enabled: !!identityKey && !!surface.ask });
  const items = [
    ...(surface.assistant ? (convos.data ?? []).slice(0, 3).map((c) => ({ key: `c-${c.id}`, to: `/chat/${c.id}`, title: c.title || "Untitled conversation", meta: `Assistant · ${formatDate(c.updated_at)}` })) : []),
    ...(questions.data?.items ?? []).slice(0, 3).map((h) => ({ key: `q-${h.id}`, to: `/ask?${new URLSearchParams({ q: h.query })}`, title: h.query, meta: `Ask the Firm · ${formatDate(h.asked_at)}` })),
  ];
  const recentDocs = docs.data ?? [];
  return (
    <>
      <section aria-labelledby="h-recent-docs" data-testid="home-recent-documents">
        <SectionHead id="h-recent-docs" title="Recent documents" action={<MoreLink to="/documents?view=recent">All recent</MoreLink>} />
        <Block>
          {docs.isPending ? <RowsLoading rows={2} /> : recentDocs.length === 0 ? (
            <Quiet>Documents you open appear here.</Quiet>
          ) : (
            <List hasDividers density="compact">
              {recentDocs.map((d) => (
                <ListItem key={d.document_id} href={`/documents/${d.document_id}`} label={d.title}
                  description={[d.matter_title, d.last_at ? formatDate(d.last_at) : null].filter(Boolean).join(" · ")} />
              ))}
            </List>
          )}
        </Block>
      </section>
      {items.length > 0 && (
        <section aria-labelledby="h-recent" data-testid="home-recent">
          <SectionHead id="h-recent" title="Recent questions" />
          <Block>
            <List hasDividers density="compact">
              {items.map((it) => <ListItem key={it.key} href={it.to} label={it.title} description={it.meta} />)}
            </List>
          </Block>
        </section>
      )}
    </>
  );
}

