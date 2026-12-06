import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Briefcase, Building2, Check, FileText, FolderKanban, Library, Search, Users, X } from "lucide-react";
import { apiFetch, qs } from "@/api/client";
import { useClients, useMatters, usePeople } from "@/api/resources";
import { useSurface } from "@/api/surface";
import type { DocumentItem, Paged } from "@/api/types";
import { useProjects, useWorkspaceItems, type WorkspaceItem } from "@/api/workspaces";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Where the "+" menu sends the lawyer: what the Assistant works in, or where documents are attached from. */
export type ContextTab = "matters" | "clients" | "projects" | "library" | "people" | "documents";

/** What the conversation works in. Chosen here instead of left to the Assistant to work out. */
export type ScopePick =
  | { kind: "matter"; matter_id: string; matter_code: string; matter_number?: string | null; title: string }
  | { kind: "client"; name: string }
  | { kind: "firm" };

type Doc = { document_id: string; title: string; detail?: string };

const TABS: { id: ContextTab; label: string; icon: typeof Briefcase; feature?: "projects" }[] = [
  { id: "matters", label: "Matters", icon: Briefcase },
  { id: "clients", label: "Clients", icon: Building2 },
  { id: "projects", label: "Projects", icon: FolderKanban, feature: "projects" },
  { id: "library", label: "My library", icon: Library },
  { id: "people", label: "People", icon: Users },
  { id: "documents", label: "Documents", icon: FileText },
];

export const visibleContextTabs = (surface: Record<string, boolean>) => TABS.filter((t) => !t.feature || surface[t.feature]);

/**
 * One sheet behind the composer's "+" menu. Matters and clients set what the conversation works in; projects, the
 * lawyer's library, people (what they wrote) and the firm's documents attach documents to the next message. Every
 * list comes from the same endpoints the rest of the product uses, so it shows only what the lawyer may open.
 */
export function ContextPicker({
  open,
  tab,
  onTabChange,
  onOpenChange,
  attached,
  onAttach,
  onScope,
  only,
}: {
  open: boolean;
  tab: ContextTab;
  onTabChange: (tab: ContextTab) => void;
  onOpenChange: (open: boolean) => void;
  /** Document ids already attached. */
  attached: string[];
  onAttach: (doc: Doc) => void;
  onScope: (scope: ScopePick) => void;
  /** Show these lists only (a search can be limited to a matter or client, but takes no attachments). */
  only?: ContextTab[];
}) {
  const surface = useSurface() as unknown as Record<string, boolean>;
  const tabs = visibleContextTabs(surface).filter((t) => !only || only.includes(t.id));
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [drill, setDrill] = useState<{ kind: "project" | "person"; id: string; label: string } | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setQ(query.trim()), 220);
    return () => clearTimeout(t);
  }, [query]);
  useEffect(() => {
    setQuery("");
    setDrill(null);
  }, [tab, open]);

  const placeholder = drill ? `Search ${drill.label}…` : {
    matters: "Search matters by name, number or client…", clients: "Search clients…", projects: "Search projects…",
    library: "Search your library…", people: "Search people…", documents: "Search by title, number or text…",
  }[tab];

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-[440px] flex-col gap-0 p-0 sm:max-w-[440px]" data-testid="context-picker">
        <SheetHeader className="space-y-0 border-b border-border px-4 py-3 text-left">
          <SheetTitle className="font-display text-base text-ink">Add to the conversation</SheetTitle>
        </SheetHeader>
        <div className="flex gap-1 overflow-x-auto border-b border-border px-3 py-2" role="tablist" aria-label="What to add">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              data-testid={`context-tab-${t.id}`}
              onClick={() => onTabChange(t.id)}
              className={cn(
                "inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors",
                tab === t.id ? "bg-wine-soft text-wine" : "text-muted-foreground hover:bg-secondary hover:text-foreground",
              )}
            >
              <t.icon className="h-3.5 w-3.5" />
              {t.label}
            </button>
          ))}
        </div>
        <div className="relative border-b border-border px-4 py-2">
          <Search className="pointer-events-none absolute left-6 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={placeholder}
            aria-label="Search"
            data-testid="context-search"
            className="w-full rounded-md border border-border bg-card py-1.5 pl-8 pr-2 text-sm placeholder:text-muted-foreground focus:outline-none"
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {drill ? (
            <>
              <button type="button" onClick={() => setDrill(null)} className="mb-1 inline-flex items-center gap-1 px-2 py-1 text-xs text-muted-foreground hover:text-foreground">
                <ArrowLeft className="h-3 w-3" /> {drill.kind === "project" ? "All projects" : "All people"}
              </button>
              {drill.kind === "project"
                ? <ContainerDocs kind="project" id={drill.id} q={q} attached={attached} onAttach={onAttach} />
                : <AuthorDocs name={drill.label} q={q} attached={attached} onAttach={onAttach} />}
            </>
          ) : tab === "matters" ? (
            <MatterList q={q} onScope={(s) => { onScope(s); onOpenChange(false); }} />
          ) : tab === "clients" ? (
            <ClientList q={q} onScope={(s) => { onScope(s); onOpenChange(false); }} />
          ) : tab === "projects" ? (
            <ProjectList q={q} onOpen={(id, label) => setDrill({ kind: "project", id, label })} />
          ) : tab === "library" ? (
            <ContainerDocs kind="library" id="me" q={q} attached={attached} onAttach={onAttach} />
          ) : tab === "people" ? (
            <PeopleList q={q} onOpen={(id, label) => setDrill({ kind: "person", id, label })} />
          ) : (
            <FirmDocs q={q} attached={attached} onAttach={onAttach} />
          )}
        </div>
        <p className="border-t border-border px-4 py-2 text-xs text-muted-foreground">
          {tab === "matters" || tab === "clients"
            ? "The conversation searches only what you choose, until you remove it. Without a choice the Assistant works it out from each question."
            : "Attached documents go with your next message and stay with the conversation."}
        </p>
      </SheetContent>
    </Sheet>
  );
}

