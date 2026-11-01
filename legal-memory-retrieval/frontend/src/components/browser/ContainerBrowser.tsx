import { useState, type DragEvent, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useSurface } from "@/api/surface";
import { ACCEPTED_HINT } from "@/api/uploads";
import {
  displayTitle,
  useSharedWithMe,
  useWorkspaceItems,
  workspaceHref,
  type Level,
  type WorkspaceDocument,
  type WorkspaceFolder,
  type WorkspaceItem,
  type WorkspaceKind,
} from "@/api/workspaces";
import { EmptyState, Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import type { UploadStart } from "@/components/documents/UploadFlow";
import { DocumentMenuItems, useContainerActions, type ContainerActions } from "@/components/workbench/containerActions";
import { UploadToast } from "@/components/workbench/UploadToast";
import { useWorkspaceUpload } from "@/components/workbench/useWorkspaceUpload";
import { formatDate, classText } from "@/lib/format";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

/**
 * One way to browse every place documents live — a matter, a project, a person's library, the firm's templates:
 * the folder tree on the left, the open folder's contents on the right with the number people quote, the version,
 * who has a document checked out, and the actions for each row. The open folder lives in the address
 * (``?folder=…``) so Back and shared links keep it.
 */
export function ContainerBrowser({
  kind,
  id,
  label,
  level,
  onAdd,
  emptyHint,
  extra,
}: {
  kind: WorkspaceKind;
  id: string;
  /** The container's name, used in confirmations ("Show … in <label> too?"). */
  label: string;
  /** The person's level here; undefined while it loads (treated as read). */
  level?: Level;
  /** Matters add documents through their own upload dialog (profile fields); others upload straight in. */
  onAdd?: (folder: string | null, how?: { start?: UploadStart; files?: File[] }) => void;
  /** What to say in an empty container the person can add to. */
  emptyHint?: string;
  /** More quiet links for the line under the list (e.g. download everything). */
  extra?: ReactNode;
}) {
  const navigate = useNavigate();
  const surface = useSurface();
  const [params, setParams] = useSearchParams();
  const folder = params.get("folder"); // null = every document here
  const sortKey = (["name", "number", "type", "modified", "folder"] as const).find((k) => k === params.get("sort")) ?? null;
  const sortDir = params.get("dir") === "desc" ? "desc" : "asc";
  const sortBy = (key: SortKey) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      // First click sorts one way, the second the other, the third goes back to the order the server gives.
      if (sortKey !== key) { next.set("sort", key); next.set("dir", key === "modified" ? "desc" : "asc"); }
      else if (sortDir === (key === "modified" ? "desc" : "asc")) next.set("dir", key === "modified" ? "asc" : "desc");
      else { next.delete("sort"); next.delete("dir"); }
      return next;
    }, { replace: true });
  const [filter, setFilter] = useState("");
  const [tag, setTag] = useState("");
  const [selected, setSelected] = useState<Map<string, WorkspaceDocument>>(new Map());
  const [dropping, setDropping] = useState(false);
  const canEdit = level === "edit" || level === "manage";
  const canManage = level === "manage";
  const open = (path: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (path === null) next.delete("folder");
        else next.set("folder", path);
        return next;
      },
      { replace: false },
    );
  const openDoc = (documentId: string) => navigate(`/documents/${encodeURIComponent(documentId)}`);
  const actions = useContainerActions({
    kind, id, label, canEdit, canManage,
    onOpened: (d) => openDoc(d.document_id),
    onSettled: () => setSelected(new Map()),
  });
  // Added files appear in the list; the person stays where they are.
  const uploader = useWorkspaceUpload(kind, id, undefined, `browser-upload-input-${kind}`);
  const upload = (start: UploadStart = "files") => (onAdd ? onAdd(folder ?? null, { start }) : uploader.pick(folder ?? ""));

  const query = useDebounced(filter.trim(), 200);
  const filtering = !!(query || tag);
  const root = useWorkspaceItems(kind, id, { folder: "", recursive: true });
  const here = useWorkspaceItems(kind, id, {
    folder: filtering ? "" : folder ?? "",
    recursive: filtering || folder === null,
    q: query || undefined,
    tag: tag || undefined,
  });
  const total = root.data?.total ?? 0;
  // Tags offered in the filter: only those something here carries, with how many (a tag with no match is no use).
  const tagCounts = new Map<string, number>();
  for (const d of root.data?.documents ?? []) if (isDoc(d)) for (const t of d.tags.user) tagCounts.set(t, (tagCounts.get(t) ?? 0) + 1);
  const hereTags = [...tagCounts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const empty = !!root.data && root.data.total === 0 && root.data.folders.length === 0;
  const clearFilters = () => { setFilter(""); setTag(""); };

  const toggle = (doc: WorkspaceDocument) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(doc.document_id)) next.delete(doc.document_id);
      else next.set(doc.document_id, doc);
      return next;
    });

  // Esc clears a selection, as it closes everything else.
  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === "Escape" && selected.size > 0 && !(e.target as HTMLElement).closest("[role=dialog],[role=menu]")) {
      e.stopPropagation();
      setSelected(new Map());
    }
  };

  // Files dropped from the desktop go into the open folder.
  const onDragOver = (e: DragEvent) => {
    if (!canEdit || !e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    setDropping(true);
  };
  const onDrop = (e: DragEvent) => {
    setDropping(false);
    if (!canEdit || !e.dataTransfer.files.length) return;
    e.preventDefault();
    // A matter's files go through its dialog first (what they are, who reads an email), already filled with the drop.
    if (onAdd) onAdd(folder ?? null, { files: Array.from(e.dataTransfer.files) });
    else void uploader.upload(Array.from(e.dataTransfer.files), folder ?? "");
  };

  return (
    <div className="space-y-3">
      {/* What colleagues shared with you comes first: otherwise it sits below every one of your own files. */}
      {kind === "library" && <SharedWithMe />}
      <div
        className={cn("relative grid min-h-[28rem] overflow-hidden rounded-lg border border-border bg-card md:grid-cols-[15rem_minmax(0,1fr)]", dropping && "ring-2 ring-wine/40")}
        onDragOver={onDragOver}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDropping(false); }}
        onDrop={onDrop}
        onKeyDown={onKeyDown}
        data-testid={kind === "matter" ? "matter-browser" : "container-browser"}
        data-kind={kind}
      >
        {dropping && (
          <div className="pointer-events-none absolute inset-2 z-10 flex items-center justify-center rounded-md border-2 border-dashed border-wine/60 bg-card/80 text-sm text-wine">
            Drop to add to {folder ? folder : label}
          </div>
        )}
        <FolderTree kind={kind} id={id} hiddenOnPhone={!!root.data && root.data.folders.length === 0} folders={root.data?.folders ?? []} loaded={!!root.data} total={total} openPath={filtering ? null : folder}
          onOpen={(p) => { setFilter(""); setTag(""); open(p); }} actions={actions} />

        <section className="min-w-0" aria-label="Folder contents">
          <Toolbar
            kind={kind}
            folder={folder}
            filtering={filtering}
            onOpen={open}
            filter={filter}
            setFilter={setFilter}
            tag={tag}
            setTag={setTag}
            actions={actions}
            canEdit={canEdit}
            onUpload={canEdit ? upload : undefined}
            label={label}
            matterFlow={!!onAdd}
            tags={hereTags}
          />
          {selected.size > 0 && (
            <BulkBar count={selected.size} actions={actions} docs={[...selected.values()]} onClear={() => setSelected(new Map())} />
          )}

          {here.isPending ? (
            <SkeletonRows />
          ) : here.isError ? (
            <p className="p-6 text-sm text-destructive" role="alert">
              This folder could not be read.{" "}
              <button type="button" className="font-medium underline" onClick={() => void here.refetch()}>Try again</button>
            </p>
          ) : empty && !filtering ? (
            <EmptyContainer kind={kind} canEdit={canEdit} onUpload={() => upload()} onTemplate={() => actions.fromTemplate(folder ?? "")} hint={emptyHint} />
          ) : (
            <Contents
              kind={kind}
              folders={folder !== null && !filtering ? here.data.folders : []}
              items={here.data.documents}
              showFolder={folder === null || filtering}
              onOpenFolder={open}
              filtered={filtering}
              query={query}
              onClearFilters={clearFilters}
              sortKey={sortKey}
              sortDir={sortDir}
              onSort={sortBy}
              selected={selected}
              onToggle={toggle}
              onToggleAll={(docs, on) => setSelected(on ? new Map(docs.map((d) => [d.document_id, d])) : new Map())}
              actions={actions}
              onOpenDoc={openDoc}
              onOpenWord={surface.word_editor ? (d) => navigate(`/documents/${encodeURIComponent(d)}/write`) : undefined}
            />
          )}
        </section>
      </div>

      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        {canEdit && <span>Drop files anywhere on the list to add them to the open folder.</span>}
        <Link to={`${workspaceHref(kind, id)}${folder ? `?folder=${encodeURIComponent(folder)}` : ""}`} className="inline-flex items-center gap-1 font-medium text-wine hover:underline" data-testid="browser-open-tabs">
          <Icon name="tab" style={{ fontSize: 15 }} /> Open in tabs, side by side
        </Link>
        {extra}
      </p>

      <UploadToast progress={uploader.progress} />
      {uploader.element}
      {actions.dialogs}
    </div>
  );
}

