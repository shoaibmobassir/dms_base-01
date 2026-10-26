import { Fragment } from "react";
import { useFeedSummary } from "@/api/feed";
import { useApprovalsCount } from "@/api/agents";
import { Link, NavLink, useLocation } from "react-router-dom";
import { cn } from "@/lib/utils";
import { Icon } from "@/components/common/primitives";
import { usePinnedMatters, useRecentConversations } from "@/api/resources";
import { useApp } from "@/context/AppContext";
import { can, useMyAccess } from "@/api/access";
import { onSurface, useSurface, type Feature } from "@/api/surface";
import type { Captions } from "@/api/types";

// Admin shows only for people who administer something (plan §5).
const ADMIN_PERMISSIONS = ["users.manage", "teams.manage", "roles.manage", "walls.manage", "audit.read", "settings.manage"];

type NavItemConfig = { to: string; icon: string; label: string; end?: boolean; hint?: string; feature?: Feature; caption?: keyof Captions };

// Navigation decided in docs/ui-roadmap/00_ROADMAP.md §5 (Q7). Research joins "Work"
// when its page ships (P7) — the sidebar only lists sections that exist.
export const NAV_GROUPS: { label: string; items: NavItemConfig[] }[] = [
  {
    label: "Work",
    items: [
      { to: "/", icon: "home", label: "Home", end: true },
      { to: "/updates", icon: "notifications", label: "Updates", hint: "Waiting on you, and what you follow" },
      { to: "/chat", icon: "edit_note", label: "Assistant", hint: "Draft and review documents", feature: "assistant" },
      { to: "/ask", icon: "manage_search", label: "Ask the Firm", hint: "Find what the firm already knows", feature: "ask" },
      { to: "/approvals", icon: "fact_check", label: "Approvals", hint: "What AI agents propose on your matters, for you to decide", feature: "agent_protocol" },
      { to: "/matters", icon: "gavel", label: "Matters", caption: "matters" },
      { to: "/calendar", icon: "event", label: "Calendar" },
    ],
  },
  {
    // Every place a document can live, together, so "where is my file?" has one answer.
    label: "Files",
    items: [
      { to: "/documents", icon: "description", label: "Documents", hint: "Everything you can open" },
      { to: "/projects", icon: "folder_special", label: "Projects", hint: "Shared working folders", feature: "projects" },
      { to: "/library", icon: "person_book", label: "My library", hint: "Only you, and who you share with", feature: "projects" },
      { to: "/templates", icon: "library_books", label: "Templates", hint: "The firm's templates and precedents", feature: "projects" },
    ],
  },
  {
    label: "Knowledge",
    items: [
      { to: "/arguments", icon: "balance", label: "Arguments", feature: "knowledge" },
      { to: "/clients", icon: "apartment", label: "Clients", caption: "clients" },
      { to: "/people", icon: "groups", label: "People" },
    ],
  },
  {
    label: "Manage",
    items: [{ to: "/settings", icon: "settings", label: "Settings" }],
  },
];

function NavItem({ item, collapsed }: { item: NavItemConfig; collapsed?: boolean }) {
  const { firm } = useApp();
  const text = (item.caption && firm?.captions?.[item.caption]) || item.label;
  return (
    <NavLink
      to={item.to}
      end={item.end}
      title={collapsed ? text : item.hint}
      data-testid={`nav-${item.label.replace(/[^a-z]/gi, "-").toLowerCase()}`}
      className={({ isActive }) =>
        cn(
          "group relative flex items-center gap-3 rounded-md py-2 pl-3 pr-2 text-sm transition-colors duration-150",
          collapsed && "justify-center px-0",
          isActive ? "bg-wine-soft font-semibold text-wine" : "text-foreground/75 hover:bg-secondary hover:text-foreground",
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive && <span className="absolute left-0 top-1/2 h-5 -translate-y-1/2 rounded-full bg-wine" style={{ width: 3 }} />}
          <Icon
            name={item.icon}
            style={{ fontSize: 20 }}
            className={cn(isActive ? "text-wine" : "text-muted-foreground group-hover:text-foreground")}
          />
          {item.to === "/updates" && <UpdatesCount collapsed={collapsed} />}
          {item.to === "/approvals" && <ApprovalsCount collapsed={collapsed} />}
          {!collapsed && (
            <span className="min-w-0 truncate">{text}</span>
          )}
        </>
      )}
    </NavLink>
  );
}

/** Agents' proposals waiting for this person, beside Approvals. Nothing when there is nothing. */
function ApprovalsCount({ collapsed }: { collapsed?: boolean }) {
  const count = useApprovalsCount(true);
  const n = count.data ?? 0;
  if (!n) return null;
  return (
    <span data-testid="approvals-count" aria-label={`${n} waiting for your decision`}
      className={cn("absolute rounded-full bg-wine-fill px-1.5 text-xs font-semibold leading-4 text-white", collapsed ? "right-1 top-1" : "right-2 top-1/2 -translate-y-1/2")}>
      {n > 99 ? "99+" : n}
    </span>
  );
}

/** How much is new or waiting, beside Updates. Nothing when there is nothing. */
function UpdatesCount({ collapsed }: { collapsed?: boolean }) {
  const summary = useFeedSummary();
  const n = (summary.data?.new ?? 0) + (summary.data?.waiting ?? 0);
  if (!n) return null;
  return (
    <span data-testid="updates-count" aria-label={`${n} new or waiting`}
      className={cn("absolute rounded-full bg-wine-fill px-1.5 text-xs font-semibold leading-4 text-white", collapsed ? "right-1 top-1" : "right-2 top-1/2 -translate-y-1/2")}>
      {n > 99 ? "99+" : n}
    </span>
  );
}