function Row({ icon: IconC, title, detail, on, onClick, testId }: {
  icon: typeof Briefcase; title: string; detail?: string | null; on?: boolean; onClick: () => void; testId: string;
}) {
  return (
    <button
      type="button"
      disabled={on}
      onClick={onClick}
      data-testid={testId}
      className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-secondary disabled:opacity-60"
    >
      <IconC className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] text-ink" title={title}>{title}</span>
        {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
      </span>
      {on && <Check className="mt-0.5 h-3.5 w-3.5 text-success-ink" />}
    </button>
  );
}

const Note = ({ children }: { children: string }) => <p className="px-2 py-1 text-xs text-muted-foreground">{children}</p>;

function MatterList({ q, onScope }: { q: string; onScope: (s: ScopePick) => void }) {
  const matters = useMatters({ q: q || undefined, limit: 30 });
  const items = matters.data?.items ?? [];
  return (
    <>
      {!q && <Row icon={Briefcase} title="All matters you can access" detail="Search the firm's records, not one matter" onClick={() => onScope({ kind: "firm" })} testId="context-all-matters" />}
      {matters.isPending && <Note>Searching…</Note>}
      {!matters.isPending && items.length === 0 && <Note>No matters match.</Note>}
      {items.map((m) => (
        <Row key={m.matter_id} icon={Briefcase} testId="context-matter"
          title={m.title} detail={[m.matter_number || m.matter_code, m.client_name].filter(Boolean).join(" · ")}
          onClick={() => onScope({ kind: "matter", matter_id: m.matter_id, matter_code: m.matter_code, matter_number: m.matter_number, title: m.title })} />
      ))}
    </>
  );
}

function ClientList({ q, onScope }: { q: string; onScope: (s: ScopePick) => void }) {
  const clients = useClients({ q: q || undefined });
  const items = clients.data?.items ?? [];
  return (
    <>
      {clients.isPending && <Note>Searching…</Note>}
      {!clients.isPending && items.length === 0 && <Note>No clients match.</Note>}
      {items.map((c) => (
        <Row key={c.client_id} icon={Building2} testId="context-client" title={c.name}
          detail={[c.client_number, c.industry].filter(Boolean).join(" · ") || "Every matter for this client"}
          onClick={() => onScope({ kind: "client", name: c.name })} />
      ))}
    </>
  );
}

function ProjectList({ q, onOpen }: { q: string; onOpen: (id: string, label: string) => void }) {
  const projects = useProjects({ q: q || undefined });
  const items = projects.data ?? [];
  return (
    <>
      {projects.isPending && <Note>Loading projects…</Note>}
      {!projects.isPending && items.length === 0 && <Note>No projects match.</Note>}
      {items.map((p) => (
        <Row key={p.project_id} icon={FolderKanban} testId="context-project" title={p.title}
          detail={p.description || (p.owner_name ? `Owner: ${p.owner_name}` : null)} onClick={() => onOpen(p.project_id, p.title)} />
      ))}
    </>
  );
}

function PeopleList({ q, onOpen }: { q: string; onOpen: (id: string, label: string) => void }) {
  const people = usePeople();
  const items = useMemo(() => {
    const needle = q.toLowerCase();
    return (people.data ?? []).filter((p) => p.active !== false && (!needle || p.name.toLowerCase().includes(needle) || p.role.toLowerCase().includes(needle))).slice(0, 60);
  }, [people.data, q]);
  return (
    <>
      {people.isPending && <Note>Loading people…</Note>}
      {!people.isPending && items.length === 0 && <Note>No one matches.</Note>}
      {items.map((p) => (
        <Row key={p.member_id} icon={Users} testId="context-person" title={p.name} detail={`${p.role} · documents they wrote`}
          onClick={() => onOpen(p.member_id, p.name)} />
      ))}
    </>
  );
}

