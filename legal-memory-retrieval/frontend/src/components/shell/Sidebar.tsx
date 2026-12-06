import type { ComponentType, SVGProps } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from "@astryxdesign/core/SideNav";
import { DropdownMenu } from "@astryxdesign/core/DropdownMenu";
import { Divider } from "@astryxdesign/core/Divider";
import {
  BookOpenText,
  Briefcase,
  Building2,
  CalendarDays,
  ClipboardCheck,
  Clock,
  FileText,
  FolderKanban,
  House,
  Inbox,
  Library,
  LayoutDashboard,
  Pin,
  Plus,
  ReceiptText,
  Scale,
  ScrollText,
  Settings,
  ShieldCheck,
  Sparkles,
  Users,
  Files,
  MessageSquareQuote,
} from "lucide-react";
import { useFeedSummary } from "@/api/feed";
import { useApprovalsCount } from "@/api/agents";
import { usePinnedMatters } from "@/api/resources";
import { useWaiting } from "@/pages/TodayPage";
import { useApp } from "@/context/AppContext";
import { can, useMyAccess } from "@/api/access";
import { onSurface, useSurface, type Feature } from "@/api/surface";
import { searchHref } from "@/lib/searchLinks";
import type { Captions } from "@/api/types";

const BILLING_PERMISSIONS = ["billing.manage", "finance.manage", "ops.firm_view"];
const ADMIN_PERMISSIONS = ["users.manage", "teams.manage", "roles.manage", "walls.manage", "audit.read", "settings.manage"];

type IconType = ComponentType<SVGProps<SVGSVGElement>>;
export type NavItemConfig = {
  to: string;
  icon: IconType;
  label: string;
  end?: boolean;
  feature?: Feature;
  /** Hidden when this feature is on (Ask the Firm lives inside the Assistant as Search). */
  unless?: Feature;
  caption?: keyof Captions;
  permissions?: string[];
  /** Other paths that belong to this item (it shows as current on them). */
  also?: string[];
};

/**
 * The whole map of the product, in four short groups. Each item is one place with one name; screens that used to be
 * separate (Updates, Approvals, Payments) are tabs inside the place they belong to.
 */
export const NAV_GROUPS: { label: string; items: NavItemConfig[] }[] = [
  {
    label: "Start",
    items: [
      { to: "/", icon: House as IconType, label: "Home", end: true },
      { to: "/inbox", icon: Inbox as IconType, label: "Inbox", also: ["/updates", "/approvals"] },
      { to: "/chat", icon: Sparkles as IconType, label: "Assistant", feature: "assistant" },
      { to: "/ask", icon: MessageSquareQuote as IconType, label: "Ask the Firm", feature: "ask", unless: "assistant" },
    ],
  },
  {
    label: "Work",
    items: [
      { to: "/matters", icon: Briefcase as IconType, label: "Matters", caption: "matters", also: ["/ops/new", "/work/matter"] },
      { to: "/clients", icon: Building2 as IconType, label: "Clients", caption: "clients" },
      { to: "/documents", icon: FileText as IconType, label: "Documents" },
      { to: "/calendar", icon: CalendarDays as IconType, label: "Calendar", also: ["/deadlines"] },
    ],
  },
  {
    label: "Practice",
    items: [
      { to: "/time", icon: Clock as IconType, label: "Time", feature: "matter_ops" },
      { to: "/billing", icon: ReceiptText as IconType, label: "Billing", feature: "matter_ops", permissions: BILLING_PERMISSIONS, also: ["/payments"] },
      { to: "/ops/intake", icon: ClipboardCheck as IconType, label: "Intake", feature: "matter_ops" },
    ],
  },
  {
    label: "Library",
    items: [
      { to: "/skills", icon: ScrollText as IconType, label: "Prompts & skills", feature: "assistant" },
      { to: "/projects", icon: FolderKanban as IconType, label: "Projects", feature: "projects", also: ["/work/project"] },
      { to: "/library", icon: Library as IconType, label: "My library", feature: "projects", also: ["/work/library"] },
      { to: "/templates", icon: Files as IconType, label: "Templates", feature: "projects", also: ["/work/firm"] },
      { to: "/arguments", icon: Scale as IconType, label: "Arguments", feature: "knowledge" },
      { to: "/people", icon: Users as IconType, label: "People" },
      { to: "/home", icon: LayoutDashboard as IconType, label: "Firm overview", feature: "matter_ops" },
    ],
  },
];

export function testId(label: string) {
  return `nav-${label.replace(/[^a-z]/gi, "-").toLowerCase()}`;
}

function isCurrent(item: NavItemConfig, pathname: string) {
  const match = (p: string) => (p === "/" ? pathname === "/" : pathname === p || pathname.startsWith(`${p}/`));
  return match(item.to) || (item.also ?? []).some(match);
}

/** Everything waiting in the Inbox: decisions, notices, agent proposals. */
export function useInboxCount() {
  const surface = useSurface();
  const feed = useFeedSummary();
  const approvals = useApprovalsCount(!!surface.agent_protocol);
  const waiting = useWaiting();
  // The same list Home shows as "Waiting on you", plus news and agent proposals waiting for a decision. Notices are
  // messages about those same items, so they are not counted twice.
  return waiting.items.length + (feed.data?.new ?? 0) + (approvals.isError ? 0 : approvals.data ?? 0);
}

