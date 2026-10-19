import { useSurface } from "@/api/surface";
import { FilingInboxNotice } from "@/components/documents/FilingInbox";
import { SearchHelp, SearchReadout } from "@/components/common/SearchHelp";
import { FavouriteStar, SavedSearches } from "@/components/documents/Personal";
import { BulkProfileDialog } from "@/components/documents/DocumentProfile";
import { IfFeature } from "@/components/common/IfFeature";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { BulkBar } from "@/components/common/BulkBar";
import { downloadDocument } from "@/api/resources";
import { useApp } from "@/context/AppContext";
import { PAGE_SIZE, useDocumentFacets, useDocuments } from "@/api/resources";
import type { DocumentItem } from "@/api/types";
import { DataTable, type TableSort } from "@/components/common/DataTable";
import { Action, EmptyState, Icon, MonoId, PageHeader, SearchField } from "@/components/common/primitives";
import { Pager, QueryState } from "@/components/common/QueryState";
import { MatterPicker } from "@/components/common/MatterPicker";
import { UploadFlow } from "@/components/documents/UploadFlow";
import { can, useMyAccess } from "@/api/access";
import { RecentUploads } from "@/components/documents/RecentUploads";
import { formatDate } from "@/lib/format";
import { containerHref, displayTitle, linkDocument, type WorkspaceKind } from "@/api/workspaces";
import { TargetDialog, type TargetChoice } from "@/components/workbench/dialogs";
import { Link } from "react-router-dom";

// Matters by default: the firm's filed record. Projects, libraries and templates are one choice away.
type HomeFilter = "all" | "matter" | "project" | "library" | "firm";
const HOMES: { key: HomeFilter; label: string }[] = [
  { key: "matter", label: "Matters" },
  { key: "project", label: "Projects" },
  { key: "library", label: "Libraries" },
  { key: "firm", label: "Firm templates" },
  { key: "all", label: "Everywhere" },
];
const HOME_ICON: Record<WorkspaceKind, string> = { matter: "gavel", project: "folder_special", library: "person_book", firm: "library_books" };
import { useDebounced } from "@/lib/use-debounced";

/** "Uploaded" says where a file came from, not what it is: show the file kind instead. */
function documentKind(doc: { document_type: string; mime_type?: string | null; title: string }): string {
  if (doc.document_type && doc.document_type !== "Uploaded" && doc.document_type !== "Synced") return doc.document_type;
  const mime = doc.mime_type ?? "";
  const ext = doc.title.split(".").pop()?.toLowerCase() ?? "";
  if (mime.includes("pdf") || ext === "pdf") return "PDF";
  if (mime.includes("word") || ext === "docx" || ext === "doc") return "Word document";
  if (mime.includes("sheet") || ext === "xlsx") return "Spreadsheet";
  if (mime.startsWith("text/") || ext === "txt" || ext === "md") return "Text";
  return "File";
}

/** The Assistant with these documents attached (limited to their matter when they share one). */
function assistantLink(docs: DocumentItem[]) {
  const q = new URLSearchParams();
  for (const d of docs.slice(0, 10)) {
    q.append("doc", d.document_id);
    q.append("docTitle", d.title);
  }
  const matters = new Set(docs.map((d) => d.matter_id));
  if (matters.size === 1 && docs[0]?.matter_id) q.set("matter", docs[0].matter_id);
  return `/chat?${q.toString()}`;
}