function Toolbar({
  kind,
  folder,
  filtering,
  onOpen,
  filter,
  setFilter,
  tag,
  setTag,
  actions,
  canEdit,
  onUpload,
  label,
  matterFlow,
  tags,
}: {
  label: string;
  /** Tags on this container's documents, with counts. */
  tags: [string, number][];
  /** The matter's own dialog takes uploads: it offers folders, emails and pasted text too. */
  matterFlow: boolean;
  canEdit: boolean;
  kind: WorkspaceKind;
  folder: string | null;
  filtering: boolean;
  onOpen: (path: string | null) => void;
  filter: string;
  setFilter: (v: string) => void;
  tag: string;
  setTag: (v: string) => void;
  actions: ContainerActions;
  onUpload?: (start?: UploadStart) => void;
}) {
  const where = folder ? folder.split("/").join(" › ") : label;
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
      {filtering ? (
        <span className="text-sm font-medium text-ink" data-testid="browser-filtering">Everything here that matches</span>
      ) : (
        <Crumbs folder={folder} onOpen={onOpen} />
      )}
      <div className="ml-auto flex flex-wrap items-center gap-2">
        <label className="flex h-8 w-44 items-center gap-2 rounded-md border border-border bg-background px-2.5 text-sm focus-within:border-wine/50 sm:w-56">
          <Icon name="filter_list" className="text-muted-foreground" style={{ fontSize: 16 }} />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter by name"
            aria-label="Filter documents by name"
            className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
            data-testid={kind === "matter" ? "matter-browser-filter" : "browser-filter"}
          />
        </label>
        {(tags.length > 0 || tag) && (
          <select value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Filter by tag" data-testid="browser-tag-filter"
            className={cn("h-8 max-w-[9rem] rounded-md border border-border bg-background px-2 text-sm", tag && "border-wine/60 text-wine")}>
            <option value="">Any tag</option>
            {tags.map(([t, n]) => <option key={t} value={t}>#{t} ({n})</option>)}
          </select>
        )}
        {canEdit && (
          // One way to add anything here; the menu names where it goes (plan 29 W6).
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" data-testid="browser-add">
                <Icon name="add" style={{ fontSize: 17 }} /> Add
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-72">
              <DropdownMenuLabel className="truncate text-xs font-normal text-muted-foreground" data-testid="browser-add-where">
                Adds to <span className="font-semibold text-foreground">{where}</span>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              {onUpload && (
                <DropdownMenuItem onSelect={() => onUpload("files")} data-testid="browser-upload" title={ACCEPTED_HINT}>
                  <Icon name="upload_file" style={{ fontSize: 16 }} /> Upload files…
                </DropdownMenuItem>
              )}
              {onUpload && matterFlow && (
                <>
                  <DropdownMenuItem onSelect={() => onUpload("folder")} data-testid="browser-upload-folder">
                    <Icon name="drive_folder_upload" style={{ fontSize: 16 }} /> Upload a folder…
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => onUpload("email")} data-testid="browser-file-email">
                    <Icon name="mail" style={{ fontSize: 16 }} /> File emails (.eml, .msg)…
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => onUpload("text")} data-testid="browser-paste-text">
                    <Icon name="edit_note" style={{ fontSize: 16 }} /> Write or paste a note…
                  </DropdownMenuItem>
                </>
              )}
              {kind !== "firm" && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onSelect={() => actions.fromTemplate(folder ?? "")} data-testid="browser-from-template">
                    <Icon name="note_add" style={{ fontSize: 16 }} /> New from a firm template…
                  </DropdownMenuItem>
                </>
              )}
              {(kind === "matter" || kind === "project") && (
                <DropdownMenuItem onSelect={() => actions.fromLibrary(folder ?? "")} data-testid="browser-from-library">
                  <Icon name="person_book" style={{ fontSize: 16 }} /> Copy in from My library…
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => actions.ask({ type: "new-folder", parent: folder ?? "" })} data-testid="browser-new-folder">
                <Icon name="create_new_folder" style={{ fontSize: 16 }} /> New folder{folder ? ` in ${folder.split("/").pop()}` : ""}…
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </div>
  );
}

/** The folder tree: arrow keys move, → / ← open and close (WAI-ARIA tree pattern, simplified). */
function FolderTree({
  kind,
  id,
  hiddenOnPhone,
  folders,
  loaded,
  total,
  openPath,
  onOpen,
  actions,
}: {
  kind: WorkspaceKind;
  id: string;
  /** No folders: on a phone the tree would only take room from the list. */
  hiddenOnPhone?: boolean;
  folders: WorkspaceFolder[];
  loaded: boolean;
  total: number;
  openPath: string | null;
  onOpen: (path: string | null) => void;
  actions: ContainerActions;
}) {
  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const rows = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-tree-row]"));
    const at = rows.indexOf(document.activeElement as HTMLElement);
    if (at < 0) return;
    const go = (i: number) => {
      const row = rows[Math.max(0, Math.min(rows.length - 1, i))];
      rows.forEach((r) => r.setAttribute("tabindex", r === row ? "0" : "-1"));
      row?.focus();
    };
    if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(rows.length - 1);
    else return;
    e.preventDefault();
  };
  return (
    <nav className={cn("max-h-56 overflow-y-auto border-b border-border bg-paper/60 p-2 md:max-h-none md:border-b-0 md:border-r", hiddenOnPhone && "hidden md:block")} aria-label="Folders" data-testid={kind === "matter" ? "matter-folder-tree" : "browser-folder-tree"}>
      <div onKeyDown={onKeyDown}>
        <TreeRow label="All documents" icon="inventory_2" count={total} active={openPath === null} depth={0} onClick={() => onOpen(null)} testId="folder-all" />
        <div className="mt-1">
          {folders.map((f) => (
            <FolderNode key={f.path} kind={kind} id={id} folder={f} depth={0} openPath={openPath} onOpen={onOpen} actions={actions} />
          ))}
          {loaded && folders.length === 0 && <p className="px-3 py-2 text-xs text-muted-foreground">No folders yet.</p>}
        </div>
      </div>
    </nav>
  );
}

