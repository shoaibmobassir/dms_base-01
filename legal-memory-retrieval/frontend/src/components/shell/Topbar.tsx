import { cn } from "@/lib/utils";
import { useCallback, useSyncExternalStore, lazy, Suspense, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Breadcrumbs, BreadcrumbItem } from "@astryxdesign/core/Breadcrumbs";
import { Button } from "@astryxdesign/core/Button";
import { IconButton } from "@astryxdesign/core/IconButton";
import { DropdownMenu } from "@astryxdesign/core/DropdownMenu";
import { HStack } from "@astryxdesign/core/Stack";
import { Avatar } from "@astryxdesign/core/Avatar";
import { Text } from "@astryxdesign/core/Text";
import { Clock, Search, Check } from "lucide-react";
import { useApp } from "@/context/AppContext";
import { useTheme, type Theme } from "@/lib/theme";
import { usePageTitle } from "@/lib/use-page-title";
import { useSurface } from "@/api/surface";
import { useInboxCount } from "@/components/shell/Sidebar";
import { FeedbackDialog } from "@/components/shell/FeedbackDialog";
import { Bell } from "lucide-react";

const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

const QuickTime = lazy(() => import("@/components/ops/TimeEntryDialog").then((m) => ({ default: m.TimeEntryDialog })));

const LABELS: Record<string, string> = {
  ask: "Ask the Firm",
  home: "Firm overview",
  ops: "Matters",
  new: "New matter",
  intake: "Intake",
  time: "Time",
  inbox: "Inbox",
  payments: "Payments",
  billing: "Billing",
  invoices: "Bills",
  chat: "Assistant",
  assistant: "Assistant",
  matters: "Matters",
  clients: "Clients",
  documents: "Documents",
  people: "People",
  calendar: "Calendar",
  arguments: "Arguments",
  settings: "Settings",
  admin: "Admin",
  search: "Search",
  updates: "Updates",
  approvals: "Approvals",
  history: "Draft evolution",
  edit: "Edit",
  write: "Word editor",
  projects: "Projects",
  library: "My library",
  skills: "Prompts & skills",
  templates: "Firm templates",
};

const RECORD_KEYS: Record<string, string> = {
  matters: "matter",
  documents: "document",
  clients: "client",
  people: "person",
  projects: "project",
};

/** A raw record id is not a name. Show a placeholder until the page's title arrives. */
function quietId(raw: string): string {
  const s = decodeURIComponent(raw);
  if (/^(MTR|DOC|CLI|MEM|PRJ|CAL|TPL)-/i.test(s) || /^[0-9a-f]{8}-[0-9a-f-]{20,}$/i.test(s)) return "…";
  return s;
}

/** Title of a record the current page has already loaded (no extra request). */
function useRecordTitle(section: string | undefined, id: string | undefined): string | undefined {
  const queryClient = useQueryClient();
  const { identityKey } = useApp();
  const key = section ? RECORD_KEYS[section] : undefined;
  const read = useCallback((): string | undefined => {
    if (section === "chat" && id) {
      // Conversations: the title from the cached history list (the id is a UUID).
      for (const [, list] of queryClient.getQueriesData<{ id: string; title: string | null }[]>({
        queryKey: [identityKey, "chat-sessions"],
      })) {
        const hit = Array.isArray(list) ? list.find((x) => x.id === id) : undefined;
        if (hit) return hit.title?.trim() || "Untitled conversation";
      }
      return "Conversation";
    }
    if (section === "ask" && id) {
      // Saved answers: the question, from the cached history list.
      for (const [, list] of queryClient.getQueriesData<{ items?: { id: string; query: string }[] }>({
        queryKey: [identityKey, "ask-history"],
      })) {
        const hit = list?.items?.find((x) => x.id === id);
        if (hit) return hit.query.length > 60 ? `${hit.query.slice(0, 57)}…` : hit.query;
      }
      return "Answer";
    }
    if (!key || !id) return undefined;
    for (const [, data] of queryClient.getQueriesData<Record<string, unknown>>({ queryKey: [identityKey, key, id] })) {
      if (!data || typeof data !== "object") continue;
      // A matter's record sits under .matter, a person's under .person; a project also carries its linked matter,
      // so only unwrap .matter on a matter page.
      const rec = ((key === "matter" ? data.matter : key === "person" ? data.person : null) ?? data.project ?? data) as Record<string, unknown>;
      const title = rec.title ?? rec.name;
      if (typeof title === "string") return title;
    }
    if (key === "document") {
      // The editors keep the document under their own keys: find any loaded record of it.
      for (const q of queryClient.getQueryCache().getAll()) {
        const d = q.state.data as Record<string, unknown> | undefined;
        const rec = (d && typeof d === "object" && "document" in d ? (d.document as Record<string, unknown>) : d) ?? undefined;
        if (rec && typeof rec === "object" && rec.document_id === id && typeof rec.title === "string") return rec.title;
      }
    }
    // The page asked for this record and was told it is not there: say so, rather than showing its raw id.
    // Only a real "not there" (404) is said as such; a network or server failure is a temporary problem (F16), so the
    // breadcrumb keeps its neutral name instead of claiming the record does not exist.
    const failed = queryClient.getQueryCache().findAll({ predicate: (q) => q.queryKey.includes(id) && q.state.status === "error" });
    if (key && failed.length) {
      const missing = failed.some((q) => (q.state.error as { status?: number } | null)?.status === 404);
      return missing ? "Not found" : undefined;
    }
    return undefined;
  }, [queryClient, identityKey, key, id, section]);
  // Re-render when the page's query resolves.
  return useSyncExternalStore((cb) => queryClient.getQueryCache().subscribe(cb), read, read);
}

