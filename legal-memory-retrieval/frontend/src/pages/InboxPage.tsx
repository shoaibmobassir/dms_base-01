/**
 * Inbox: everything that is waiting on you or new for you, in one place. Notices (bills, time, intake, dates),
 * updates on what you follow, and what AI agents propose for your approval. Each row opens its record.
 */
import { lazy, Suspense, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@astryxdesign/core/Button";
import { List, ListItem } from "@astryxdesign/core/List";
import { Text } from "@astryxdesign/core/Text";
import { BellRing, CalendarClock, Clock, Gavel, Mail, ReceiptText } from "lucide-react";
import { useApprovalsCount } from "@/api/agents";
import { useFeedSummary } from "@/api/feed";
import { markRead, useNotifications } from "@/api/ops";
import { useSurface } from "@/api/surface";
import { Tabs, useTab } from "@/components/ops/kit";
import { OpsMessage, useOpsMutation } from "@/components/ops/shared";
import { Block, PageTitle, Quiet, RowsLoading, SectionHead } from "@/components/ux/ui";
import { useWaiting } from "@/pages/TodayPage";
import { UpdatesPage } from "@/pages/UpdatesPage";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const ApprovalsPage = lazy(() => import("@/pages/ApprovalsPage").then((m) => ({ default: m.ApprovalsPage })));

const ICON: [RegExp, typeof Clock][] = [
  [/invoice|payment|overdue/i, ReceiptText], [/deadline|limitation/i, CalendarClock], [/time|pending/i, Clock],
  [/intake|draft/i, Mail], [/matter|conflict/i, Gavel],
];

type InboxTab = "waiting" | "updates" | "proposals";

export function InboxPage() {
  const surface = useSurface();
  const feed = useFeedSummary();
  const approvals = useApprovalsCount(!!surface.agent_protocol);
  const waiting = useWaiting();
  // Agent proposals only when that service answers (a deployment without agent routes says so with 503).
  const agentsOn = !!surface.agent_protocol && !approvals.isError;
  const tabs: InboxTab[] = ["waiting", "updates", ...(agentsOn ? (["proposals"] as const) : [])];
  const [tab, setTab] = useTab<InboxTab>(tabs);

  return (
    <div data-testid="inbox-page">
      <PageTitle title="Inbox" sub="What is waiting on you and what is new for you, from every part of Precentis.">
        <Tabs label="Inbox sections" value={tab} onChange={setTab} items={tabs.map((t) => ({
          key: t,
          label: t === "waiting" ? "Waiting on you" : t === "updates" ? "Updates" : "Agent proposals",
          count: t === "waiting" ? waiting.items.length : t === "updates" ? feed.data?.new ?? 0 : approvals.data ?? 0,
        }))} />
      </PageTitle>
      {tab === "waiting" && (
        <div className="space-y-8">
          <section aria-labelledby="h-inbox-waiting">
            <SectionHead id="h-inbox-waiting" title="Decisions and dates" count={waiting.items.length} />
            <Block>
              {waiting.isPending ? <RowsLoading rows={3} /> : waiting.items.length === 0 ? (
                <Quiet>Nothing is waiting on you.</Quiet>
              ) : (
                <List hasDividers density="compact">
                  {waiting.items.map((w) => (
                    <ListItem key={w.key} href={w.to}
                      startContent={<span className={cn("flex size-7 items-center justify-center rounded-md",
                        w.tone === "danger" ? "bg-[var(--color-error-muted)] text-[var(--color-text-error)]"
                          : w.tone === "warning" ? "bg-[var(--color-warning-muted)] text-[var(--color-text-warning)]"
                          : "bg-[var(--color-background-muted)] text-[var(--color-text-secondary)]")}>{w.icon}</span>}
                      label={w.title} description={w.detail}
                      endContent={w.meta ? <Text type="supporting" color="secondary" hasTabularNumbers>{w.meta}</Text> : undefined} />
                  ))}
                </List>
              )}
            </Block>
          </section>
          {surface.matter_ops && <Notices />}
        </div>
      )}
      {tab === "updates" && <UpdatesPage embedded />}
      {tab === "proposals" && <Suspense fallback={<RowsLoading rows={4} />}><ApprovalsPage embedded /></Suspense>}
    </div>
  );
}

function Notices() {
  const q = useNotifications();
  const navigate = useNavigate();
  const read = useOpsMutation((ids?: string[]) => markRead(ids));
  const [showRead, setShowRead] = useState(false);
  const all = q.data ?? [];
  const unread = all.filter((n) => !n.read_at);
  // Read notices are history: hidden unless asked for, so a settled bill never looks like it still needs you.
  const rows = showRead ? all : unread;
  return (
    <section aria-labelledby="h-inbox-notices">
      <OpsMessage error={q.error || read.error} onRetry={() => void q.refetch()} />
      <SectionHead id="h-inbox-notices" title="Notices" count={unread.length}
        action={<span className="flex gap-1">
          {unread.length > 0 && <Button size="sm" variant="ghost" label="Mark all read" isLoading={read.isPending} onClick={() => read.mutate(undefined)} />}
          {all.length > unread.length && <Button size="sm" variant="ghost" label={showRead ? "Hide read" : `Show read (${all.length - unread.length})`} onClick={() => setShowRead((v) => !v)} />}
        </span>} />
      <Block>
        {q.isPending ? <RowsLoading rows={5} /> : rows.length === 0 ? (
          <Quiet>No unread notices. Messages about bills, payments, time and new matter requests appear here.</Quiet>
        ) : (
          <List hasDividers density="compact">
            {rows.map((n) => {
              const Ico = ICON.find(([r]) => r.test(n.kind))?.[1] ?? BellRing;
              return (
                <ListItem key={n.notification_id}
                  onClick={() => { if (!n.read_at) read.mutate([n.notification_id]); if (n.link.startsWith("/")) navigate(n.link); }}
                  startContent={<span className={cn("relative flex size-7 items-center justify-center rounded-md bg-[var(--color-background-muted)]",
                    n.read_at ? "text-[var(--color-text-secondary)]" : "text-[var(--color-text-accent)]")}>
                    <Ico size={15} />
                    {!n.read_at && <span className="absolute -right-0.5 -top-0.5 size-2 rounded-full bg-[var(--color-accent)]" aria-label="unread" />}
                  </span>}
                  label={<span className={cn(!n.read_at && "font-semibold")}>{n.title}</span>}
                  description={n.body || undefined}
                  endContent={<Text type="supporting" color="secondary" hasTabularNumbers>{formatDateTime(n.created_at)}</Text>}
                />
              );
            })}
          </List>
        )}
      </Block>
    </section>
  );
}