function FolderNode({ kind, id, folder, depth, openPath, onOpen, actions }: {
  kind: WorkspaceKind; id: string; folder: WorkspaceFolder; depth: number; openPath: string | null; onOpen: (path: string) => void; actions: ContainerActions;
}) {
  const inside = openPath !== null && (openPath === folder.path || openPath.startsWith(folder.path + "/"));
  const [expanded, setExpanded] = useState(inside);
  // Children are read only when the folder is opened in the tree.
  const kids = useWorkspaceItems(kind, id, { folder: folder.path, enabled: expanded || inside });
  const children = kids.data?.folders ?? [];
  const show = expanded || inside;
  return (
    <div>
      <TreeRow
        label={folder.name}
        icon={show ? "folder_open" : "folder"}
        filled={folder.document_count > 0}
        count={folder.document_count}
        active={openPath === folder.path}
        depth={depth}
        expandable={!kids.data || children.length > 0}
        expanded={show}
        onToggle={() => setExpanded((v) => !v)}
        onClick={() => {
          onOpen(folder.path);
          setExpanded(true);
        }}
        testId={`folder-${folder.path}`}
        menu={actions.canEdit ? (
          <>
            <DropdownMenuItem onSelect={() => actions.ask({ type: "new-folder", parent: folder.path })}>
              <Icon name="create_new_folder" style={{ fontSize: 16 }} /> New folder inside
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => actions.ask({ type: "rename-folder", path: folder.path })}>
              <Icon name="drive_file_rename_outline" style={{ fontSize: 16 }} /> Rename or move…
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => actions.removeFolder(folder.path)} className="text-destructive">
              <Icon name="delete" style={{ fontSize: 16 }} /> Delete folder
            </DropdownMenuItem>
          </>
        ) : undefined}
      />
      {show && (
        <div>
          {children.map((c) => (
            <FolderNode key={c.path} kind={kind} id={id} folder={c} depth={depth + 1} openPath={openPath} onOpen={onOpen} actions={actions} />
          ))}
        </div>
      )}
    </div>
  );
}

