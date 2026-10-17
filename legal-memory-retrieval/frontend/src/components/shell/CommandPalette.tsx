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
import { useDocuments, useSearch } from "@/api/resources";
import type { SearchResult } from "@/api/types";
import { useDebounced } from "@/lib/use-debounced";
import { useTheme } from "@/lib/theme";
import { useApp } from "@/context/AppContext";
import { can, useMyAccess } from "@/api/access";
import { apiFetch } from "@/api/client";
import { onSurface, useSurface, type Feature } from "@/api/surface";

const QUICK_LINKS: { label: string; to: string; icon: string; feature?: Feature }[] = [
  { label: "Home", to: "/", icon: "home" },
  { label: "Ask the Firm", to: "/ask", icon: "manage_search", feature: "ask" },
  { label: "Assistant", to: "/chat", icon: "edit_note", feature: "assistant" },
  { label: "Matters", to: "/matters", icon: "gavel" },
  { label: "Clients", to: "/clients", icon: "apartment" },
  { label: "Documents", to: "/documents", icon: "description" },
  { label: "Projects", to: "/projects", icon: "folder_special", feature: "projects" },
  { label: "My library", to: "/work/library/me", icon: "person_book", feature: "projects" },
  { label: "Firm templates", to: "/work/firm/templates", icon: "library_books", feature: "projects" },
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

const KIND: Record<SearchResult["kind"], { heading: string; icon: string; path: string }> = {
  matter: { heading: "Matters", icon: "gavel", path: "/matters" },
  document: { heading: "Documents", icon: "description", path: "/documents" },
  client: { heading: "Clients", icon: "apartment", path: "/clients" },
  member: { heading: "People", icon: "person", path: "/people" },
  email: { heading: "Email", icon: "mail", path: "/documents" },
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
  const q = useDebounced(input.trim(), 200);
  const search = useSearch(q);
  // Firm search stays matter-only (plan 22 D3). The person's own projects and library are found separately, by title,
  // and labelled as theirs.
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
  const groups = (Object.keys(KIND) as SearchResult["kind"][])
    .map((kind) => ({ kind, rows: results.filter((r) => r.kind === kind) }))
    .filter((g) => g.rows.length > 0);

  return (
    // Server-side search: cmdk's own filtering is off so results aren't re-filtered locally.
    <CommandDialog open={open} onOpenChange={setOpen} shouldFilter={false}>
      <CommandInput
        placeholder="Search matters, documents, clients, people…"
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
        {q.length >= 2 && search.isFetching && groups.length === 0 && <PaletteNote>Searching…</PaletteNote>}
        {q.length >= 2 && !search.isError && !search.isFetching && groups.length === 0 && yours.length === 0 && (
          <PaletteNote testId="search-empty">No matches in titles or document text within your access scope.</PaletteNote>
        )}

        {docRef && (
          <CommandGroup heading="Go to">
            <CommandItem value={`goto-number ${docRef}`} onSelect={() => void goToNumber(docRef)} data-testid="command-goto-number">
              <Icon name="tag" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              Open document No. {docRef}
            </CommandItem>
          </CommandGroup>
        )}

        {input.trim().length >= 2 && (
          <CommandGroup heading="Search">
            <CommandItem value={`search-all ${input}`} onSelect={() => go(`/search?q=${encodeURIComponent(input.trim())}`)} data-testid="command-search-all">
              <Icon name="search" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              See all results for “{input.trim()}”
            </CommandItem>
          </CommandGroup>
        )}

        {input.trim() && surface.ask && (
          <CommandGroup heading="Ask">
            <CommandItem value={`ask ${input}`} onSelect={() => go(`/ask?q=${encodeURIComponent(input.trim())}`)}>
              <Icon name="manage_search" className="mr-2 text-wine" style={{ fontSize: 18 }} />
              Ask the Firm: “{input.trim()}”
            </CommandItem>
          </CommandGroup>
        )}

        {yours.length > 0 && (
          <CommandGroup heading="Your files" data-testid="palette-your-files">
            {yours.slice(0, 6).map((d) => (
              <CommandItem key={`own-${d.document_id}`} value={`own-${d.document_id}`} onSelect={() => go(`/documents/${d.document_id}`)}>
                <Icon name={d.home_kind === "project" ? "folder_special" : "person_book"} className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1 truncate">{d.title}</span>
                <span className="ml-2 truncate text-xs text-muted-foreground">{d.home_label}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {groups.map(({ kind, rows }) => (
          <CommandGroup key={kind} heading={KIND[kind].heading}>
            {rows.slice(0, 6).map((r) => (
              <CommandItem key={`${kind}-${r.id}`} value={`${kind}-${r.id}`} onSelect={() => go(`${KIND[kind].path}/${r.id}`)}>
                <Icon name={KIND[kind].icon} className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{r.title}</span>
                  {r.match_kind === "content" && r.snippet && <Snippet text={r.snippet} />}
                </span>
                {r.subtitle && <span className="ml-2 truncate text-xs text-muted-foreground">{r.subtitle}</span>}
              </CommandItem>
            ))}
          </CommandGroup>
        ))}

        {!input.trim() && (
          <>
            <CommandGroup heading="Actions">
              {surface.assistant && (
              <CommandItem value="new assistant conversation" onSelect={() => go("/chat")} data-testid="command-new-conversation">
                <Icon name="edit_note" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                New Assistant conversation
              </CommandItem>
              )}
              {can(myAccess.data, "content.edit") && (
              <CommandItem value="add documents upload matter" onSelect={() => go("/documents?add=1")} data-testid="command-add-documents">
                <Icon name="upload_file" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                Add documents to a matter
              </CommandItem>
              )}
              {surface.projects && (
              <CommandItem value="new project workspace" onSelect={() => go("/projects?new=1")} data-testid="command-new-project">
                <Icon name="create_new_folder" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                New project
              </CommandItem>
              )}
              {surface.projects && can(myAccess.data, "content.edit") && (
              <CommandItem value="upload to my library personal files" onSelect={() => go("/work/library/me")}>
                <Icon name="person_book" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                Upload to My library
              </CommandItem>
              )}
              {can(myAccess.data, "matters.create") && (
              <CommandItem value="new matter" onSelect={() => go("/matters?new=1")}>
                <Icon name="add" className="mr-2 text-wine" style={{ fontSize: 18 }} />
                New matter
              </CommandItem>
              )}
              <CommandItem
                value="toggle theme dark light"
                onSelect={() => {
                  setTheme(theme === "dark" ? "light" : "dark");
                  setOpen(false);
                }}
              >
                <Icon name="contrast" className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                Switch to {theme === "dark" ? "light" : "dark"} theme
              </CommandItem>
              {surface.assistant && (
              <CommandItem value="recent conversations history" onSelect={() => go("/chat?history=open")}>
                <Icon name="history" className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                Open conversation history
              </CommandItem>
              )}
            </CommandGroup>
            <CommandSeparator />
            <CommandGroup heading="Navigate">
              {onSurface(QUICK_LINKS, surface).map((link) => (
                <CommandItem key={link.to} value={link.label} onSelect={() => go(link.to)}>
                  <Icon name={link.icon} className="mr-2 text-muted-foreground" style={{ fontSize: 18 }} />
                  {link.label}
                </CommandItem>
              ))}
            </CommandGroup>
          </>
        )}
      </CommandList>
    </CommandDialog>
  );
}