function Count({ n, label }: { n: number; label: string }) {
  if (!n) return null;
  return (
    <span aria-label={label} data-testid="inbox-count"
      className="min-w-5 rounded-full bg-[var(--color-accent)] px-1.5 text-center text-[11px] font-semibold leading-[18px] text-[var(--color-on-accent)]">
      {n > 99 ? "99+" : n}
    </span>
  );
}

function NewMenu() {
  const navigate = useNavigate();
  const surface = useSurface();
  const items = [
    ...(surface.matter_ops ? [{ label: "New matter", description: "Open a file, get its code", onClick: () => navigate("/ops/new") }] : []),
    ...(surface.matter_ops ? [{ label: "Record time", description: "Against any matter", onClick: () => navigate("/time?new=1") }] : []),
    { label: "Upload documents", description: "Into a matter or your library", onClick: () => navigate("/documents?add=1") },
    ...(surface.assistant ? [{ label: "Start a draft", description: "With the Assistant", onClick: () => navigate("/chat") }] : []),
    ...(surface.ask ? [{ label: "Ask the firm", description: "Find what the firm already knows", onClick: () => navigate(searchHref(surface, {})) }] : []),
  ];
  return (
    <div className="px-2 pb-1" data-testid="new-menu">
      <DropdownMenu
        items={items}
        menuWidth={248}
        button={{ label: "New", variant: "primary", icon: <Plus size={16} />, width: "100%" }}
      />
    </div>
  );
}

export function Sidebar() {
  const { firm } = useApp();
  const { pathname } = useLocation();
  const pinned = usePinnedMatters();
  const me = useMyAccess();
  const surface = useSurface();
  const inbox = useInboxCount();
  const showAdmin = ADMIN_PERMISSIONS.some((p) => can(me.data, p));

  const groups = NAV_GROUPS.map((g) => ({
    ...g,
    items: onSurface(g.items, surface).filter((item) => !item.permissions || item.permissions.some((p) => can(me.data, p))),
  })).filter((g) => g.items.length > 0);

  const label = (item: NavItemConfig) => (item.caption && firm?.captions?.[item.caption]) || item.label;
  const item = (it: NavItemConfig) => (
    <span key={it.to} data-testid={testId(it.label)} className="contents">
      <SideNavItem
        label={label(it)}
        icon={it.icon}
        href={it.to}
        isSelected={isCurrent(it, pathname)}
        endContent={it.to === "/inbox" ? <Count n={inbox} label={`${inbox} waiting`} /> : undefined}
      />
    </span>
  );

  const pinnedItems = (pinned.data ?? []).slice(0, 6);

  return (
    <SideNav
      aria-label="Primary"
      data-testid="sidebar"
      collapsible
      resizable={{ defaultWidth: 236, minWidth: 208, maxWidth: 320, autoSaveId: "precentis.sidebar" }}
      header={
        <SideNavHeading
          heading="Precentis"
          subheading={firm?.name ?? undefined}
          headingHref="/"
          icon={
            <span aria-hidden className="flex size-7 items-center justify-center rounded-md bg-[var(--color-accent)] text-[13px] font-bold text-[var(--color-on-accent)]">
              P
            </span>
          }
        />
      }
      topContent={<NewMenu />}
      footer={
        <SideNavSection title="Manage" isHeaderHidden>
          {showAdmin && (
            <span data-testid={testId("Admin")} className="contents">
              <SideNavItem label="Admin" icon={ShieldCheck as IconType} href="/admin" isSelected={pathname.startsWith("/admin")} />
            </span>
          )}
          <span data-testid={testId("Settings")} className="contents">
            <SideNavItem label="Settings" icon={Settings as IconType} href="/settings" isSelected={pathname.startsWith("/settings")} />
          </span>
        </SideNavSection>
      }
    >
      {groups.map((g, i) =>
        g.label === "Library" ? (
          // The less-daily places sit folded under one row, open when you are in one of them.
          <SideNavSection key={g.label} title={g.label} isHeaderHidden>
            <SideNavItem
              label="Library"
              icon={BookOpenText as IconType}
              collapsible={{ defaultIsCollapsed: !g.items.some((it) => isCurrent(it, pathname)) }}
            >
              {g.items.map(item)}
            </SideNavItem>
          </SideNavSection>
        ) : (
          <SideNavSection key={g.label} title={g.label} isHeaderHidden={i === 0}>
            {g.items.map(item)}
          </SideNavSection>
        ),
      )}
      {pinnedItems.length > 0 && (
        <>
          <Divider />
          <SideNavSection title="Pinned matters" data-testid="sidebar-pinned">
            {pinnedItems.map((m) => (
              <SideNavItem key={m.matter_id} label={m.title} icon={Pin as IconType} size="sm" href={`/matters/${m.matter_id}`}
                isSelected={pathname === `/matters/${m.matter_id}`} />
            ))}
          </SideNavSection>
        </>
      )}
    </SideNav>
  );
}