function TreeRow({ label, icon, filled, count, active, depth, expandable, expanded, onToggle, onClick, testId, menu }: {
  label: string;
  icon: string;
  filled?: boolean;
  count?: number;
  active: boolean;
  depth: number;
  expandable?: boolean;
  expanded?: boolean;
  onToggle?: () => void;
  onClick: () => void;
  testId?: string;
  menu?: ReactNode;
}) {
  return (
    <div
      className={cn("group flex items-center rounded-md pr-1 text-sm transition-colors", active ? "bg-wine-soft text-wine" : "text-foreground hover:bg-secondary")}
      style={{ paddingLeft: 4 + depth * 14 }}
    >
      {onToggle ? (
        <button
          type="button"
          tabIndex={-1}
          onClick={onToggle}
          aria-label={expanded ? `Collapse ${label}` : `Expand ${label}`}
          className={cn("flex h-8 w-5 shrink-0 items-center justify-center text-muted-foreground", !expandable && "invisible")}
        >
          <Icon name={expanded ? "expand_more" : "chevron_right"} style={{ fontSize: 16 }} />
        </button>
      ) : (
        <span className="w-5 shrink-0" />
      )}
      <button
        type="button"
        aria-current={active ? "true" : undefined}
        aria-expanded={onToggle && expandable ? !!expanded : undefined}
        tabIndex={active ? 0 : -1}
        data-tree-row
        onClick={onClick}
        onKeyDown={(e) => {
          if (!onToggle) return;
          if (e.key === "ArrowRight" && !expanded) { e.preventDefault(); e.stopPropagation(); onToggle(); }
          else if (e.key === "ArrowLeft" && expanded) { e.preventDefault(); e.stopPropagation(); onToggle(); }
        }}
        data-testid={testId}
        className="flex min-w-0 flex-1 items-center gap-2 py-1.5 text-left"
      >
        <Icon name={icon} className={cn("shrink-0", filled ? "text-folder" : "text-muted-foreground")}
          style={{ fontSize: 18, fontVariationSettings: filled ? "'FILL' 1" : undefined }} />
        <span className="truncate" title={label}>{label}</span>
        {count != null && count > 0 && <span className="ml-auto pl-2 text-xs tabular-nums text-muted-foreground">{count}</span>}
      </button>
      {menu && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={`Folder ${label} actions`} tabIndex={active ? 0 : -1}
              className="shrink-0 rounded p-1 text-muted-foreground opacity-0 hover:bg-card focus-visible:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100 [@media(hover:none)]:opacity-100">
              <Icon name="more_horiz" style={{ fontSize: 16 }} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-56">{menu}</DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}

function Crumbs({ folder, onOpen }: { folder: string | null; onOpen: (path: string | null) => void }) {
  const parts = folder ? folder.split("/") : [];
  return (
    <ol className="flex min-w-0 flex-wrap items-center gap-1 text-sm" data-testid="matter-browser-crumbs">
      <li>
        <button type="button" onClick={() => onOpen(null)} className={cn("hover:underline", parts.length ? "text-muted-foreground" : "font-medium text-ink")}>
          All documents
        </button>
      </li>
      {parts.map((name, i) => {
        const path = parts.slice(0, i + 1).join("/");
        const last = i === parts.length - 1;
        return (
          <li key={path} className="flex items-center gap-1">
            <Icon name="chevron_right" className="text-muted-foreground" style={{ fontSize: 14 }} />
            <button type="button" onClick={() => onOpen(path)} aria-current={last ? "location" : undefined}
              className={cn("truncate hover:underline", last ? "font-medium text-ink" : "text-muted-foreground")}>
              {name}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function BulkBar({ count, docs, actions, onClear }: { count: number; docs: WorkspaceDocument[]; actions: ContainerActions; onClear: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1 border-b border-border bg-wine-soft/50 px-4 py-1.5 text-sm" data-testid="browser-bulk" role="toolbar" aria-label="Selected documents">
      <span className="mr-2 font-medium text-wine" aria-live="polite">{count} selected</span>
      {actions.canEdit && <BulkButton icon="drive_file_move" label="Move to folder" onClick={() => actions.ask({ type: "move", docs })} />}
      <BulkButton icon="add_link" label="Add to a matter or project" onClick={() => actions.ask({ type: "link-many", docs })} />
      {actions.canEdit && <BulkButton icon="sell" label="Tag" onClick={() => actions.ask({ type: "tag-many", docs })} />}
      {actions.canManage && <BulkButton icon="delete" label="Move to trash" onClick={() => actions.trash(docs)} />}
      <button type="button" className="ml-auto rounded px-2 py-1 text-muted-foreground hover:bg-card hover:text-foreground" onClick={onClear}>Clear</button>
    </div>
  );
}

function BulkButton({ icon, label, onClick }: { icon: string; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center gap-1.5 rounded px-2 py-1 hover:bg-card">
      <Icon name={icon} style={{ fontSize: 16 }} /> {label}
    </button>
  );
}

function fileIcon(d: WorkspaceDocument) {
  const t = `${d.mime_type ?? ""} ${d.title}`.toLowerCase();
  if (/message\/rfc822|\.eml|\.msg|outlook/.test(t)) return "mail";
  if (/pdf/.test(t)) return "picture_as_pdf";
  if (/sheet|excel|\.xlsx?|csv/.test(t)) return "table_chart";
  if (/presentation|powerpoint|\.pptx?/.test(t)) return "slideshow";
  if (/image\//.test(t)) return "image";
  return "description";
}

const isDoc = (i: WorkspaceItem): i is WorkspaceDocument => !i.restricted;

type SortKey = "name" | "number" | "type" | "modified" | "folder";

/** Where a document lives, from its tags (the home one), for a row that is only shown here. */
const homeLabel = (d: WorkspaceDocument) => d.tags.system.find((t) => t.home)?.label ?? null;

function sortItems(items: WorkspaceItem[], key: SortKey | null, dir: "asc" | "desc"): WorkspaceItem[] {
  if (!key) return items;
  const value = (d: WorkspaceDocument): string | number =>
    key === "name" ? displayTitle(d.title).toLowerCase()
    : key === "number" ? (d.doc_number ?? 0) * 1000 + (d.version_number ?? 0)
    : key === "type" ? (d.document_type ?? "~").toLowerCase()
    : key === "folder" ? d.folder.toLowerCase()
    : d.updated_at ?? d.doc_date ?? "";
  const sign = dir === "asc" ? 1 : -1;
  return [...items].sort((x, y) => {
    if (!isDoc(x) || !isDoc(y)) return isDoc(x) ? -1 : isDoc(y) ? 1 : 0; // restricted placements stay last
    const vx = value(x), vy = value(y);
    return (vx < vy ? -1 : vx > vy ? 1 : 0) * sign;
  });
}

function SortHead({ label, sort, current, dir, onSort, className, align }: {
  label: string; sort: SortKey; current: SortKey | null; dir: "asc" | "desc"; onSort: (k: SortKey) => void; className?: string; align?: "right";
}) {
  const on = current === sort;
  return (
    <th scope="col" className={cn("px-2 py-1 font-medium", className)} aria-sort={on ? (dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => onSort(sort)} data-testid={`sort-${sort}`}
        className={cn("inline-flex min-h-8 items-center gap-1 rounded px-1 text-xs hover:text-foreground", align === "right" && "ml-auto", on && "text-foreground")}>
        {label}
        <Icon name={on ? (dir === "asc" ? "arrow_upward" : "arrow_downward") : "unfold_more"} style={{ fontSize: 14 }} aria-hidden />
      </button>
    </th>
  );
}

function Contents({
  kind,
  folders,
  items,
  showFolder,
  onOpenFolder,
  filtered,
  query,
  onClearFilters,
  sortKey,
  sortDir,
  onSort,
  selected,
  onToggle,
  onToggleAll,
  actions,
  onOpenDoc,
  onOpenWord,
}: {
  kind: WorkspaceKind;
  folders: WorkspaceFolder[];
  items: WorkspaceItem[];
  showFolder: boolean;
  onOpenFolder: (path: string) => void;
  filtered: boolean;
  query: string;
  onClearFilters: () => void;
  sortKey: SortKey | null;
  sortDir: "asc" | "desc";
  onSort: (k: SortKey) => void;
  selected: Map<string, WorkspaceDocument>;
  onToggle: (doc: WorkspaceDocument) => void;
  onToggleAll: (docs: WorkspaceDocument[], on: boolean) => void;
  actions: ContainerActions;
  onOpenDoc: (documentId: string) => void;
  onOpenWord?: (documentId: string) => void;
}) {
  if (folders.length === 0 && items.length === 0) {
    return (
      <div className="p-6" data-testid="browser-nothing">
        <EmptyState
          icon={filtered ? "search_off" : "folder_open"}
          title={filtered ? (query ? `Nothing here matches “${query}”` : "Nothing here has that tag") : "This folder is empty"}
          description={filtered ? "Check the spelling, or search another folder." : actions.canEdit ? "Upload files, or drop them on the list." : undefined}
          action={filtered ? <Button variant="outline" onClick={onClearFilters} data-testid="browser-clear-filters">Clear the filter</Button> : undefined}
        />
      </div>
    );
  }
  const ordered = sortItems(items, sortKey, sortDir);
  const docs = ordered.filter(isDoc);
  const allOn = docs.length > 0 && docs.every((d) => selected.has(d.document_id));
  const someOn = docs.some((d) => selected.has(d.document_id));
  const cols = showFolder ? 7 : 6;
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed text-sm" data-testid={kind === "matter" ? "matter-documents" : "browser-documents"}>
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th className="w-10 py-1 pl-3">
              <label className="flex h-8 w-8 cursor-pointer items-center justify-center">
                <input type="checkbox" className="h-4 w-4 accent-[var(--wine)]" aria-label="Select every document in this list" data-testid="browser-select-all"
                  checked={allOn} ref={(el) => { if (el) el.indeterminate = someOn && !allOn; }}
                  onChange={(e) => onToggleAll(docs, e.target.checked)} />
              </label>
            </th>
            <SortHead label="No." sort="number" current={sortKey} dir={sortDir} onSort={onSort} className="hidden w-20 sm:table-cell" />
            <SortHead label="Name" sort="name" current={sortKey} dir={sortDir} onSort={onSort} />
            {showFolder && <SortHead label="Folder" sort="folder" current={sortKey} dir={sortDir} onSort={onSort} className="hidden w-40 lg:table-cell" />}
            <SortHead label="Class" sort="type" current={sortKey} dir={sortDir} onSort={onSort} className="hidden w-36 md:table-cell" />
            <SortHead label="Modified" sort="modified" current={sortKey} dir={sortDir} onSort={onSort} className="hidden w-28 sm:table-cell" align="right" />
            <th className="w-12 py-2 pr-3"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        {/* ↑ / ↓ move between the rows' names (folders and documents); Enter opens (plan 29 W10). */}
        <tbody onKeyDown={(e) => {
          if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
          const rows = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-row-focus]"));
          const at = rows.indexOf(document.activeElement as HTMLElement);
          if (at < 0) return;
          e.preventDefault();
          rows[Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))]?.focus();
        }}>
          {folders.map((f) => (
            <tr key={f.path} className="cursor-pointer border-b border-border/60 hover:bg-secondary/60" onClick={() => onOpenFolder(f.path)} data-testid="matter-browser-folder">
              <td className="py-2 pl-4" />
              <td className="hidden px-2 py-2 sm:table-cell" />
              <td className="px-2 py-2" colSpan={cols - 2}>
                <span className="flex items-center gap-2" title={f.name}>
                  <Icon name="folder" className={f.document_count > 0 ? "text-folder" : "text-muted-foreground"}
                    style={{ fontSize: 18, fontVariationSettings: f.document_count > 0 ? "'FILL' 1" : undefined }} />
                  <button type="button" data-row-focus onClick={(e) => { e.stopPropagation(); onOpenFolder(f.path); }}
                    className="truncate rounded-sm text-left font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wine/40">{f.name}</button>
                  <span className="shrink-0 text-xs text-muted-foreground">{f.document_count} {f.document_count === 1 ? "document" : "documents"}</span>
                </span>
              </td>
            </tr>
          ))}
          {ordered.map((it) =>
            isDoc(it) ? (
              <DocRow key={`${it.document_id}-${it.link_id ?? "home"}-${it.folder}`} kind={kind} doc={it} showFolder={showFolder} checked={selected.has(it.document_id)}
                onToggle={() => onToggle(it)} actions={actions} onOpen={() => onOpenDoc(it.document_id)}
                onOpenWord={onOpenWord ? () => onOpenWord(it.document_id) : undefined} />
            ) : (
              <tr key={`restricted-${it.link_id}`} className="border-b border-border/60 text-muted-foreground" data-testid="browser-restricted">
                <td className="py-2 pl-4" />
                <td className="hidden px-2 py-2 sm:table-cell">—</td>
                <td className="px-2 py-2" colSpan={cols - 2}
                  title="Someone added a document here from a place you cannot open. Ask its owner, or the matter's team, for access.">
                  <span className="flex items-center gap-2">
                    <Icon name="lock" style={{ fontSize: 16 }} /> A document you cannot open
                  </span>
                </td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

function DocRow({ kind, doc, showFolder, checked, onToggle, actions, onOpen, onOpenWord }: {
  kind: WorkspaceKind;
  doc: WorkspaceDocument;
  showFolder: boolean;
  checked: boolean;
  onToggle: () => void;
  actions: ContainerActions;
  onOpen: () => void;
  onOpenWord?: () => void;
}) {
  const title = displayTitle(doc.title) || doc.title;
  const home = doc.placement === "link" ? homeLabel(doc) : null;
  const tags = doc.tags.user;
  const hasMeta = !!(doc.checked_out_by || doc.private || doc.placement === "link" || tags.length || doc.share_count);
  return (
    <tr className={cn("group cursor-pointer border-b border-border/60 transition-colors", checked ? "bg-wine-soft/40" : "hover:bg-secondary/60")}
      onClick={onOpen} data-testid="matter-browser-row" data-document-id={doc.document_id}>
      <td className="py-1 pl-3" onClick={(e) => e.stopPropagation()}>
        <label className="flex h-8 w-8 cursor-pointer items-center justify-center">
          <input type="checkbox" checked={checked} onChange={onToggle} aria-label={`Select ${title}`} className="h-4 w-4 accent-[var(--wine)]" />
        </label>
      </td>
      <td className="hidden whitespace-nowrap px-2 py-2 align-top text-xs tabular-nums text-muted-foreground sm:table-cell">
        {doc.doc_number != null ? `${doc.doc_number}${doc.version_number != null ? `.${doc.version_number}` : ""}` : "—"}
      </td>
      <td className="px-2 py-2">
        <div className="flex min-w-0 items-center gap-2">
          <Icon name={fileIcon(doc)} className="shrink-0 text-muted-foreground" style={{ fontSize: 17 }} />
          <Link to={`/documents/${encodeURIComponent(doc.document_id)}`} onClick={(e) => e.stopPropagation()} data-row-focus
            className="min-w-0 text-foreground hover:text-wine hover:underline max-sm:break-words sm:truncate" title={doc.title}>
            {title}
          </Link>
        </div>
        <div className="pl-[25px] text-xs tabular-nums text-muted-foreground sm:hidden">{formatDate(doc.updated_at ?? doc.doc_date)}</div>
        {hasMeta && (
          <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 pl-[25px] text-xs text-muted-foreground">
            {doc.checked_out_by && (
              <span className={cn("inline-flex shrink-0 items-center gap-0.5 rounded px-1", doc.checkout_overdue ? "bg-destructive/10 text-destructive" : "bg-wine-soft text-wine")}
                title={`Checked out by ${doc.checked_out_by_name ?? "someone"}${doc.checkout_overdue ? " (overdue)" : ""}`} data-testid="matter-browser-lock">
                <Icon name="lock" style={{ fontSize: 13, fontVariationSettings: "'FILL' 1" }} />
                {(doc.checked_out_by_name ?? "").split(" ")[0]}
              </span>
            )}
            {doc.private && <span className="inline-flex items-center gap-0.5"><Icon name="visibility_lock" style={{ fontSize: 14 }} aria-hidden /> Private</span>}
            {!!doc.share_count && (
              <span className="inline-flex items-center gap-0.5" data-testid="row-shared">
                <Icon name="group" style={{ fontSize: 14 }} aria-hidden /> Shared with {doc.share_count === 1 ? "1 person or team" : `${doc.share_count} people or teams`}
              </span>
            )}
            {doc.placement === "link" && (
              <span className="min-w-0 truncate" title="It is shown here too. One document, one history.">
                {home ? `Lives in ${home}` : "Lives elsewhere"}
              </span>
            )}
            {tags.slice(0, 3).map((t) => <span key={t} className="shrink-0">#{t}</span>)}
            {tags.length > 3 && <span className="shrink-0">+{tags.length - 3}</span>}
          </div>
        )}
      </td>
      {showFolder && <td className="hidden truncate px-2 py-2 align-top text-muted-foreground lg:table-cell" title={doc.folder || undefined}>{doc.folder ? doc.folder.split("/").join(" / ") : "Top level"}</td>}
      <td className="hidden truncate px-2 py-2 align-top text-muted-foreground md:table-cell" title={classText(doc.document_type)}>{classText(doc.document_type)}</td>
      <td className="hidden whitespace-nowrap px-2 py-2 text-right align-top tabular-nums text-muted-foreground sm:table-cell">{formatDate(doc.updated_at ?? doc.doc_date)}</td>
      <td className="py-1 pr-2 text-right align-top" onClick={(e) => e.stopPropagation()}>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={`${title} actions`} data-testid="browser-row-menu"
              className="inline-flex h-8 w-8 items-center justify-center rounded text-muted-foreground hover:bg-secondary hover:text-foreground data-[state=open]:bg-secondary">
              <Icon name="more_horiz" style={{ fontSize: 18 }} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-72">
            <DocumentMenuItems doc={doc} kind={kind} actions={actions} open={onOpen} openWord={onOpenWord} />
          </DropdownMenuContent>
        </DropdownMenu>
      </td>
    </tr>
  );
}

function EmptyContainer({ kind, canEdit, onUpload, onTemplate, hint }: {
  kind: WorkspaceKind; canEdit: boolean; onUpload: () => void; onTemplate: () => void; hint?: string;
}) {
  const copy: Record<WorkspaceKind, { title: string; edit: string; read: string }> = {
    matter: { title: "No documents on this matter yet", edit: "Add the first documents; they are numbered and kept with their versions.", read: "Documents filed on this matter appear here." },
    project: { title: "Nothing in this project yet", edit: "Upload files, start one from a firm template, or add documents from your matters with “Add to a matter or project…”.", read: "Documents added to this project appear here." },
    library: { title: "Your library is empty", edit: "Upload a draft, a note or some research, or start from a firm template.", read: "Your roles do not allow adding files. Anything a colleague shares with you is listed above." },
    firm: { title: "No templates yet", edit: "Upload approved starting points here, or use “Copy into firm templates…” on a good matter document.", read: "Your knowledge managers add templates; ask them for the ones you need." },
  };
  const c = copy[kind];
  return (
    <div className="p-6" data-testid={kind === "library" ? "library-welcome" : "browser-empty"}>
      <EmptyState
        icon={kind === "firm" ? "library_books" : kind === "library" ? "person_book" : "folder_open"}
        title={c.title}
        description={hint ?? (canEdit ? c.edit : c.read)}
        action={canEdit ? (
          <div className="flex flex-wrap gap-2">
            <Button onClick={onUpload}><Icon name="upload" style={{ fontSize: 17 }} /> {kind === "matter" ? "Add documents" : "Upload files"}</Button>
            {kind !== "firm" && <Button variant="outline" onClick={onTemplate}>Start from a template</Button>}
          </div>
        ) : undefined}
      />
    </div>
  );
}

/** Files colleagues shared with you from their libraries. */
function SharedWithMe() {
  const shared = useSharedWithMe();
  const docs = shared.data ?? [];
  if (!docs.length) return null;
  return (
    <section className="rounded-lg border border-border bg-card" data-testid="shared-with-me">
      <h2 className="border-b border-border px-4 py-2.5 text-sm font-medium text-ink">Shared with you <span className="ml-1 font-normal text-muted-foreground">{docs.length}</span></h2>
      <ul className="divide-y divide-border/60">
        {docs.map((d) => (
          <li key={d.document_id}>
            <Link to={`/documents/${encodeURIComponent(d.document_id)}`} className="flex items-center gap-3 px-4 py-2 text-sm hover:bg-secondary/60">
              <Icon name={fileIcon(d)} className="shrink-0 text-muted-foreground" style={{ fontSize: 17 }} />
              <span className="min-w-0 flex-1 truncate">{displayTitle(d.title) || d.title}</span>
              <span className="shrink-0 text-xs text-muted-foreground">{d.owner_name ? `from ${d.owner_name}` : ""} · {d.share_level === "edit" ? "can edit" : "can read"}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function SkeletonRows() {
  return (
    <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading the folder">
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="h-8 animate-pulse rounded bg-secondary/70" style={{ width: `${92 - i * 6}%` }} />
      ))}
    </div>
  );
}
