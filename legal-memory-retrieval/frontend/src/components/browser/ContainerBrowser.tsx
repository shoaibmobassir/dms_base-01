import { useState, type DragEvent, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useSurface } from "@/api/surface";
import { ACCEPTED_HINT } from "@/api/uploads";
import {
  displayTitle,
  useSharedWithMe,
  useTagSuggestions,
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
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { DocumentMenuItems, useContainerActions, type ContainerActions } from "@/components/workbench/containerActions";
import { UploadToast } from "@/components/workbench/UploadToast";
import { useWorkspaceUpload } from "@/components/workbench/useWorkspaceUpload";
import { formatDate } from "@/lib/format";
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
  onAdd?: () => void;
  /** What to say in an empty container the person can add to. */
  emptyHint?: string;
  /** More quiet links for the line under the list (e.g. download everything). */
  extra?: ReactNode;
}) {
  const navigate = useNavigate();
  const surface = useSurface();
  const [params, setParams] = useSearchParams();
  const folder = params.get("folder"); // null = every document here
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
  const upload = () => (onAdd ? onAdd() : uploader.pick(folder ?? ""));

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
  const empty = !!root.data && root.data.total === 0 && root.data.folders.length === 0;

  const toggle = (doc: WorkspaceDocument) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(doc.document_id)) next.delete(doc.document_id);
      else next.set(doc.document_id, doc);
      return next;
    });

  // Files dropped from the desktop go into the open folder.
  const onDragOver = (e: DragEvent) => {
    if (!canEdit || onAdd || !e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    setDropping(true);
  };
  const onDrop = (e: DragEvent) => {
    setDropping(false);
    if (!canEdit || onAdd || !e.dataTransfer.files.length) return;
    e.preventDefault();
    void uploader.upload(Array.from(e.dataTransfer.files), folder ?? "");
  };

  return (
    <div className="space-y-3">
      <div
        className={cn("relative grid min-h-[28rem] overflow-hidden rounded-lg border border-border bg-card md:grid-cols-[15rem_minmax(0,1fr)]", dropping && "ring-2 ring-wine/40")}
        onDragOver={onDragOver}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDropping(false); }}
        onDrop={onDrop}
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
            onUpload={canEdit ? upload : undefined}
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
            <EmptyContainer kind={kind} canEdit={canEdit} onUpload={upload} onTemplate={actions.fromTemplate} hint={emptyHint} />
          ) : (
            <Contents
              kind={kind}
              folders={folder !== null && !filtering ? here.data.folders : []}
              items={here.data.documents}
              showFolder={folder === null || filtering}
              onOpenFolder={open}
              filtered={filtering}
              selected={selected}
              onToggle={toggle}
              actions={actions}
              onOpenDoc={openDoc}
              onOpenWord={surface.word_editor ? (d) => navigate(`/documents/${encodeURIComponent(d)}/write`) : undefined}
            />
          )}
        </section>
      </div>

      {kind === "library" && <SharedWithMe />}

      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        {canEdit && !onAdd && <span>Drop files anywhere on the list to add them. {ACCEPTED_HINT}.</span>}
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
  onUpload,
}: {
  kind: WorkspaceKind;
  folder: string | null;
  filtering: boolean;
  onOpen: (path: string | null) => void;
  filter: string;
  setFilter: (v: string) => void;
  tag: string;
  setTag: (v: string) => void;
  actions: ContainerActions;
  onUpload?: () => void;
}) {
  const tags = useTagSuggestions("");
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
        {(tags.data ?? []).length > 0 && (
          <select value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Filter by tag" data-testid="browser-tag-filter"
            className={cn("h-8 max-w-[9rem] rounded-md border border-border bg-background px-2 text-sm", tag && "border-wine/60 text-wine")}>
            <option value="">Any tag</option>
            {(tags.data ?? []).map((t) => <option key={t.tag} value={t.tag}>#{t.tag}</option>)}
          </select>
        )}
        {onUpload && (
          <>
            <Button size="sm" onClick={onUpload} data-testid={kind === "matter" ? "matter-add-documents" : "browser-upload"} title={ACCEPTED_HINT}>
              <Icon name="upload" style={{ fontSize: 17 }} /> {kind === "matter" ? "Add documents" : "Upload"}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" data-testid="browser-new">
                  <Icon name="add" style={{ fontSize: 17 }} /> New
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                <DropdownMenuItem onSelect={() => actions.ask({ type: "new-folder", parent: folder ?? "" })} data-testid="browser-new-folder">
                  <Icon name="create_new_folder" style={{ fontSize: 16 }} /> Folder{folder ? ` in ${folder.split("/").pop()}` : ""}
                </DropdownMenuItem>
                {kind !== "firm" && (
                  <DropdownMenuItem onSelect={actions.fromTemplate} data-testid="browser-from-template">
                    <Icon name="note_add" style={{ fontSize: 16 }} /> Document from a firm template
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </>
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
    const go = (i: number) => rows[Math.max(0, Math.min(rows.length - 1, i))]?.focus();
    if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(rows.length - 1);
    else return;
    e.preventDefault();
  };
  return (
    <nav className={cn("max-h-56 overflow-y-auto border-b border-border bg-paper/60 p-2 md:max-h-none md:border-b-0 md:border-r", hiddenOnPhone && "hidden md:block")} aria-label="Folders" data-testid={kind === "matter" ? "matter-folder-tree" : "browser-folder-tree"}>
      <div role="tree" aria-label="Folders" onKeyDown={onKeyDown}>
        <TreeRow label="All documents" icon="inventory_2" count={total} active={openPath === null} depth={0} onClick={() => onOpen(null)} testId="folder-all" />
        <div className="mt-1" role="group">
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
    <div role="none">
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
        <div role="group">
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
        role="treeitem"
        aria-selected={active}
        aria-expanded={onToggle && expandable ? !!expanded : undefined}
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
        <span className="truncate">{label}</span>
        {count != null && count > 0 && <span className="ml-auto pl-2 text-xs tabular-nums text-muted-foreground">{count}</span>}
      </button>
      {menu && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={`Folder ${label} actions`}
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
      <span className="mr-2 font-medium text-wine">{count} selected</span>
      {actions.canEdit && <BulkButton icon="drive_file_move" label="Move to folder" onClick={() => actions.ask({ type: "move", docs })} />}
      <BulkButton icon="add_link" label="Add to a matter or project" onClick={() => actions.ask({ type: "link-many", docs })} />
      <BulkButton icon="sell" label="Tag" onClick={() => actions.ask({ type: "tag-many", docs })} />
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

function Contents({
  kind,
  folders,
  items,
  showFolder,
  onOpenFolder,
  filtered,
  selected,
  onToggle,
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
  selected: Map<string, WorkspaceDocument>;
  onToggle: (doc: WorkspaceDocument) => void;
  actions: ContainerActions;
  onOpenDoc: (documentId: string) => void;
  onOpenWord?: (documentId: string) => void;
}) {
  if (folders.length === 0 && items.length === 0) {
    return (
      <div className="p-6">
        <EmptyState
          icon={filtered ? "search_off" : "folder_open"}
          title={filtered ? "Nothing here matches" : "This folder is empty"}
          description={filtered ? "Try fewer letters, another tag, or look in All documents." : actions.canEdit ? "Upload files, or drop them on the list." : undefined}
        />
      </div>
    );
  }
  const cols = showFolder ? 7 : 6;
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed text-sm" data-testid={kind === "matter" ? "matter-documents" : "browser-documents"}>
        <thead>
          <tr className="border-b border-border text-left text-xs uppercase tracking-[0.06em] text-muted-foreground">
            <th className="w-10 py-2 pl-4 font-medium"><span className="sr-only">Select</span></th>
            <th className="hidden w-20 px-2 py-2 font-medium sm:table-cell" title="Document number and version">No.</th>
            <th className="px-2 py-2 font-medium">Name</th>
            {showFolder && <th className="hidden w-40 px-2 py-2 font-medium lg:table-cell">Folder</th>}
            <th className="hidden w-36 px-2 py-2 font-medium sm:table-cell">Type</th>
            <th className="w-24 px-2 py-2 text-right font-medium sm:w-28">Modified</th>
            <th className="w-12 py-2 pr-3"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {folders.map((f) => (
            <tr key={f.path} className="cursor-pointer border-b border-border/60 hover:bg-secondary/60" onClick={() => onOpenFolder(f.path)} data-testid="matter-browser-folder">
              <td className="py-2 pl-4" />
              <td className="hidden px-2 py-2 sm:table-cell" />
              <td className="px-2 py-2" colSpan={cols - 2}>
                <span className="flex items-center gap-2">
                  <Icon name="folder" className={f.document_count > 0 ? "text-folder" : "text-muted-foreground"}
                    style={{ fontSize: 18, fontVariationSettings: f.document_count > 0 ? "'FILL' 1" : undefined }} />
                  <span className="font-medium">{f.name}</span>
                  <span className="text-xs text-muted-foreground">{f.document_count} {f.document_count === 1 ? "document" : "documents"}</span>
                </span>
              </td>
            </tr>
          ))}
          {items.map((it) =>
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
  return (
    <tr className={cn("group cursor-pointer border-b border-border/60 transition-colors", checked ? "bg-wine-soft/40" : "hover:bg-secondary/60")}
      onClick={onOpen} data-testid="matter-browser-row" data-document-id={doc.document_id}>
      <td className="py-1 pl-3" onClick={(e) => e.stopPropagation()}>
        <label className="flex h-8 w-8 cursor-pointer items-center justify-center">
          <input type="checkbox" checked={checked} onChange={onToggle} aria-label={`Select ${title}`} className="h-4 w-4 accent-[var(--wine)]" />
        </label>
      </td>
      <td className="hidden whitespace-nowrap px-2 py-2 font-mono-id text-xs text-muted-foreground sm:table-cell">
        {doc.doc_number != null ? `${doc.doc_number}${doc.version_number != null ? `.${doc.version_number}` : ""}` : "—"}
      </td>
      <td className="px-2 py-2">
        <span className="flex min-w-0 items-center gap-2">
          <Icon name={fileIcon(doc)} className="shrink-0 text-muted-foreground" style={{ fontSize: 17 }} />
          <Link to={`/documents/${encodeURIComponent(doc.document_id)}`} onClick={(e) => e.stopPropagation()}
            className="truncate text-foreground hover:text-wine hover:underline" title={doc.title}>
            {title}
          </Link>
          {doc.checked_out_by && (
            <span className={cn("inline-flex shrink-0 items-center gap-0.5 rounded px-1 text-xs", doc.checkout_overdue ? "bg-destructive/10 text-destructive" : "bg-wine-soft text-wine")}
              title={`Checked out by ${doc.checked_out_by_name ?? "someone"}${doc.checkout_overdue ? " (overdue)" : ""}`} data-testid="matter-browser-lock">
              <Icon name="lock" style={{ fontSize: 13, fontVariationSettings: "'FILL' 1" }} />
              {(doc.checked_out_by_name ?? "").split(" ")[0]}
            </span>
          )}
          {doc.private && <Icon name="visibility_lock" aria-label="Private" className="shrink-0 text-muted-foreground" style={{ fontSize: 15 }} />}
          {doc.placement === "link" && (
            <span className="shrink-0 rounded bg-secondary px-1.5 text-xs text-muted-foreground"
              title="It lives in another matter, project or library and is shown here too: one document, one history.">
              linked
            </span>
          )}
          {doc.tags.user.slice(0, 2).map((t) => <span key={t} className="hidden shrink-0 text-xs text-muted-foreground md:inline">#{t}</span>)}
        </span>
      </td>
      {showFolder && <td className="hidden truncate px-2 py-2 text-muted-foreground lg:table-cell">{doc.folder ? doc.folder.split("/").join(" / ") : "Top level"}</td>}
      <td className="hidden truncate px-2 py-2 text-muted-foreground sm:table-cell" title={doc.document_type ?? undefined}>{doc.document_type ?? "—"}</td>
      <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums text-muted-foreground">{formatDate(doc.updated_at ?? doc.doc_date)}</td>
      <td className="py-1 pr-2 text-right" onClick={(e) => e.stopPropagation()}>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={`${title} actions`} data-testid="browser-row-menu"
              className="inline-flex h-8 w-8 items-center justify-center rounded text-muted-foreground hover:bg-secondary hover:text-foreground data-[state=open]:bg-secondary">
              <Icon name="more_horiz" style={{ fontSize: 18 }} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-64">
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
    library: { title: "Your library is empty", edit: "Drafts, notes and research that do not belong to a matter yet. Only you see them, plus anyone you share a file with. They are never in firm search or Ask the Firm.", read: "Files shared with you appear below." },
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
