import { can, useMyAccess } from "@/api/access";
import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { usePeople } from "@/api/resources";
import { DataTable } from "@/components/common/DataTable";
import { Action, EmptyState, Icon, PageHeader, StatusLabel } from "@/components/common/primitives";
import { QueryState } from "@/components/common/QueryState";
import { MatterPicker } from "@/components/common/MatterPicker";
import { useConfirm } from "@/components/common/Confirm";
import { Field, fieldControl } from "@/components/common/Field";
import { useMediaQuery } from "@/lib/use-media-query";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { dueLabel, formatDate, todayISO } from "@/lib/format";
import { cn } from "@/lib/utils";

// Mirrors app/firm/calendar.py (plan 17, P3).
type Scope = "mine" | "team" | "matter" | "firm";
type View = "list" | "week" | "month";
export type CalItem = {
  id: string
  source: "deadline" | "event"
  title: string
  kind: string
  start: string
  end: string
  all_day: boolean
  matter_id: string | null
  matter_code: string | null
  matter_title: string | null
  owner_id: string | null
  owner_name: string | null
  attendees: string[]
  status: string
  location: string
  notes: string | null
  court?: string | null
  /** Court dates only: false until a second lawyer confirms; null when no confirmation applies. */
  confirmed: boolean | null
  confirmed_by?: string | null
  created_by?: string | null
  restricted: boolean
  row_version: number
  can_edit: boolean
}

const SCOPES: { key: Scope; label: string }[] = [
  { key: "mine", label: "Mine" },
  { key: "team", label: "My team" },
  { key: "matter", label: "Matter" },
  { key: "firm", label: "Firm" },
];
const STATUS = ["open", "done", "all"] as const;
const inputCls = fieldControl;
const EVENT_KINDS = ["meeting", "hearing", "filing", "internal", "out_of_office"];
const DEADLINE_KINDS = ["hearing", "filing", "limitation", "compliance"];

function isoDay(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const dayOf = (it: CalItem) => (it.all_day ? it.start.slice(0, 10) : isoDay(new Date(it.start)));
// Missed: an open court date or deadline whose day (the firm's day) has passed. "Yesterday" is missed too.
const isOverdue = (it: CalItem) => it.source === "deadline" && it.status === "open" && dayOf(it) < todayISO();
const timeOf = (it: CalItem) => (it.all_day ? "" : new Date(it.start).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }));

function tone(it: CalItem) {
  if (it.status === "done") return "bg-secondary text-muted-foreground line-through";
  if (isOverdue(it)) return "bg-destructive/10 text-destructive";
  if (it.confirmed === false) return "bg-warning-soft text-warning-ink";
  if (it.source === "event") return "bg-info-soft text-info";
  return "bg-wine-soft text-wine";
}