function ShortcutList({
  label,
  testId,
  items,
  shortScreenLimit,
}: {
  label: string;
  testId: string;
  items: { key: string; to: string; title: string; hint?: string; icon: string }[];
  /** On screens under 900px tall, hide items past this many. */
  shortScreenLimit?: number;
}) {
  const { pathname } = useLocation();
  if (items.length === 0) return null;
  return (
    <div className="mb-5" data-testid={testId}>
      <div className="meta-label px-3 pb-1.5 text-xs">{label}</div>
      <div className="space-y-0.5">
        {items.map((it, i) => (
          <Link
            key={it.key}
            to={it.to}
            title={it.title}
            className={cn(
              "flex items-center gap-2.5 rounded-md py-1.5 pl-3 pr-2 text-[13px] transition-colors",
              shortScreenLimit != null && i >= shortScreenLimit && "[@media(max-height:900px)]:hidden",
              pathname === it.to ? "bg-secondary text-foreground" : "text-foreground/70 hover:bg-secondary hover:text-foreground",
            )}
          >
            <Icon name={it.icon} className="text-muted-foreground" style={{ fontSize: 16 }} />
            <span className="min-w-0 flex-1 truncate">{it.title}</span>
            {it.hint && <span className="shrink-0 font-mono-id text-xs text-muted-foreground">{it.hint}</span>}
          </Link>
        ))}
      </div>
    </div>
  );
}

export function Sidebar({ collapsed, onNavigate, onShortcuts }: { collapsed?: boolean; onNavigate?: () => void; onShortcuts?: () => void }) {
  const { firm } = useApp();
  const pinned = usePinnedMatters();
  const recent = useRecentConversations();
  const firmMeta = [firm?.descriptor, firm?.office].filter(Boolean).join(" · ");

  const me = useMyAccess();
  const showAdmin = ADMIN_PERMISSIONS.some((p) => can(me.data, p));
  const surface = useSurface();
  const navGroups = NAV_GROUPS.map((g) =>
    g.label === "Manage" && showAdmin ? { ...g, items: [{ to: "/admin", icon: "admin_panel_settings", label: "Admin" }, ...g.items] } : g,
  )
    .map((g) => ({ ...g, items: onSurface(g.items, surface) }))
    .filter((g) => g.items.length > 0);

  return (
    <nav className="flex h-full flex-col bg-paper" aria-label="Primary" data-testid="sidebar" onClick={onNavigate}>
      <Link to="/" className={cn("flex items-center gap-2.5 px-5 pb-4 pt-5", collapsed && "justify-center px-0")}>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-wine-fill text-primary-foreground">
          <span className="font-display text-lg leading-none">P</span>
        </div>
        {!collapsed && <div className="font-display text-lg text-ink">Precentis</div>}
      </Link>

      {!collapsed && firm?.name && (
        <div className="mx-3 mb-2 truncate px-3 text-[13px] font-semibold text-ink" title={firmMeta ? `${firm.name} · ${firmMeta}` : firm.name} data-testid="firm-identity">
          {firm.name}
        </div>
      )}

      <div className="flex-1 overflow-y-auto px-3 pb-6 pt-2">
        {navGroups.map((group, gi) => (
          <Fragment key={group.label}>
          <div className="mb-5">
            {!collapsed && <div className="meta-label px-3 pb-1.5 text-xs">{group.label}</div>}
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavItem key={item.to} item={item} collapsed={collapsed} />
              ))}
            </div>
          </div>
          {/* Pinned matters sit right under Work, where they are seen without scrolling. */}
          {gi === 0 && !collapsed && (
            <ShortcutList
              label="Pinned matters"
              testId="sidebar-pinned"
              items={(pinned.data ?? []).slice(0, 6).map((m) => ({
                key: m.matter_id,
                to: `/matters/${m.matter_id}`,
                title: m.title,
                icon: "push_pin",
              }))}
            />
          )}
          </Fragment>
        ))}

        {!collapsed && (
          <>
            <ShortcutList
              label="Recent conversations"
              testId="sidebar-recent"
              shortScreenLimit={3}
              items={(recent.data ?? []).slice(0, 5).map((s) => ({
                key: s.id,
                to: `/chat/${s.id}`,
                title: s.title || "Untitled conversation",
                icon: "chat_bubble",
              }))}
            />
            {(recent.data ?? []).length > 3 && (
              <Link
                to="/chat?history=open"
                className="-mt-4 mb-5 block rounded-md py-1.5 pl-3 text-xs font-medium text-wine hover:bg-secondary"
                data-testid="sidebar-all-conversations"
              >
                All conversations
              </Link>
            )}
          </>
        )}
      </div>

      {!collapsed && onShortcuts && (
        <div className="border-t border-border px-3 py-2 [@media(pointer:coarse)]:hidden">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onShortcuts();
            }}
            data-testid="sidebar-shortcuts"
            className="flex w-full items-center gap-2.5 rounded-md py-1.5 pl-3 pr-2 text-[13px] text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
          >
            <Icon name="keyboard" style={{ fontSize: 16 }} /> Keyboard shortcuts
          </button>
        </div>
      )}
    </nav>
  );
}