function useBillNumber(id: string | undefined): string | undefined {
  const queryClient = useQueryClient();
  const { identityKey } = useApp();
  const read = useCallback(() => {
    if (!id) return undefined;
    return queryClient.getQueryData<{ invoice_number?: string }>([identityKey, "ops", "invoice", decodeURIComponent(id)])?.invoice_number;
  }, [queryClient, identityKey, id]);
  return useSyncExternalStore((cb) => queryClient.getQueryCache().subscribe(cb), read, read);
}

function Crumbs() {
  const { pathname } = useLocation();
  const surface = useSurface();
  const { firm } = useApp();
  const segs = pathname.split("/").filter(Boolean);
  // A workbench (/work/:kind/:id) sits under its kind of workspace: Projects, Matters or My library.
  const work = segs[0] === "work" ? (segs[1] as "matter" | "project" | "library" | "firm" | undefined) : undefined;
  const recordTitle = useRecordTitle(work ? (work === "project" ? "projects" : work === "matter" ? "matters" : undefined) : segs[0], work ? segs[2] : segs[1]);
  const crumbs: { label: string; to: string }[] = [{ label: firm?.name || "Home", to: "/" }];
  if (work) {
    if (work === "library") crumbs.push({ label: "My library", to: pathname });
    else if (work === "firm") crumbs.push({ label: "Firm templates", to: pathname });
    else {
      crumbs.push(work === "project" ? { label: "Projects", to: "/projects" } : { label: "Matters", to: "/matters" });
      crumbs.push({ label: recordTitle ?? quietId(segs[2] ?? ""), to: pathname });
    }
  } else {
    let acc = "";
    segs.forEach((s, i) => {
      acc += `/${s}`;
      const label = i === 1 && recordTitle ? recordTitle : LABELS[s] || (i === 1 ? quietId(s) : decodeURIComponent(s));
      crumbs.push({ label, to: acc });
    });
  }
  // A bill is named by its number, as on its page (re-read when the bill finishes loading).
  const billNumber = useBillNumber(segs[0] === "billing" && segs[1] === "invoices" ? segs[2] : undefined);
  if (billNumber) crumbs[crumbs.length - 1].label = billNumber;
  // /ops/... screens belong to Matters (new matter) or Intake; there is no /ops page of its own.
  for (const c of crumbs) if (c.to === "/ops") c.to = "/matters";
  // The tab title follows the page: "Matters · Precentis", "Acme v. Union · Precentis".
  usePageTitle(segs.length === 0 ? (surface.matter_ops ? "My workspace" : "Home") : crumbs[crumbs.length - 1].label);
  return (
    <Breadcrumbs label="Breadcrumb">
      {crumbs.map((c, i) => (
        <BreadcrumbItem key={c.to} href={i === crumbs.length - 1 ? undefined : c.to} isCurrent={i === crumbs.length - 1}>
          <span className={cn("inline-block truncate align-bottom", i === 0 ? "max-w-[14rem]" : "max-w-[18rem]")} title={c.label}>{c.label}</span>
        </BreadcrumbItem>
      ))}
    </Breadcrumbs>
  );
}

const THEMES: { value: Theme; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "Match my computer" },
];