export function DocumentsPage() {
  const myAccess = useMyAccess();
  const navigate = useNavigate();
  const surface = useSurface();
  // A search handed over from the search page (/documents?q=…) starts in the box.
  const [query, setQuery] = useState(() => new URLSearchParams(window.location.search).get("q") ?? "");
  const [page, setPage] = useState(0);
  const [docType, setDocType] = useState("");
  const [matterId, setMatterId] = useState("");
  const [linking, setLinking] = useState(false);
  // "Add documents" in the command palette arrives as ?add=1.
  const [params, setParams] = useSearchParams();
  const [showUpload, setShowUpload] = useState(params.get("add") === "1");
  const [showFilters, setShowFilters] = useState(false);
  const [detailing, setDetailing] = useState(false);
  useEffect(() => {
    if (params.get("add") === "1")
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.delete("add");
        return next;
      }, { replace: true });
  }, [params, setParams]);
  const { toast } = useApp();
  // Chosen rows, kept across pages (id to the row, so actions know titles and matters).
  const [chosen, setChosen] = useState<Map<string, DocumentItem>>(new Map());
  const [downloading, setDownloading] = useState(false);
  const q = useDebounced(query.trim());
  const sort: TableSort | undefined = params.get("sort")
    ? { key: params.get("sort")!, dir: params.get("dir") === "asc" ? "asc" : "desc" }
    : undefined;
  // Where a document lives is a filter in the address bar (shared links and reloads keep it).
  const home = (HOMES.some((h) => h.key === params.get("home")) ? params.get("home") : "matter") as HomeFilter;
  const setHome = (h: HomeFilter) => setParams((prev) => {
    const next = new URLSearchParams(prev);
    if (h !== "matter") next.set("home", h);
    else next.delete("home");
    return next;
  }, { replace: true });
  // "Checked out to me": what I owe back. Also in the address bar, so Home can link straight to it.
  const checkedOut = params.get("checked_out") === "mine" ? "mine" : params.get("checked_out") === "any" ? "any" : undefined;
  const setCheckedOut = (v: "" | "mine" | "any") => setParams((prev) => {
    const next = new URLSearchParams(prev);
    if (v) next.set("checked_out", v);
    else next.delete("checked_out");
    return next;
  }, { replace: true });
  // Whose list: everything, or one of the viewer's own (in the address bar, so Home can link to them).
  const view = (["recent", "favourites", "mine"].includes(params.get("view") ?? "") ? params.get("view") : "") as "" | "recent" | "favourites" | "mine";
  const setView = (v: string) => setParams((prev) => {
    const next = new URLSearchParams(prev);
    if (v) next.set("view", v);
    else next.delete("view");
    return next;
  }, { replace: true });
  const documents = useDocuments({
    q, page, doc_type: docType || undefined, matter_id: (home === "matter" || home === "all") && matterId ? matterId : undefined,
    // Projects, libraries and templates exist only when that feature is on; otherwise this is the matters' documents.
    homes: surface.projects ? "all" : "matter", home_kind: surface.projects && home !== "all" ? home : undefined, checked_out: checkedOut,
    // Recently opened reads newest first unless a column was chosen.
    sort: sort ?? (view === "recent" ? { key: "opened", dir: "desc" } : undefined),
    recent: view === "recent", favourite: view === "favourites", mine: view === "mine",
  });
  // What "Save this search" keeps, and what choosing a saved search puts back.
  const filters: Record<string, string> = {
    ...(query.trim() ? { q: query.trim() } : {}), ...(docType ? { type: docType } : {}), ...(matterId ? { matter: matterId } : {}),
    ...(home !== "matter" ? { home } : {}), ...(checkedOut ? { checked_out: checkedOut } : {}), ...(view ? { view } : {}),
  };
  const applySaved = (p: Record<string, string>) => {
    setQuery(p.q ?? "");
    setDocType(p.type ?? "");
    setMatterId(p.matter ?? "");
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      for (const key of ["home", "checked_out", "view"]) {
        if (p[key]) next.set(key, p[key]);
        else next.delete(key);
      }
      return next;
    }, { replace: true });
  };
  const facets = useDocumentFacets();

  useEffect(() => {
    setPage(0);
    setChosen(new Map());
  }, [q, docType, matterId, home]);
  useEffect(() => setPage(0), [params.get("sort"), params.get("dir")]);

  const selectClass = "rounded-md border border-border bg-card px-2.5 py-2 text-sm text-foreground focus:border-wine/50 focus:outline-none";

  return (
    <div className="space-y-6">
      <PageHeader
        compact
        title="Documents"
        count={documents.data ? `${documents.data.total} ${documents.data.total === 1 ? "document" : "documents"}` : undefined}
        subtitle={surface.projects ? "Every document you can open. Matter files are shown first; “Lives in” switches to projects, libraries or the firm's templates." : "Every document you can open, across the matters you can see."}
        actions={
          <>
            {/* The way to add follows where you are looking: a matter, your library, or a project or the templates (opened there). */}
            {can(myAccess.data, "content.edit") && (home === "matter" || home === "all") && (
              <Action onClick={() => setShowUpload(true)} icon="upload" testId="add-documents">
                Add to a matter
              </Action>
            )}
            {can(myAccess.data, "content.edit") && home === "library" && (
              <Action to="/library" icon="upload">Upload to My library</Action>
            )}
            {home === "project" && <Action to="/projects" icon="folder_special">Open projects</Action>}
            {home === "firm" && <Action to="/templates" icon="library_books">Open templates</Action>}
          </>
        }
      />
      <FilingInboxNotice />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1 text-sm" role="radiogroup" aria-label="Whose documents" data-testid="documents-view">
          {([["", "All documents"], ["recent", "Recently opened"], ["favourites", "Favourites"], ["mine", "Added by me"]] as const).map(([v, label]) => (
            <button key={v} type="button" role="radio" aria-checked={view === v} onClick={() => setView(v)} data-testid={`documents-view-${v || "all"}`}
              className={`rounded-md px-3 py-1.5 font-medium ${view === v ? "bg-wine-soft text-wine" : "text-muted-foreground hover:bg-secondary"}`}>
              {label}
            </button>
          ))}
        </div>
        {surface.projects && (
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            Lives in
            <select value={home} onChange={(e) => setHome(e.target.value as HomeFilter)} data-testid="documents-home"
              className="rounded-md border border-border bg-card px-2.5 py-1.5 text-sm text-foreground focus:border-wine/50 focus:outline-none">
              {HOMES.map((h) => <option key={h.key} value={h.key}>{h.label}</option>)}
            </select>
          </label>
        )}
      </div>
      <SavedSearches kind="documents" current={filters} onApply={applySaved} />
      <SearchReadout search={documents.data?.search} />
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <div className="flex-1">
          <SearchField value={query} onChange={setQuery} placeholder="Search documents (try type:order status:final)" testId="documents-search" label="Search documents" />
        </div>
        <div className="flex items-center gap-2">
          <SearchHelp kind="document" onPick={(example) => setQuery((q) => `${q} ${example}`.trim())} />
          <button type="button" onClick={() => setShowFilters((v) => !v)} aria-expanded={showFilters}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-2 text-sm sm:hidden" data-testid="documents-filters-toggle">
            <Icon name="tune" style={{ fontSize: 17 }} /> Filters{docType || matterId || checkedOut ? " (on)" : ""}
          </button>
        </div>
        <div className={(showFilters ? "flex" : "hidden") + " flex-col gap-2 sm:flex sm:flex-row sm:items-center"}>
        <select value={docType} onChange={(e) => setDocType(e.target.value)} aria-label="Document type" data-testid="documents-type" className={selectClass}>
          <option value="">All types</option>
          {(facets.data?.document_types ?? []).map((t) => (
            <option key={t.value} value={t.value}>
              {t.value} ({t.n})
            </option>
          ))}
        </select>
        {(home === "matter" || home === "all") && (
          <div className="sm:w-64">
            <MatterPicker value={matterId || null} onChange={(m) => setMatterId(m?.matter_id ?? "")} allowNone noneLabel="All matters" testId="documents-matter" />
          </div>
        )}
        <select value={checkedOut ?? ""} onChange={(e) => setCheckedOut(e.target.value as "" | "mine" | "any")} aria-label="Check-out" data-testid="documents-checked-out" className={selectClass}>
          <option value="">Checked out or not</option>
          <option value="mine">Checked out to me</option>
          <option value="any">Checked out by anyone</option>
        </select>
        {(docType || matterId) && (
          <button type="button" onClick={() => { setDocType(""); setMatterId(""); }} className="text-xs font-medium text-wine hover:underline">
            Clear filters
          </button>
        )}
        </div>
      </div>
      <BulkBar count={chosen.size} noun="document" onClear={() => setChosen(new Map())}>
        <IfFeature feature="assistant">
          <Action to={assistantLink([...chosen.values()])} icon="edit_note" testId="bulk-assistant">
            Work on in Assistant
          </Action>
        </IfFeature>
        <Action icon="edit" testId="bulk-details" onClick={() => setDetailing(true)}>
          Edit details
        </Action>
        <IfFeature feature="projects">
        <Action icon="add_link" testId="bulk-link" onClick={() => setLinking(true)}>
          Add to project or library
        </Action>
        </IfFeature>
        <Action
          icon="download"
          testId="bulk-download"
          onClick={() => {
            if (downloading) return;
            setDownloading(true);
            void (async () => {
              let failed = 0;
              for (const d of chosen.values()) {
                try {
                  await downloadDocument(d.document_id);
                } catch {
                  failed += 1;
                }
              }
              setDownloading(false);
              toast(failed ? `${failed} of ${chosen.size} could not be downloaded` : `${chosen.size} downloaded`);
            })();
          }}
        >
          {downloading ? "Downloading…" : "Download"}
        </Action>
      </BulkBar>
      <QueryState
        query={documents}
        isEmpty={(d) => d.items.length === 0}
        empty={query.trim() || docType || matterId || checkedOut
          ? <EmptyState title="No documents match" description="Nothing matches your search or filters among the documents you can open." />
          : <EmptyState title={{ project: "No documents in your projects yet", library: "No library files yet", firm: "No firm templates yet", matter: "No documents in your matters yet", all: "No documents yet" }[home]}
              description={{ project: "Documents added to a project you are in show here.", library: "Your own files, and files colleagues share with you, show here.", firm: "Templates the knowledge team publishes show here.", matter: "Documents filed to matters you can open show here.", all: "Documents you can open show here." }[home]} />}
      >
        {(d) => (
          <>
            <DataTable
              testId="documents-table"
              getRowKey={(doc) => doc.document_id}
              getRowHref={(doc) => `/documents/${doc.document_id}`}
              onRowClick={(doc) => navigate(`/documents/${doc.document_id}`)}
              rows={d.items}
              selection={{
                selected: new Set(chosen.keys()),
                label: (doc) => doc.title,
                onChange: (next) => {
                  const rows = new Map(d.items.map((x) => [x.document_id, x] as const));
                  setChosen((prev) => {
                    const out = new Map<string, DocumentItem>();
                    for (const id of next as Set<string>) {
                      const row = rows.get(id) ?? prev.get(id);
                      if (row) out.set(id, row);
                    }
                    return out;
                  });
                },
              }}
              sort={sort}
              onSort={(next) =>
                setParams((prev) => {
                  const out = new URLSearchParams(prev);
                  out.set("sort", next.key);
                  out.set("dir", next.dir);
                  return out;
                }, { replace: true })
              }
              columns={[
                { key: "number", secondary: true, header: "No.", sortKey: "number", render: (doc) => <MonoId>{doc.doc_number ?? ""}</MonoId> },
                {
                  key: "name",
                  header: "Name",
                  sortKey: "title",
                  render: (doc) => (
                    <span className="flex items-center gap-2">
                      <FavouriteStar documentId={doc.document_id} on={!!doc.is_favourite} />
                      <Icon name="description" className="shrink-0 text-muted-foreground" style={{ fontSize: 16 }} />
                      {displayTitle(doc.title)}
                      {/* On a phone the Lives in column is hidden: Risk's marker rides with the name there. */}
                      {doc.oversight && (
                        <span className="inline-flex items-center gap-0.5 text-xs text-muted-foreground md:hidden" title="Not shared with you: you see it because you are in Risk & compliance. Opening it is recorded.">
                          <Icon name="policy" style={{ fontSize: 13 }} aria-hidden /> Risk view
                        </span>
                      )}
                      {doc.checked_out_by_name && (
                        <span className={`inline-flex items-center gap-0.5 text-xs ${doc.checkout_overdue ? "text-destructive" : "text-muted-foreground"}`}
                          title={`Checked out by ${doc.checked_out_by_name}${doc.checkout_overdue ? " (overdue)" : ""}`} data-testid="doc-checked-out">
                          <Icon name="edit_lock" style={{ fontSize: 14 }} /> {doc.checked_out_by_name}
                        </span>
                      )}
                      {doc.privacy && (
                        <Icon name={doc.privacy === "private" ? "lock" : "shield_lock"} className="text-warning-ink"
                          style={{ fontSize: 14 }} aria-label={doc.privacy === "private" ? "Private" : "Restricted"} data-testid="doc-privacy-icon" />
                      )}
                    </span>
                  ),
                },
                { key: "type", secondary: true, header: "Type", sortKey: "type", render: (doc) => <span className="text-sm text-muted-foreground">{documentKind(doc)}</span> },
                { key: "author", secondary: true, header: "Author", sortKey: "author", render: (doc) => <span className="text-sm text-muted-foreground">{doc.author_name || "—"}</span> },
                {
                  key: "matter",
                  secondary: true,
                  header: "Lives in",
                  sortKey: "matter",
                  render: (doc) => {
                    const kind = (doc.home_kind ?? "matter") as WorkspaceKind;
                    const label = kind === "matter" ? doc.matter_title : doc.home_label;
                    const to = kind === "matter" ? `/matters/${encodeURIComponent(doc.matter_id ?? "")}`
                      : kind === "library" && doc.home_label !== "My library" ? null
                      : containerHref(kind, kind === "library" ? "me" : kind === "firm" ? "templates" : doc.home_id ?? "");
                    return (
                      <div className="flex max-w-[280px] items-start gap-1.5">
                        <Icon name={HOME_ICON[kind]} className="mt-0.5 shrink-0 text-muted-foreground" style={{ fontSize: 14 }} />
                        <div className="min-w-0">
                          {to ? (
                            <Link to={to} onClick={(e) => e.stopPropagation()} className="block truncate text-sm hover:text-wine hover:underline">{label || "—"}</Link>
                          ) : <div className="truncate text-sm">{label || "—"}</div>}
                          {kind === "matter" && <MonoId>{doc.matter_code || doc.matter_id || ""}</MonoId>}
                          {doc.oversight && (
                            <span className="mt-0.5 inline-flex items-center gap-1 text-xs text-muted-foreground" data-testid="row-oversight"
                              title="Not shared with you: you see it because you are in Risk & compliance. Opening it is recorded in the audit log.">
                              <Icon name="policy" style={{ fontSize: 12 }} aria-hidden />Risk view, opening is recorded
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  },
                },
                { key: "date", header: "Date", sortKey: "date", align: "right", render: (doc) => <span className="whitespace-nowrap tabular-nums">{formatDate(doc.doc_date)}</span> },
              ]}
            />
            <Pager page={page} total={d.total} pageSize={PAGE_SIZE} onPage={setPage} />
          </>
        )}
      </QueryState>
      <RecentUploads />
      {showUpload && can(myAccess.data, "content.edit") && <UploadFlow onClose={() => setShowUpload(false)} />}
      {detailing && (
        <BulkProfileDialog documentIds={[...chosen.keys()]} onClose={(changed) => {
          setDetailing(false);
          if (changed) setChosen(new Map());
        }} />
      )}
      <TargetDialog
        open={linking}
        onOpenChange={setLinking}
        title={`Show ${chosen.size} ${chosen.size === 1 ? "document" : "documents"} in a project or your library`}
        description="Nothing is copied: each stays one document with one history, and keeps the access of where it lives."
        confirm="Add"
        kinds={["project", "library", "matter"]}
        onConfirm={async (t: TargetChoice) => {
          let failed = 0;
          for (const d of chosen.values()) await linkDocument(d.document_id, t).catch(() => { failed += 1; });
          toast(failed ? `${chosen.size - failed} added; ${failed} already there or not allowed` : `${chosen.size} added`);
          setChosen(new Map());
        }}
      />
    </div>
  );
}
