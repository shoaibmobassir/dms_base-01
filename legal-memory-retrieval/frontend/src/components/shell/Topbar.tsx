import { cn } from "@/lib/utils";
import { Fragment, useCallback, useState, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Icon } from "@/components/common/primitives";
import { PersonAvatar } from "@/components/common/EntityLink";
import { initials, useApp } from "@/context/AppContext";
import { useTheme, type Theme } from "@/lib/theme";
import { usePageTitle } from "@/lib/use-page-title";
import { Notifications } from "@/components/shell/Notifications";
import { FeedbackDialog } from "@/components/shell/FeedbackDialog";

const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

const LABELS: Record<string, string> = {
  ask: "Ask the Firm",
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

function Crumbs() {
  const { pathname } = useLocation();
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
  // The tab title follows the page: "Matters · Precentis", "Acme v. Union · Precentis".
  usePageTitle(segs.length === 0 ? "Home" : crumbs[crumbs.length - 1].label);
  return (
    <nav className="flex min-w-0 items-center gap-1.5 overflow-hidden text-sm" aria-label="Breadcrumb">
      {crumbs.map((c, i) => (
        <Fragment key={c.to}>
          {i > 0 && <Icon name="chevron_right" className="text-muted-foreground" style={{ fontSize: 16 }} />}
          {i === crumbs.length - 1 ? (
            <span className="max-w-[320px] truncate whitespace-nowrap font-medium text-foreground" aria-current="page">{c.label}</span>
          ) : (
            <Link to={c.to} title={c.label}
              className={cn("truncate whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground", i === 0 ? "min-w-0 max-w-[14rem]" : "shrink-0 max-w-[12rem]")}>
              {c.label}
            </Link>
          )}
        </Fragment>
      ))}
    </nav>
  );
}

const THEMES: { value: Theme; label: string; icon: string }[] = [
  { value: "light", label: "Light", icon: "light_mode" },
  { value: "dark", label: "Dark", icon: "dark_mode" },
  { value: "system", label: "System", icon: "contrast" },
];

function ThemeMenu() {
  const { theme, setTheme } = useTheme();
  const current = THEMES.find((t) => t.value === theme) ?? THEMES[2];
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="rounded-md p-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
          aria-label={`Theme: ${current.label}`}
          data-testid="theme-menu"
        >
          <Icon name={current.icon} style={{ fontSize: 20 }} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-40">
        {THEMES.map((t) => (
          <DropdownMenuItem
            key={t.value}
            onClick={() => setTheme(t.value)}
            className={theme === t.value ? "bg-wine-soft text-wine" : undefined}
            data-testid={`theme-${t.value}`}
          >
            <Icon name={t.icon} className="mr-2" style={{ fontSize: 18 }} />
            {t.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function Topbar({
  onOpenCommand,
  onOpenSidebar,
  collapsed,
  onToggleCollapse,
}: {
  onOpenCommand: () => void;
  onOpenSidebar: () => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
}) {
  const { me, personas, setPersona, authEnabled, signOut } = useApp();
  const name = me?.name ?? "—";
  const [feedbackOpen, setFeedbackOpen] = useState(false);

  return (
    <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border bg-paper px-4" data-testid="topbar">
      <button
        type="button"
        onClick={onOpenSidebar}
        className="-ml-2 inline-flex size-11 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary hover:text-foreground lg:hidden"
        aria-label="Open navigation"
        data-testid="mobile-nav-toggle"
      >
        <Icon name="menu" />
      </button>
      <button
        type="button"
        onClick={onToggleCollapse}
        className="hidden text-muted-foreground hover:text-foreground lg:block"
        aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
        title={collapsed ? "Expand navigation" : "Collapse navigation"}
        data-testid="collapse-toggle"
      >
        <Icon name={collapsed ? "left_panel_open" : "left_panel_close"} />
      </button>

      <div className="hidden min-w-0 flex-1 md:block">
        <Crumbs />
      </div>

      <button
        type="button"
        onClick={onOpenCommand}
        data-testid="open-command"
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md border border-border bg-card px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:border-wine/40 md:max-w-sm md:flex-none"
      >
        <Icon name="search" style={{ fontSize: 18 }} />
        <span className="flex-1 truncate whitespace-nowrap text-left">Search<span className="hidden sm:inline"> Precentis…</span></span>
        <kbd className="hidden rounded border border-border bg-secondary px-1.5 py-0.5 font-mono-id text-xs text-muted-foreground sm:inline">
          {IS_MAC ? "⌘K" : "Ctrl K"}
        </kbd>
      </button>

      <div className="ml-auto flex items-center gap-1">
        <Notifications />
        <ThemeMenu />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="ml-1 flex items-center gap-2 rounded-md py-1 pl-1 pr-2 transition-colors hover:bg-secondary"
              data-testid="user-menu"
            >
              <PersonAvatar person={{ name, initials: initials(name) }} size={30} />
              <span className="hidden text-left leading-tight sm:block">
                <span className="block text-sm font-semibold text-foreground">{name}</span>
                <span className="block max-w-[160px] truncate text-xs text-muted-foreground">
                  {[me?.role, me?.office].filter(Boolean).join(" · ")}
                </span>
              </span>
              <Icon name="expand_more" className="text-muted-foreground" style={{ fontSize: 18 }} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-h-[70vh] w-72 overflow-y-auto">
            {!authEnabled && personas.length > 0 && (
              <>
                <DropdownMenuLabel>
                  Viewing as
                  <div className="mt-1 text-xs font-normal text-muted-foreground">
                    Development mode — pick a member to see their access scope
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                {personas.map((p) => (
                  <DropdownMenuItem
                    key={p.member_id}
                    onClick={() => setPersona(p.member_id)}
                    className={me?.member_id === p.member_id ? "bg-wine-soft text-wine" : undefined}
                    data-testid={`persona-${p.member_id}`}
                  >
                    <span className="flex-1">{p.name}</span>
                    <span className="text-xs text-muted-foreground">{p.role}</span>
                  </DropdownMenuItem>
                ))}
                <DropdownMenuSeparator />
              </>
            )}
            {me && (
              <DropdownMenuItem asChild>
                <Link to={`/people/${me.member_id}`}>My profile</Link>
              </DropdownMenuItem>
            )}
            <DropdownMenuItem asChild>
              <Link to="/settings">Settings</Link>
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setFeedbackOpen(true)} data-testid="send-feedback">
              Send feedback
            </DropdownMenuItem>
            {authEnabled && (
              <DropdownMenuItem onClick={signOut} data-testid="sign-out">
                Sign out
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
        <FeedbackDialog open={feedbackOpen} onOpenChange={setFeedbackOpen} />
      </div>
    </header>
  );
}