export function CalendarPage() {
  const { identityKey } = useApp();
  const isMd = useMediaQuery("(min-width: 768px)");
  const [view, setView] = useState<View>("list");
  // A lawyer's own dates first; the team, a matter or the whole firm are one click away.
  const [scope, setScope] = useState<Scope>("mine");
  const [matterId, setMatterId] = useState("");
  const [status, setStatus] = useState<(typeof STATUS)[number]>("open");
  const [cursor, setCursor] = useState(() => new Date());
  const [open, setOpen] = useState<CalItem | null>(null);
  const [creating, setCreating] = useState<"event" | "deadline" | null>(null);
  const [subscribing, setSubscribing] = useState(false);
  const myAccess = useMyAccess();
  const mayAdd = can(myAccess.data, "content.edit");

  // ?missed=1: only the missed dates, all of them.
  const [params, setParams] = useSearchParams();
  const missedOnly = params.get("missed") === "1" && view === "list";
  // The range the view needs: a wide window for the list, the visible grid otherwise.
  const range = useMemo(() => {
    const today = new Date();
    // Missed only: as far back as the server allows (400 days), up to yesterday. The ordinary list: two months back.
    if (view === "list" && missedOnly) return { from: isoDay(addDays(today, -399)), to: isoDay(today) };
    if (view === "list") return { from: isoDay(addDays(today, -60)), to: isoDay(addDays(today, 330)) };
    if (view === "week") {
      const monday = addDays(cursor, -((cursor.getDay() + 6) % 7));
      return { from: isoDay(monday), to: isoDay(addDays(monday, 6)) };
    }
    const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
    const start = addDays(first, -((first.getDay() + 6) % 7));
    return { from: isoDay(start), to: isoDay(addDays(start, 41)) };
  }, [view, cursor, missedOnly]);

  const enabled = Boolean(identityKey) && (scope !== "matter" || Boolean(matterId));
  const cal = useQuery({
    queryKey: [identityKey, "calendar", scope, matterId, range.from, range.to],
    queryFn: () => apiFetch<{ items: CalItem[] }>(
      `/api/calendar?from=${range.from}&to=${range.to}&scope=${scope}${scope === "matter" ? `&matter_id=${encodeURIComponent(matterId)}` : ""}`,
    ).then((r) => r.items),
    enabled,
  });
  const rows = useMemo(
    () => (cal.data ?? []).filter((it) => (missedOnly ? isOverdue(it) : status === "all" || it.status === status)),
    [cal.data, status, missedOnly],
  );
  const query = { ...cal, data: cal.data ? rows : undefined } as typeof cal;
  const unconfirmed = rows.filter((r) => r.confirmed === false).length;

  return (
    <div className="space-y-6">
      <PageHeader
        compact
        title="Calendar"
        count={cal.data ? `${rows.length} ${rows.length === 1 ? "item" : "items"} · ${{ mine: "yours", team: "your team's", matter: "one matter", firm: "the whole firm" }[scope]}${status === "all" ? "" : ` · ${status}`}` : undefined}
        subtitle="Court dates, deadlines and meetings across the matters you can access."
        actions={
          <>
            {/* People whose roles allow no new content (read-only) add nothing here either. */}
            {mayAdd && <Action icon="event" onClick={() => setCreating("event")} testId="calendar-new-event">New event</Action>}
            {mayAdd && <Action icon="gavel" onClick={() => setCreating("deadline")} testId="calendar-new-deadline">New court date</Action>}
            <Action icon="rss_feed" onClick={() => setSubscribing(true)} testId="calendar-subscribe">Subscribe</Action>
          </>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <Segmented value={view} onChange={setView} options={["list", "week", "month"]} testId="calendar-view" />
        <Segmented value={scope} onChange={setScope} options={SCOPES.map((s) => s.key)} labels={Object.fromEntries(SCOPES.map((s) => [s.key, s.label]))}
          testId="calendar-scope" />
        {scope === "matter" && (
          <div className="w-72">
            <MatterPicker value={matterId || null} onChange={(m) => setMatterId(m?.matter_id ?? "")} testId="calendar-matter" />
          </div>
        )}
        <div className="ml-2 flex gap-1.5">
          {STATUS.map((s) => (
            <button key={s} type="button" onClick={() => setStatus(s)}
              className={cn("rounded-full border px-3 py-1.5 text-xs font-medium capitalize transition-colors",
                status === s ? "border-wine bg-wine-soft text-wine" : "border-border text-muted-foreground hover:bg-secondary")}>
              {s}
            </button>
          ))}
        </div>
        {unconfirmed > 0 && (
          <span className="ml-auto rounded-full bg-warning-soft px-2.5 py-1 text-xs text-warning-ink" data-testid="calendar-unconfirmed">
            {unconfirmed} court {unconfirmed === 1 ? "date" : "dates"} awaiting confirmation
          </span>
        )}
      </div>

      {missedOnly && (
        <p className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card px-3 py-2 text-sm" data-testid="calendar-missed-only">
          Showing only missed court dates and deadlines.
          <button type="button" className="font-semibold text-wine hover:underline" onClick={() => setParams((p) => { p.delete("missed"); return p; })}>Show everything</button>
        </p>
      )}
      {scope === "matter" && !matterId ? (
        <EmptyState icon="gavel" title="Choose a matter" />
      ) : (
        <QueryState query={query} isEmpty={(r) => r.length === 0 && view === "list"}
          empty={<EmptyState icon="event" title={missedOnly ? "Nothing missed" : "Nothing here"} description={missedOnly ? "Every past court date and deadline you can see is done." : "Nothing in this view on the matters you can open."} />}>
          {(items) =>
            view === "list" ? <ListView rows={items} onOpen={setOpen} onMissedOnly={missedOnly ? undefined : () => setParams((p) => { p.set("missed", "1"); return p; })} /> :
            view === "week" ? <WeekView rows={items} cursor={cursor} setCursor={setCursor} onOpen={setOpen} /> :
            isMd
              ? <MonthGrid rows={items} cursor={cursor} setCursor={setCursor} onOpen={setOpen} />
              : <MonthAgenda rows={items} cursor={cursor} setCursor={setCursor} onOpen={setOpen} />
          }
        </QueryState>
      )}

      {open && <ItemDialog item={open} onClose={() => setOpen(null)} />}
      {creating && <CreateDialog kind={creating} onClose={() => setCreating(null)} defaultMatter={scope === "matter" ? matterId : ""} />}
      {subscribing && <SubscribeDialog onClose={() => setSubscribing(false)} />}
    </div>
  );
}

function Segmented<T extends string>({ value, onChange, options, labels, testId }: {
  value: T; onChange: (v: T) => void; options: T[]; labels?: Record<string, string>; testId: string;
}) {
  return (
    <div className="inline-flex overflow-hidden rounded-md border border-border" role="tablist">
      {options.map((o) => (
        <button key={o} type="button" role="tab" aria-selected={value === o} onClick={() => onChange(o)} data-testid={`${testId}-${o}`}
          className={cn("px-3 py-1.5 text-xs font-medium capitalize transition-colors",
            value === o ? "bg-wine-soft text-wine" : "text-muted-foreground hover:bg-secondary")}>
          {labels?.[o] ?? o}
        </button>
      ))}
    </div>
  );
}

function Badges({ it }: { it: CalItem }) {
  return (
    <>
      {it.confirmed === false && <span className="ml-1.5 rounded bg-warning-soft px-1 text-xs font-semibold uppercase text-warning-ink" data-testid="badge-unconfirmed">unconfirmed</span>}
      {it.restricted && <Icon name="shield_lock" className="ml-1 align-middle text-muted-foreground" style={{ fontSize: 13 }} />}
    </>
  );
}

function ListView({ rows, onOpen, onMissedOnly }: { rows: CalItem[]; onOpen: (it: CalItem) => void; onMissedOnly?: () => void }) {
  const missed = rows.filter(isOverdue).length;
  return (
    <div className="space-y-3">
    {missed > 0 && (
      <p className="flex items-center gap-1.5 text-sm font-medium text-destructive" data-testid="calendar-missed">
        <Icon name="error" style={{ fontSize: 17 }} />
        {missed === 1 ? "1 deadline was missed and is still open." : `${missed} deadlines were missed and are still open.`} Mark each done, or move its date.
        {onMissedOnly && <button type="button" className="font-semibold text-wine hover:underline" onClick={onMissedOnly}>Show only missed, including older</button>}
      </p>
    )}
    <DataTable
      testId="deadlines-table"
      rows={rows}
      getRowKey={(d) => d.id}
      onRowClick={onOpen}
      columns={[
        {
          key: "due",
          header: "When",
          width: 160,
          render: (d) => (
            <div>
              <div className={cn("flex items-center gap-1 text-sm tabular-nums", isOverdue(d) ? "text-destructive" : "text-foreground")}>
                {isOverdue(d) && <Icon name="error" style={{ fontSize: 15 }} aria-hidden />}
                {formatDate(dayOf(d))} {timeOf(d) && <span className="text-muted-foreground">{timeOf(d)}</span>}
              </div>
              <div className={cn("text-xs", isOverdue(d) ? "font-medium text-destructive" : "text-muted-foreground")}>
                {isOverdue(d) ? `Missed, ${dueLabel(dayOf(d))}` : dueLabel(dayOf(d))}
              </div>
            </div>
          ),
        },
        {
          key: "title",
          header: "What",
          render: (d) => (
            <div>
              <div className="text-foreground">{d.title}<Badges it={d} /></div>
              {d.matter_id && <div className="truncate text-xs text-muted-foreground md:hidden">{d.matter_title}</div>}
              <div className="text-xs capitalize text-muted-foreground">{d.kind.replace(/_/g, " ")}{d.source === "event" ? " · event" : ""}</div>
            </div>
          ),
        },
        {
          key: "matter",
          secondary: true,
          header: "Matter",
          render: (d) => d.matter_id ? (
            <div>
              <div className="font-mono-id text-xs text-muted-foreground">{d.matter_code}</div>
              <div className="text-sm">{d.matter_title}</div>
            </div>
          ) : <span className="text-sm text-muted-foreground">Personal</span>,
        },
        { key: "court", secondary: true, header: "Where", render: (d) => <span className="text-sm text-muted-foreground">{d.location || "—"}</span> },
        { key: "owner", secondary: true, header: "Owner", render: (d) => <span className="text-sm">{d.owner_name || "—"}</span> },
        { key: "status", header: "Status", align: "right", render: (d) => <StatusLabel status={d.status === "done" ? "Resolved" : "Open"} /> },
      ]}
    />
    </div>
  );
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Nav({ label, onPrev, onNext, onToday }: { label: string; onPrev: () => void; onNext: () => void; onToday: () => void }) {
  return (
    <div className="mb-3 flex items-center justify-between">
      <h2 className="font-display text-2xl text-ink">{label}</h2>
      <div className="flex gap-1">
        <Button variant="outline" size="sm" onClick={onToday}>Today</Button>
        <button type="button" aria-label="Previous" onClick={onPrev} className="rounded-md p-1.5 hover:bg-secondary"><Icon name="chevron_left" /></button>
        <button type="button" aria-label="Next" onClick={onNext} className="rounded-md p-1.5 hover:bg-secondary"><Icon name="chevron_right" /></button>
      </div>
    </div>
  );
}

function Chip({ it, onOpen }: { it: CalItem; onOpen: (it: CalItem) => void }) {
  return (
    <button type="button" onClick={() => onOpen(it)}
      title={`${isOverdue(it) ? "Missed: " : ""}${it.title}${it.matter_title ? ` · ${it.matter_title}` : it.matter_code ? ` · ${it.matter_code}` : ""}`}
      aria-label={`${isOverdue(it) ? "Missed. " : ""}${it.confirmed === false ? "Unconfirmed. " : ""}${it.title}${it.matter_title ? `, ${it.matter_title}` : ""}`}
      className={cn("flex w-full items-start gap-1 rounded px-1.5 py-1 text-left text-xs", tone(it))} data-testid="calendar-chip">
      {isOverdue(it) && <Icon name="error" className="mt-px shrink-0" style={{ fontSize: 13 }} aria-hidden />}
      {it.confirmed === false && <Icon name="help" className="mt-px shrink-0" style={{ fontSize: 13 }} aria-hidden />}
      <span className="line-clamp-2 min-w-0">
        {timeOf(it) && <span className="mr-1 tabular-nums">{timeOf(it)}</span>}
        {it.title}
      </span>
    </button>
  );
}

function byDay(rows: CalItem[]) {
  const m = new Map<string, CalItem[]>();
  for (const r of rows) m.set(dayOf(r), [...(m.get(dayOf(r)) ?? []), r]);
  return m;
}

function MonthGrid({ rows, cursor, setCursor, onOpen }: { rows: CalItem[]; cursor: Date; setCursor: (d: Date) => void; onOpen: (it: CalItem) => void }) {
  const days = useMemo(() => {
    const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
    const start = addDays(first, -((first.getDay() + 6) % 7));
    return Array.from({ length: 42 }, (_, i) => addDays(start, i));
  }, [cursor]);
  const map = useMemo(() => byDay(rows), [rows]);
  const today = isoDay(new Date());
  return (
    <div data-testid="calendar-month">
      <Nav label={cursor.toLocaleDateString(undefined, { month: "long", year: "numeric" })}
        onPrev={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1))}
        onNext={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1))} onToday={() => setCursor(new Date())} />
      <div className="grid grid-cols-7 border-l border-t border-border text-sm">
        {WEEKDAYS.map((w) => <div key={w} className="meta-label border-b border-r border-border px-2 py-1.5 text-xs">{w}</div>)}
        {days.map((d) => {
          const key = isoDay(d);
          return (
            <div key={key} className={cn("min-h-[92px] border-b border-r border-border p-1.5", d.getMonth() !== cursor.getMonth() && "bg-secondary/40 text-muted-foreground")}>
              <div className={cn("mb-1 font-mono-id text-xs", key === today && "inline-block rounded bg-wine px-1 text-primary-foreground")}>{d.getDate()}</div>
              <div className="space-y-1">{(map.get(key) ?? []).map((it) => <Chip key={it.id} it={it} onOpen={onOpen} />)}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** The month on a phone: only the days that have something, as a list. */
function MonthAgenda({ rows, cursor, setCursor, onOpen }: { rows: CalItem[]; cursor: Date; setCursor: (d: Date) => void; onOpen: (it: CalItem) => void }) {
  const map = byDay(rows);
  const month = cursor.getMonth();
  const days = [...map.keys()].filter((k) => new Date(`${k}T00:00:00`).getMonth() === month).sort();
  return (
    <div data-testid="calendar-agenda">
      <Nav label={cursor.toLocaleDateString(undefined, { month: "long", year: "numeric" })}
        onPrev={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1))}
        onNext={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1))} onToday={() => setCursor(new Date())} />
      {days.length === 0 ? (
        <p className="py-8 text-sm text-muted-foreground">Nothing scheduled this month.</p>
      ) : (
        <ul className="divide-y divide-border">
          {days.map((k) => (
            <li key={k} className="py-3">
              <div className="mb-1.5 text-sm font-medium">{formatDate(k)} <span className="text-xs font-normal text-muted-foreground">{dueLabel(k)}</span></div>
              <div className="space-y-1">{(map.get(k) ?? []).map((it) => <Chip key={it.id} it={it} onOpen={onOpen} />)}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function WeekView({ rows, cursor, setCursor, onOpen }: { rows: CalItem[]; cursor: Date; setCursor: (d: Date) => void; onOpen: (it: CalItem) => void }) {
  const monday = addDays(cursor, -((cursor.getDay() + 6) % 7));
  const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
  const map = byDay(rows);
  const today = isoDay(new Date());
  return (
    <div data-testid="calendar-week">
      <Nav label={`Week of ${monday.toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}`}
        onPrev={() => setCursor(addDays(cursor, -7))} onNext={() => setCursor(addDays(cursor, 7))} onToday={() => setCursor(new Date())} />
      <div className="grid gap-2 md:grid-cols-7">
        {days.map((d, i) => {
          const key = isoDay(d);
          const items = [...(map.get(key) ?? [])].sort((a, b) => Number(!a.all_day) - Number(!b.all_day) || a.start.localeCompare(b.start));
          return (
            <div key={key} className={cn("min-h-40 rounded-lg border border-border p-2", key === today && "border-wine")}>
              <div className="mb-2 text-xs text-muted-foreground">{WEEKDAYS[i]} <span className="font-mono-id text-foreground">{d.getDate()}</span></div>
              <div className="space-y-1">{items.map((it) => <Chip key={it.id} it={it} onOpen={onOpen} />)}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function useCalWrite() {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "calendar"] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "my-work"] });
      toast(done);
      return true;
    } catch (err) {
      setError(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, error };
}

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

function ItemDialog({ item, onClose }: { item: CalItem; onClose: () => void }) {
  const navigate = useNavigate();
  const { me } = useApp();
  const { run, busy, error } = useCalWrite();
  const confirm = useConfirm();
  const [date, setDate] = useState(item.start.slice(0, 10));
  const isDeadline = item.source === "deadline";
  const base = isDeadline ? `/api/calendar/deadlines/${encodeURIComponent(item.id)}` : `/api/calendar/events/${encodeURIComponent(item.id)}`;
  const mayConfirm = isDeadline && item.confirmed === false && item.can_edit && me?.member_id !== item.owner_id && me?.member_id !== item.created_by;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="calendar-item">
        <DialogHeader>
          <DialogTitle>{item.title}<Badges it={item} /></DialogTitle>
          <DialogDescription>
            {formatDate(dayOf(item))} {timeOf(item)} · <span className="capitalize">{item.kind.replace(/_/g, " ")}</span>
            {item.location ? ` · ${item.location}` : ""}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          {item.matter_id && (
            <button type="button" className="text-left text-wine underline" onClick={() => navigate(`/matters/${item.matter_id}`)}>
              {item.matter_code} — {item.matter_title}
            </button>
          )}
          {item.notes && <p className="whitespace-pre-wrap text-muted-foreground">{item.notes}</p>}
          {isOverdue(item) && (
            <p className="flex items-center gap-1.5 font-medium text-destructive" data-testid="item-missed">
              <Icon name="error" style={{ fontSize: 16 }} /> Missed: this was due {dueLabel(dayOf(item))}. Mark it done if it was kept, or move its date.
            </p>
          )}
          <p className="text-xs text-muted-foreground">
            {item.owner_name ? `Owner: ${item.owner_name}. ` : ""}
            {item.confirmed === true && item.confirmed_by ? `Confirmed by ${item.confirmed_by}.` : ""}
            {item.confirmed === false ? "A second lawyer has not yet checked this date against the order or rules." : ""}
          </p>
          {item.can_edit && (
            <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
              {mayConfirm && (
                <Button size="sm" disabled={busy} data-testid="calendar-confirm"
                  onClick={() => void run(() => apiFetch(`${base}/confirm`, json("POST")), "Court date confirmed").then((ok) => ok && onClose())}>
                  Confirm date
                </Button>
              )}
              {isDeadline && (
                <>
                  <input type="date" className="rounded border border-border bg-background px-1 py-0.5" value={date} onChange={(e) => setDate(e.target.value)}
                    aria-label="Due date" />
                  <Button size="sm" variant="outline" disabled={busy || date === item.start.slice(0, 10)}
                    onClick={() => void run(() => apiFetch(base, json("PATCH", { due_date: date, row_version: item.row_version })), "Date moved").then((ok) => ok && onClose())}>
                    Move
                  </Button>
                  <Button size="sm" variant="outline" disabled={busy}
                    title={item.status === "done" ? "Put it back on the list of open dates" : "It leaves the open deadlines of the matter"}
                    onClick={() => void run(() => apiFetch(base, json("PATCH", { status: item.status === "done" ? "open" : "done" })),
                      item.status === "done" ? `“${item.title}” reopened` : `“${item.title}” marked done`).then((ok) => ok && onClose())}>
                    {item.status === "done" ? "Reopen" : "Mark done"}
                  </Button>
                </>
              )}
              {!isDeadline && (
                <Button size="sm" variant="outline" className="text-destructive" disabled={busy}
                  onClick={async () => {
                    if (await confirm({
                      title: `Delete “${item.title}”?`,
                      description: `${formatDate(dayOf(item))}${item.attendees && item.attendees.length ? ". The other people on it will no longer see it" : ""}. This cannot be undone.`,
                      confirmLabel: "Delete event",
                    }))
                      void run(() => apiFetch(base, json("DELETE")), `“${item.title}” deleted`).then((ok) => ok && onClose());
                  }}>
                  Delete
                </Button>
              )}
            </div>
          )}
          {error && <p className="text-destructive" data-testid="form-error">{error}</p>}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function CreateDialog({ kind, onClose, defaultMatter }: { kind: "event" | "deadline"; onClose: () => void; defaultMatter: string }) {
  const people = usePeople();
  const { run, busy, error } = useCalWrite();
  const [title, setTitle] = useState("");
  const [matterId, setMatterId] = useState(defaultMatter);
  const [day, setDay] = useState(isoDay(addDays(new Date(), 1)));
  const [start, setStart] = useState("10:00");
  const [end, setEnd] = useState("11:00");
  const [allDay, setAllDay] = useState(false);
  const [type, setType] = useState(kind === "event" ? "meeting" : "filing");
  const [location, setLocation] = useState("");
  const [attendees, setAttendees] = useState<string[]>([]);
  const endsBeforeStart = kind === "event" && !allDay && end <= start;
  const inThePast = day < isoDay(new Date());
  const submit = async () => {
    const ok = kind === "event"
      ? await run(() => apiFetch("/api/calendar/events", json("POST", {
          title, kind: type, matter_id: matterId || undefined, all_day: allDay, location, attendees,
          starts_at: allDay ? `${day}T00:00:00` : new Date(`${day}T${start}`).toISOString(),
          ends_at: allDay ? `${day}T23:59:00` : new Date(`${day}T${end}`).toISOString(),
        })), "Event added")
      : await run(() => apiFetch("/api/calendar/deadlines", json("POST", {
          title, kind: type, matter_id: matterId, due_date: day, court: location || undefined,
        })), "Court date added — a second lawyer needs to confirm it");
    if (ok) onClose();
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="calendar-create">
        <DialogHeader>
          <DialogTitle>{kind === "event" ? "New event" : "New court date"}</DialogTitle>
          {kind === "deadline" && <DialogDescription>Hearing, filing and limitation dates stay “unconfirmed” until a second lawyer checks them.</DialogDescription>}
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <Field label="Title">{(f) => <input {...f} className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="calendar-create-title" />}</Field>
          <MatterPicker
            value={matterId || null}
            onChange={(m) => setMatterId(m?.matter_id ?? "")}
            label={kind === "deadline" ? "Matter (required)" : "Matter"}
            status="Open"
            allowNone={kind === "event"}
            noneLabel="Personal (no matter)"
            testId="calendar-create-matter"
          />
          <div className="grid grid-cols-2 gap-3">
            <Field label="Kind">
              {(f) => (
                <select {...f} className={inputCls} value={type} onChange={(e) => setType(e.target.value)}>
                  {(kind === "event" ? EVENT_KINDS : DEADLINE_KINDS).map((k) => <option key={k} value={k}>{k.replace(/_/g, " ")}</option>)}
                </select>
              )}
            </Field>
            <Field label="Date" hint={inThePast ? (kind === "deadline" ? "This date has already passed: it will show as missed." : "This date has passed.") : undefined}>
              {(f) => <input {...f} type="date" className={inputCls} value={day} onChange={(e) => setDay(e.target.value)} data-testid="calendar-create-date" />}
            </Field>
          </div>
          {kind === "event" && (
            <>
              <label className="flex items-center gap-2"><input type="checkbox" checked={allDay} onChange={(e) => setAllDay(e.target.checked)} /> All day</label>
              {!allDay && (
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Starts">{(f) => <input {...f} type="time" className={inputCls} value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
                  <Field label="Ends" error={endsBeforeStart ? "Ends before it starts." : undefined}>{(f) => <input {...f} type="time" className={inputCls} value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
                </div>
              )}
              <fieldset className="space-y-1">
                <legend className="text-xs font-medium text-muted-foreground">Attendees <span className="font-normal">(optional)</span></legend>
                <div className="max-h-32 overflow-y-auto rounded-md border border-border p-1" data-testid="calendar-attendees">
                  {(people.data ?? []).map((p) => (
                    <label key={p.member_id} className="flex min-h-9 cursor-pointer items-center gap-2 rounded px-2 hover:bg-secondary">
                      <input type="checkbox" className="h-4 w-4 accent-[var(--wine)]" checked={attendees.includes(p.member_id)}
                        onChange={(e) => setAttendees((cur) => (e.target.checked ? [...cur, p.member_id] : cur.filter((x) => x !== p.member_id)))} />
                      {p.name}
                    </label>
                  ))}
                </div>
              </fieldset>
            </>
          )}
          <Field label={kind === "event" ? "Location" : "Court or forum"} hint="Optional.">
            {(f) => <input {...f} className={inputCls} value={location} onChange={(e) => setLocation(e.target.value)} />}
          </Field>
          {error && <p className="text-destructive" data-testid="form-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button disabled={busy || !title.trim() || endsBeforeStart || (kind === "deadline" && !matterId)} onClick={() => void submit()} data-testid="calendar-create-save">
              {kind === "event" ? "Add event" : "Add court date"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SubscribeDialog({ onClose }: { onClose: () => void }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const key = [identityKey, "calendar-feed"];
  const status = useQuery({ queryKey: key, queryFn: () => apiFetch<{ active: boolean; last_used_at?: string | null }>("/api/calendar/feed") });
  const [url, setUrl] = useState<string | null>(null);
  const [showRestricted, setShowRestricted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const make = async () => {
    setError(null);
    try {
      const out = await apiFetch<{ url: string }>("/api/calendar/feed", json("POST", { show_restricted: showRestricted }));
      setUrl(out.url);
      await queryClient.invalidateQueries({ queryKey: key });
    } catch (err) {
      setError(firmError(err));
    }
  };
  const revoke = async () => {
    await apiFetch("/api/calendar/feed", json("DELETE"));
    setUrl(null);
    await queryClient.invalidateQueries({ queryKey: key });
    toast("Calendar feed turned off");
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid="calendar-subscribe-dialog">
        <DialogHeader>
          <DialogTitle>Subscribe in Outlook, Apple or Google Calendar</DialogTitle>
          <DialogDescription>
            A private link to your own dates (read-only). Anyone with the link can read it — treat it like a password; make a new
            one or turn it off at any time.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <label className="flex items-start gap-2">
            <input type="checkbox" checked={showRestricted} onChange={(e) => setShowRestricted(e.target.checked)} className="mt-0.5" />
            <span>Show titles of restricted matters (otherwise they appear as “Restricted matter”)</span>
          </label>
          {url && (
            <div className="space-y-1">
              <input readOnly className={`${inputCls} font-mono text-xs`} value={url} onFocus={(e) => e.target.select()} data-testid="calendar-feed-url" />
              <p className="text-xs text-muted-foreground">Copy it now — it is not shown again.</p>
            </div>
          )}
          {!url && status.data?.active && <p className="text-xs text-muted-foreground">A feed is active{status.data.last_used_at ? `, last read ${formatDate(status.data.last_used_at)}` : ""}.</p>}
          {error && <p className="text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            {status.data?.active && <Button variant="outline" className="text-destructive" onClick={() => void revoke()}>Turn off</Button>}
            <Button onClick={() => void make()} data-testid="calendar-feed-create">{status.data?.active ? "Make a new link" : "Create link"}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
