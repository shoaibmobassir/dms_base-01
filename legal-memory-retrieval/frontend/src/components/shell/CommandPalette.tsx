import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  CommandDialog,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";
import { Icon } from "@/components/common/primitives";
import { useClients, useDocuments, usePinnedMatters, useSearch } from "@/api/resources";
import { useRecentMatters } from "@/api/personal";
import { firmNumber } from "@/lib/matterRef";
import type { SearchResult } from "@/api/types";
import { useDebounced } from "@/lib/use-debounced";
import { useTheme } from "@/lib/theme";
import { useApp } from "@/context/AppContext";
import { can, useMyAccess } from "@/api/access";
import { apiFetch } from "@/api/client";
import { onSurface, useSurface, type Feature } from "@/api/surface";
import { searchHref } from "@/lib/searchLinks";
import { cn } from "@/lib/utils";

type Entry = { id: string; label: string; icon: string; words?: string; testId?: string; accent?: boolean; run: () => void };

const QUICK_LINKS: { label: string; to: string; icon: string; feature?: Feature; unless?: Feature }[] = [
  { label: "Home", to: "/", icon: "home" },
  { label: "Time", to: "/time", icon: "schedule", feature: "matter_ops" },
  { label: "Billing", to: "/billing", icon: "receipt_long", feature: "matter_ops" },
  { label: "Intake", to: "/ops/intake", icon: "rule", feature: "matter_ops" },
  { label: "Ask the Firm", to: "/ask", icon: "manage_search", feature: "ask", unless: "assistant" },
  { label: "Assistant", to: "/chat", icon: "edit_note", feature: "assistant" },
  { label: "Matters", to: "/matters", icon: "gavel" },
  { label: "Clients", to: "/clients", icon: "apartment" },
  { label: "Documents", to: "/documents", icon: "description" },
  { label: "Projects", to: "/projects", icon: "folder_special", feature: "projects" },
  { label: "Prompts, skills & workflows", to: "/skills", icon: "auto_stories", feature: "assistant" },
  { label: "My library", to: "/library", icon: "person_book", feature: "projects" },
  { label: "Firm templates", to: "/templates", icon: "library_books", feature: "projects" },
  { label: "People", to: "/people", icon: "groups" },
  { label: "Calendar", to: "/calendar", icon: "event" },
  { label: "Arguments", to: "/arguments", icon: "balance", feature: "knowledge" },
];