/** The bell opens the Inbox and shows the same count as the Inbox in the sidebar: one number, one place. */
function InboxBell() {
  const navigate = useNavigate();
  const n = useInboxCount();
  return (
    <span className="relative inline-flex" data-testid="notifications">
      <IconButton label={n ? `Inbox: ${n} waiting or new` : "Inbox"} variant="ghost" size="sm" icon={<Bell size={16} />} onClick={() => navigate("/inbox")} />
      {n > 0 && (
        <span aria-hidden className="pointer-events-none absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-[var(--color-accent)] px-1 text-center text-[10px] font-semibold leading-4 text-[var(--color-on-accent)]">
          {n > 99 ? "99+" : n}
        </span>
      )}
    </span>
  );
}

/** The bar above every page: where you are, search, record time, notices, and your account. */
export function Topbar({ onOpenCommand }: { onOpenCommand: () => void }) {
  const { me, personas, setPersona, authEnabled, signOut } = useApp();
  const { theme, setTheme } = useTheme();
  const surface = useSurface();
  const navigate = useNavigate();
  const [recording, setRecording] = useState(false);
  const name = me?.name ?? "—";
  const [feedbackOpen, setFeedbackOpen] = useState(false);

  const account = [
    ...(me ? [{ label: "My profile", onClick: () => navigate(`/people/${me.member_id}`) }] : []),
    { label: "Settings", onClick: () => navigate("/settings") },
    { label: "Send feedback", onClick: () => setFeedbackOpen(true) },
    { type: "divider" as const },
    {
      type: "section" as const,
      title: "Appearance",
      items: THEMES.map((t) => ({
        label: t.label,
        onClick: () => setTheme(t.value),
        endContent: theme === t.value ? <Check size={14} aria-label="current" /> : undefined,
      })),
    },
    ...(!authEnabled && personas.length > 0
      ? [
          { type: "divider" as const },
          {
            type: "section" as const,
            title: "View as (development)",
            items: personas.map((p) => ({
              label: p.name,
              description: p.role,
              onClick: () => setPersona(p.member_id),
              endContent: me?.member_id === p.member_id ? <Check size={14} aria-label="current" /> : undefined,
            })),
          },
        ]
      : []),
    ...(authEnabled ? [{ type: "divider" as const }, { label: "Sign out", onClick: signOut }] : []),
  ];

  return (
    <HStack gap={2} vAlign="center" width="100%" data-testid="topbar">
      <div className="hidden min-w-0 flex-1 overflow-hidden md:block">
        <Crumbs />
      </div>
      <button
        type="button"
        onClick={onOpenCommand}
        data-testid="open-command"
        className="flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md border border-border bg-card px-2.5 text-[13px] text-muted-foreground transition-colors hover:border-[var(--color-border-emphasized)] md:w-64 md:flex-none"
      >
        <Search size={15} aria-hidden />
        <span className="flex-1 truncate text-left">Search or jump to…</span>
        <kbd className="hidden rounded border border-border px-1.5 text-[11px] leading-[18px] text-muted-foreground sm:inline">{IS_MAC ? "⌘K" : "Ctrl K"}</kbd>
      </button>
      {surface.matter_ops && (
        <>
          <span data-testid="quick-record-time" className="hidden sm:inline-flex">
            <Button label="Record time" variant="ghost" size="sm" icon={<Clock size={15} />} onClick={() => setRecording(true)} />
          </span>
          <span className="sm:hidden">
            <IconButton label="Record time" variant="ghost" size="sm" icon={<Clock size={16} />} onClick={() => setRecording(true)} />
          </span>
          {recording && (
            <Suspense fallback={null}>
              <QuickTime key={me?.member_id} onClose={() => setRecording(false)} />
            </Suspense>
          )}
        </>
      )}
      <InboxBell />
      <DropdownMenu
        items={account}
        alignment="end"
        menuWidth={260}
        renderTrigger={(props) => (
          <button {...props} type="button" data-testid="user-menu" aria-label={`Account: ${name}`}
            className="flex items-center gap-2 rounded-md py-1 pl-1 pr-1.5 hover:bg-[var(--color-background-muted)]">
            <Avatar name={name} size="sm" tooltip={false} />
            <span className="hidden max-w-[150px] text-left leading-tight lg:block">
              <Text type="label" size="sm" maxLines={1} display="block">{name}</Text>
              <Text type="supporting" size="xsm" color="secondary" maxLines={1} display="block">{me?.role ?? ""}</Text>
            </span>
          </button>
        )}
      />
      <FeedbackDialog open={feedbackOpen} onOpenChange={setFeedbackOpen} />
    </HStack>
  );
}