/** Documents with an "Attach all" for a short list (a project, a person's documents). */
function DocList({ docs, pending, empty, attached, onAttach }: {
  docs: Doc[]; pending: boolean; empty: string; attached: string[]; onAttach: (d: Doc) => void;
}) {
  const open = docs.filter((d) => !attached.includes(d.document_id));
  return (
    <>
      {pending && <Note>Loading…</Note>}
      {!pending && docs.length === 0 && <Note>{empty}</Note>}
      {open.length > 1 && open.length <= 20 && (
        <button type="button" data-testid="context-attach-all" onClick={() => open.forEach(onAttach)}
          className="mb-1 ml-2 text-xs font-medium text-wine hover:underline">
          Attach all {open.length}
        </button>
      )}
      {docs.map((d) => (
        <Row key={d.document_id} icon={FileText} testId="context-document" title={d.title} detail={d.detail}
          on={attached.includes(d.document_id)} onClick={() => onAttach(d)} />
      ))}
    </>
  );
}

function ContainerDocs({ kind, id, q, attached, onAttach }: {
  kind: "project" | "library"; id: string; q: string; attached: string[]; onAttach: (d: Doc) => void;
}) {
  const listing = useWorkspaceItems(kind, id, { recursive: true, q: q || undefined, limit: 200 });
  const docs: Doc[] = (listing.data?.documents ?? [])
    .filter((d): d is Extract<WorkspaceItem, { document_id: string }> => !d.restricted)
    .map((d) => ({ document_id: d.document_id, title: d.title,
                   detail: [d.folder || null, d.doc_date ? formatDate(d.doc_date) : null].filter(Boolean).join(" · ") }));
  return <DocList docs={docs} pending={listing.isPending} attached={attached} onAttach={onAttach}
    empty={kind === "library" ? "Nothing in your library matches." : "No documents in this project match."} />;
}

function AuthorDocs({ name, q, attached, onAttach }: { name: string; q: string; attached: string[]; onAttach: (d: Doc) => void }) {
  const found = useQuery({
    queryKey: ["context-author-docs", name, q],
    queryFn: () => apiFetch<Paged<DocumentItem>>(`/api/documents${qs({ homes: "all", author: name, q: q || undefined, limit: 50 })}`),
  });
  const docs: Doc[] = (found.data?.items ?? []).map((d) => ({ document_id: d.document_id, title: d.title,
    detail: [d.matter_title ?? d.matter_code, d.doc_date ? formatDate(d.doc_date) : null].filter(Boolean).join(" · ") }));
  return <DocList docs={docs} pending={found.isPending} attached={attached} onAttach={onAttach} empty={`No documents by ${name} that you can open.`} />;
}

function FirmDocs({ q, attached, onAttach }: { q: string; attached: string[]; onAttach: (d: Doc) => void }) {
  const found = useQuery({
    queryKey: ["context-firm-docs", q],
    queryFn: () => apiFetch<Paged<DocumentItem>>(`/api/documents${qs({ homes: "all", q: q || undefined, limit: 30 })}`),
  });
  const docs: Doc[] = (found.data?.items ?? []).map((d) => ({ document_id: d.document_id, title: d.title,
    detail: [d.matter_title ?? d.matter_code ?? d.matter_id, d.doc_date ? formatDate(d.doc_date) : null].filter(Boolean).join(" · ") }));
  return (
    <>
      {found.isPending && <Note>Searching…</Note>}
      {!found.isPending && docs.length === 0 && <Note>No documents match.</Note>}
      {docs.map((d) => (
        <Row key={d.document_id} icon={FileText} testId="context-document" title={d.title} detail={d.detail}
          on={attached.includes(d.document_id)} onClick={() => onAttach(d)} />
      ))}
    </>
  );
}

/** A removable chip in the composer for something the lawyer added: a matter or client to work in, an answer style. */
export function ContextChip({ icon: IconC, label, title, onRemove, testId }: {
  icon: typeof Briefcase; label: string; title?: string; onRemove?: () => void; testId: string;
}) {
  return (
    <span data-testid={testId} title={title}
      className="inline-flex items-center gap-1 rounded-full border border-wine/30 bg-wine-soft/60 py-1 pl-2.5 pr-1 text-xs font-medium text-wine">
      <IconC className="h-3.5 w-3.5 shrink-0" />
      <span className="max-w-[260px] truncate">{label}</span>
      {onRemove && (
        <button type="button" aria-label={`Remove ${label}`} onClick={onRemove} className="rounded-full p-1 hover:bg-wine/10">
          <X className="h-3 w-3" />
        </button>
      )}
    </span>
  );
}