/** Render a snippet whose hit words are wrapped in << >> (the search API's markers). */
function Snippet({ text }: { text: string }) {
  const parts = text.replace(/\s+/g, " ").trim().split(/(<<.*?>>)/g);
  return (
    <span className="block truncate text-xs text-muted-foreground" data-testid="search-snippet">
      {parts.map((part, i) =>
        part.startsWith("<<") && part.endsWith(">>") ? (
          <mark key={i} className="rounded-sm bg-wine-soft px-0.5 text-ink">
            {part.slice(2, -2)}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </span>
  );
}

function PaletteNote({ children, testId }: { children: React.ReactNode; testId?: string }) {
  return (
    <div role="status" data-testid={testId} className="px-3 py-3 text-sm text-muted-foreground">
      {children}
    </div>
  );
}

// Other words people use for a page, so "deadline" finds the Calendar and "file" finds Documents.
const PAGE_WORDS: Record<string, string> = {
  "/calendar": "deadline deadlines court date hearing diary missed",
  "/documents": "files file papers",
  "/matters": "cases case files",
  "/library": "personal drafts my files",
  "/skills": "prompt library skills workflows playbooks templates instructions",
  "/templates": "precedents forms",
  "/ask": "question research knowledge",
  "/chat": "assistant draft",
  "/people": "lawyers staff directory colleagues",
  "/clients": "client conflicts intake",
};

const KIND: Record<SearchResult["kind"], { heading: string; icon: string; path: string }> = {
  matter: { heading: "Matters", icon: "gavel", path: "/matters" },
  document: { heading: "Documents", icon: "description", path: "/documents" },
  client: { heading: "Clients", icon: "apartment", path: "/clients" },
  member: { heading: "People", icon: "person", path: "/people" },
};

export function CommandPalette({
  open,
  setOpen,
}: {
  open: boolean;
  setOpen: (v: boolean | ((o: boolean) => boolean)) => void;
}) {
  const myAccess = useMyAccess();
  const navigate = useNavigate();
  const { theme, setTheme } = useTheme();
  const surface = useSurface();
  const { toast } = useApp();
  const [input, setInput] = useState("");
  const pinned = usePinnedMatters();
  const recentMatters = useRecentMatters(8);
  const q = useDebounced(input.trim(), 200);
  const search = useSearch(q);
  // Firm search stays matter-only (plan 22 D3). The person's own projects and library are found separately, by title,
  // and labelled as theirs.
  const clients = useClients({ q: q.length >= 2 ? q : undefined });
  const clientRows = q.length >= 2 ? (clients.data?.items ?? []).slice(0, 5) : [];
  const ownLibrary = useDocuments({ q, homes: "all", home_kind: "library", limit: 5, enabled: q.length >= 2 });
  const ownProjects = useDocuments({ q, homes: "all", home_kind: "project", limit: 5, enabled: q.length >= 2 });
  const yours = [...(ownLibrary.data?.items ?? []), ...(ownProjects.data?.items ?? [])]
    .filter((d) => d.title.toLowerCase().includes(q.toLowerCase()));

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, [setOpen]);

  useEffect(() => {
    if (!open) setInput("");
  }, [open]);

  const go = (to: string) => {
    setOpen(false);
    navigate(to);
  };

  // "85423", "85423.4" or "#85423": a document number goes straight to that document (and version).
  const docRef = /^#?\d{1,12}(\.\d{1,5})?$/.test(input.trim()) ? input.trim().replace(/^#/, "") : null;
  const goToNumber = async (ref: string) => {
    try {
      const found = await apiFetch<{ document_id: string; version_id: string | null; is_current_version: boolean }>(
        `/api/documents/by-number/${encodeURIComponent(ref)}`,
      );
      const version = found.version_id && !found.is_current_version ? `?version=${encodeURIComponent(found.version_id)}` : "";
      go(`/documents/${encodeURIComponent(found.document_id)}${version}`);
    } catch {
      toast("No document with that number, or you cannot open it");
    }
  };

  const results = q.length >= 2 ? (search.data ?? []) : [];
  // Live work first: an archived or closed matter only after the open ones, so Enter opens what you mean.
  const rank = (r: SearchResult) => (/archiv|closed/i.test(r.status ?? "") ? 2 : /hold|pending/i.test(r.status ?? "") ? 1 : 0);
  const groups = (Object.keys(KIND) as SearchResult["kind"][])
    .map((kind) => ({ kind, rows: results.filter((r) => r.kind === kind).map((r, i) => ({ r, i })).sort((a, b) => rank(a.r) - rank(b.r) || a.i - b.i).map((x) => x.r) }))
    .filter((g) => g.rows.length > 0);

  // Pages and actions are one list. Empty box: all of them, actions first. Typing: only those that match, first, so
  // "calendar" or "new matter" is the first row and Enter takes it.
  const showAdmin = ["settings.manage", "users.manage", "roles.manage", "teams.manage", "auth.manage", "walls.manage", "audit.read", "records.manage", "integrations.manage"].some((p) => can(myAccess.data, p));
  const actions: Entry[] = [
    ...(surface.assistant ? [{ id: "new-conversation", label: "New Assistant conversation", icon: "edit_note", words: "draft chat", testId: "command-new-conversation", run: () => go("/chat"), accent: true }] : []),
    ...(can(myAccess.data, "content.edit") ? [{ id: "add-documents", label: "Add documents to a matter", icon: "upload_file", words: "upload file", testId: "command-add-documents", run: () => go("/documents?add=1"), accent: true }] : []),
    ...(surface.projects && can(myAccess.data, "content.edit") ? [{ id: "new-project", label: "New project", icon: "create_new_folder", words: "start", testId: "command-new-project", run: () => go("/projects?new=1"), accent: true }] : []),
    ...(surface.projects && can(myAccess.data, "content.edit") ? [{ id: "upload-library", label: "Upload to My library", icon: "person_book", words: "personal files", run: () => go("/library"), accent: true }] : []),
    ...(can(myAccess.data, "matters.create") ? [{ id: "new-matter", label: "New matter", icon: "add", words: "open start", run: () => go(surface.matter_ops ? "/ops/new" : "/matters?new=1"), accent: true }] : []),
    ...(surface.matter_ops ? [{ id: "record-time", label: "Record time", icon: "schedule", words: "timesheet add timer", run: () => go("/time?new=1"), accent: true }] : []),
    { id: "theme", label: `Switch to ${theme === "dark" ? "light" : "dark"} theme`, icon: "contrast", words: "dark light mode appearance", run: () => { setTheme(theme === "dark" ? "light" : "dark"); setOpen(false); } },
    ...(surface.assistant ? [{ id: "history", label: "Open conversation history", icon: "history", words: "recent conversations", run: () => go("/chat?history=open") }] : []),
  ];
  const pages: Entry[] = [
    ...onSurface(QUICK_LINKS, surface).map((l) => ({ id: l.to, label: l.label, icon: l.icon, words: PAGE_WORDS[l.to], run: () => go(l.to) })),
    { id: "/inbox", label: "Inbox", icon: "inbox", words: "updates news following waiting notices approvals", run: () => go("/inbox") },
    { id: "/settings", label: "Settings", icon: "settings", words: "profile access keys password", run: () => go("/settings") },
    ...(showAdmin ? [{ id: "/admin", label: "Admin", icon: "admin_panel_settings", words: "administration roles teams walls audit records", run: () => go("/admin") }] : []),
  ];
  const needle = input.trim().toLowerCase();
  const matches = (e: Entry) => needle.split(/\s+/).every((w) => `${e.label} ${e.words ?? ""}`.toLowerCase().includes(w));
  const matchedEntries = needle ? [...actions, ...pages].filter(matches) : [];

  // The first row shown is the one Enter takes, whenever what is shown changes (results arrive after typing).
  const firstValue = docRef ? `goto-number ${docRef}`
    : matchedEntries[0] ? `${matchedEntries[0].id} ${matchedEntries[0].label}`
    : yours[0] ? `own-${yours[0].document_id}`
    : groups[0] ? `${groups[0].kind}-${groups[0].rows[0].id}`
    : input.trim().length >= 2 ? `search-all ${input}`
    : input.trim().length === 1 ? `ask ${input}`
    : actions[0] ? `${actions[0].id} ${actions[0].label}` : "";
  const [selected, setSelected] = useState("");
  useEffect(() => setSelected(firstValue), [firstValue]);

  const row = (e: Entry) => (
    <CommandItem key={e.id} value={`${e.id} ${e.label}`} onSelect={e.run} data-testid={e.testId}>
      <Icon name={e.icon} className={cn("mr-2", e.accent ? "text-wine" : "text-muted-foreground")} style={{ fontSize: 18 }} />
      {e.label}
    </CommandItem>
  );

  return (
    // Server-side search: cmdk's own filtering is off so results aren't re-filtered locally.
    <CommandDialog open={open} onOpenChange={setOpen} shouldFilter={false} value={selected} onValueChange={setSelected}>
      <CommandInput
        placeholder="Search, or type a page or action"
        value={input}
        onValueChange={setInput}
        data-testid="command-input"
      />
      <CommandList>
        {/* Plain messages, not CommandEmpty: cmdk hides CommandEmpty whenever an item (the Ask row) is listed. */}
        {input.trim().length === 1 && <PaletteNote>Type at least 2 characters to search.</PaletteNote>}
        {q.length >= 2 && search.isError && !search.isFetching && (
          <PaletteNote testId="search-error">
            Search failed.{" "}
            <button type="button" className="font-medium text-wine hover:underline" onClick={() => void search.refetch()}>
              Try again
            </button>
          </PaletteNote>
        )}
        {q.length >= 2 && search.isFetching && groups.length === 0 && matchedEntries.length === 0 && <PaletteNote>Searching…</PaletteNote>}
        {q.length >= 2 && !search.isError && !search.isFetching && groups.length === 0 && yours.length === 0 && matchedEntries.length === 0 && (
          <PaletteNote testId="search-empty">Nothing matches in titles or document text, among what you can open.</PaletteNote>
        )}

        {docRef && (
          <CommandGroup heading="Go to">
            <CommandItem value={`goto-number ${docRef}`} onSelect={() => void goToNumber(docRef)} data-testid="command-goto-number">
              <Icon name="tag" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              Open document No. {docRef}
            </CommandItem>
          </CommandGroup>
        )}

        {matchedEntries.length > 0 && <CommandGroup heading="Pages and actions">{matchedEntries.map(row)}</CommandGroup>}

        {clientRows.length > 0 && (
          <CommandGroup heading="Clients" data-testid="palette-clients">
            {clientRows.map((c) => (
              <CommandItem key={`client-${c.client_id}`} value={`client-${c.client_id}-${c.name}`} onSelect={() => go(`/clients/${c.client_id}`)}>
                <Icon name="apartment" className="mr-2 shrink-0 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1 truncate">{c.name}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}

        {yours.length > 0 && (
          <CommandGroup heading="Your files" data-testid="palette-your-files">
            {yours.slice(0, 6).map((d) => (
              <CommandItem key={`own-${d.document_id}`} value={`own-${d.document_id}`} onSelect={() => go(`/documents/${d.document_id}`)}>
                <Icon name={d.home_kind === "project" ? "folder_special" : "person_book"} className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1 truncate">{d.title}</span>
                <span className="ml-2 hidden truncate text-xs text-muted-foreground sm:inline">{d.home_label}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {groups.filter(({ kind }) => !(kind === "client" && clientRows.length)).map(({ kind, rows }) => (
          <CommandGroup key={kind} heading={KIND[kind].heading}>
            {rows.slice(0, 6).map((r) => (
              <CommandItem key={`${kind}-${r.id}`} value={`${kind}-${r.id}`} onSelect={() => go(`${KIND[kind].path}/${r.id}`)}>
                <Icon name={KIND[kind].icon} className="mr-2 shrink-0 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate" title={r.title}>
                    {r.title}
                    {r.kind === "matter" && r.status && !/^open$/i.test(r.status) && <span className="ml-1.5 text-xs text-muted-foreground">· {r.status.toLowerCase()}</span>}
                  </span>
                  {r.subtitle && <span className="block truncate text-xs text-muted-foreground sm:hidden">{r.subtitle}</span>}
                  {r.match_kind === "content" && r.snippet && <Snippet text={r.snippet} />}
                </span>
                {r.subtitle && <span className="ml-2 hidden max-w-[40%] truncate text-xs text-muted-foreground sm:inline">{r.subtitle}</span>}
              </CommandItem>
            ))}
          </CommandGroup>
        ))}

        {input.trim().length >= 2 && (
          <CommandGroup heading="More">
            <CommandItem value={`search-all ${input}`} onSelect={() => go(`/search?q=${encodeURIComponent(input.trim())}`)} data-testid="command-search-all">
              <Icon name="search" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              See all results for “{input.trim()}”
            </CommandItem>
            {surface.ask && (
              <CommandItem value={`ask ${input}`} onSelect={() => go(searchHref(surface, { q: input.trim() }))}>
                <Icon name="manage_search" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                Ask the Firm: “{input.trim()}”
              </CommandItem>
            )}
          </CommandGroup>
        )}
        {input.trim().length === 1 && surface.ask && (
          <CommandGroup heading="More">
            <CommandItem value={`ask ${input}`} onSelect={() => go(searchHref(surface, { q: input.trim() }))}>
              <Icon name="manage_search" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              Ask the Firm: “{input.trim()}”
            </CommandItem>
          </CommandGroup>
        )}

        {!input.trim() && (
          <>
            {(pinned.data ?? []).length > 0 && (
              <CommandGroup heading="Pinned">
                {pinned.data!.slice(0, 6).map((m) => (
                  <CommandItem key={`pin-${m.matter_id}`} value={`pinned ${m.matter_id} ${m.title}`} onSelect={() => go(`/matters/${m.matter_id}`)}>
                    <Icon name="push_pin" className="mr-2 shrink-0 text-muted-foreground" style={{ fontSize: 18 }} />
                    <span className="min-w-0 flex-1 truncate">{m.title}</span>
                    <span className="ml-2 font-mono-id text-xs text-muted-foreground">{firmNumber(m)}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
            {(recentMatters.data ?? []).filter((m) => !(pinned.data ?? []).some((p) => p.matter_id === m.matter_id)).length > 0 && (
              <CommandGroup heading="Recent">
                {recentMatters.data!
                  .filter((m) => !(pinned.data ?? []).some((p) => p.matter_id === m.matter_id))
                  .slice(0, 6)
                  .map((m) => (
                    <CommandItem key={`recent-${m.matter_id}`} value={`recent ${m.matter_id} ${m.title}`} onSelect={() => go(`/matters/${m.matter_id}`)}>
                      <Icon name="history" className="mr-2 shrink-0 text-muted-foreground" style={{ fontSize: 18 }} />
                      <span className="min-w-0 flex-1 truncate">{m.title}</span>
                      <span className="ml-2 font-mono-id text-xs text-muted-foreground">{firmNumber(m)}</span>
                    </CommandItem>
                  ))}
              </CommandGroup>
            )}
            <CommandGroup heading="Actions">{actions.map(row)}</CommandGroup>
            <CommandSeparator />
            <CommandGroup heading="Go to">{pages.map(row)}</CommandGroup>
          </>
        )}
      </CommandList>
      <div className="flex items-center gap-4 border-t border-border px-3 py-2 text-xs text-muted-foreground [@media(pointer:coarse)]:hidden" aria-hidden>
        <span>↵ open</span>
        <span>↑↓ move</span>
        <span>esc close</span>
        <span className="ml-auto hidden sm:inline">Type a document number such as 6765 to open it</span>
      </div>
    </CommandDialog>
  );
}
