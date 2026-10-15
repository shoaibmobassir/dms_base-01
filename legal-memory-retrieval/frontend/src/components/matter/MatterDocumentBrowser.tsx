import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useWorkspaceItems, type WorkspaceDocument, type WorkspaceFolder, type WorkspaceItem } from "@/api/workspaces";
import { EmptyState, Icon } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * A matter's documents as a lawyer expects to browse them: the folder tree on the left, the open folder's
 * contents on the right with the number people quote, the version, and who has a document checked out.
 * The open folder lives in the address (``?tab=documents&folder=…``) so Back and shared links keep it.
 */
export function MatterDocumentBrowser({ matterId }: { matterId: string }) {
  const [params, setParams] = useSearchParams();
  const folder = params.get("folder"); // null = every document in the matter
  const [filter, setFilter] = useState("");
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

  const root = useWorkspaceItems("matter", matterId, { folder: "", recursive: true });
  const here = useWorkspaceItems("matter", matterId, {
    folder: folder ?? "",
    recursive: folder === null,
    q: filter.trim() || undefined,
  });
  const total = root.data?.total ?? 0;

  return (
    <div className="grid min-h-[28rem] overflow-hidden rounded-lg border border-border bg-card md:grid-cols-[15rem_minmax(0,1fr)]" data-testid="matter-browser">
      <nav className="border-b border-border bg-paper/60 p-2 md:border-b-0 md:border-r" aria-label="Folders" data-testid="matter-folder-tree">
        <TreeRow
          label="All documents"
          icon="inventory_2"
          count={total}
          active={folder === null}
          depth={0}
          onClick={() => open(null)}
          testId="folder-all"
        />
        <div className="mt-1">
          {(root.data?.folders ?? []).map((f) => (
            <FolderNode key={f.path} matterId={matterId} folder={f} depth={0} openPath={folder} onOpen={open} />
          ))}
          {root.data && root.data.folders.length === 0 && (
            <p className="px-3 py-2 text-xs text-muted-foreground">No folders on this matter.</p>
          )}
        </div>
      </nav>

      <section className="min-w-0" aria-label="Folder contents">
        <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-2.5">
          <Crumbs folder={folder} onOpen={open} />
          <label className="ml-auto flex h-8 w-full max-w-[16rem] items-center gap-2 rounded-md border border-border bg-background px-2.5 text-sm focus-within:border-wine/50">
            <Icon name="filter_list" className="text-muted-foreground" style={{ fontSize: 16 }} />
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter by name"
              aria-label="Filter documents by name"
              className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
              data-testid="matter-browser-filter"
            />
          </label>
        </div>

        {here.isPending ? (
          <SkeletonRows />
        ) : here.isError ? (
          <p className="p-6 text-sm text-destructive">The folder could not be read. Try again in a moment.</p>
        ) : (
          <Contents
            folders={folder !== null && !filter.trim() ? here.data.folders : []}
            items={here.data.documents}
            showFolder={folder === null}
            onOpenFolder={open}
            filtered={!!filter.trim()}
          />
        )}
      </section>
    </div>
  );
}

function FolderNode({
  matterId,
  folder,
  depth,
  openPath,
  onOpen,
}: {
  matterId: string;
  folder: WorkspaceFolder;
  depth: number;
  openPath: string | null;
  onOpen: (path: string) => void;
}) {
  const inside = openPath !== null && (openPath === folder.path || openPath.startsWith(folder.path + "/"));
  const [expanded, setExpanded] = useState(inside);
  // Children are read only when the folder is opened in the tree.
  const kids = useWorkspaceItems("matter", matterId, { folder: folder.path, enabled: expanded || inside });
  const children = kids.data?.folders ?? [];
  const show = expanded || inside;
  return (
    <div>
      <TreeRow
        label={folder.name}
        icon={folder.document_count > 0 ? "folder" : "folder_open"}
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
      />
      {show &&
        children.map((c) => (
          <FolderNode key={c.path} matterId={matterId} folder={c} depth={depth + 1} openPath={openPath} onOpen={onOpen} />
        ))}
    </div>
  );
}

function TreeRow({
  label,
  icon,
  filled,
  count,
  active,
  depth,
  expandable,
  expanded,
  onToggle,
  onClick,
  testId,
}: {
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
}) {
  return (
    <div
      className={cn(
        "group flex items-center rounded-md pr-2 text-sm transition-colors",
        active ? "bg-wine-soft text-wine" : "text-foreground hover:bg-secondary",
      )}
      style={{ paddingLeft: 4 + depth * 14 }}
    >
      {onToggle ? (
        <button
          type="button"
          onClick={onToggle}
          aria-label={expanded ? `Collapse ${label}` : `Expand ${label}`}
          className={cn("flex h-7 w-5 shrink-0 items-center justify-center text-muted-foreground", !expandable && "invisible")}
        >
          <Icon name={expanded ? "expand_more" : "chevron_right"} style={{ fontSize: 16 }} />
        </button>
      ) : (
        <span className="w-5 shrink-0" />
      )}
      <button
        type="button"
        onClick={onClick}
        aria-current={active ? "true" : undefined}
        data-testid={testId}
        className="flex min-w-0 flex-1 items-center gap-2 py-1.5 text-left"
      >
        <Icon
          name={icon}
          className={cn("shrink-0", filled ? "text-[hsl(38_70%_45%)]" : "text-muted-foreground")}
          style={{ fontSize: 18, fontVariationSettings: filled ? "'FILL' 1" : undefined }}
        />
        <span className="truncate">{label}</span>
        {count != null && count > 0 && <span className="ml-auto pl-2 text-xs tabular-nums text-muted-foreground">{count}</span>}
      </button>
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
            <button type="button" onClick={() => onOpen(path)} className={cn("truncate hover:underline", last ? "font-medium text-ink" : "text-muted-foreground")}>
              {name}
            </button>
          </li>
        );
      })}
    </ol>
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
  folders,
  items,
  showFolder,
  onOpenFolder,
  filtered,
}: {
  folders: WorkspaceFolder[];
  items: WorkspaceItem[];
  showFolder: boolean;
  onOpenFolder: (path: string) => void;
  filtered: boolean;
}) {
  const navigate = useNavigate();
  if (folders.length === 0 && items.length === 0) {
    return (
      <div className="p-6">
        <EmptyState
          icon={filtered ? "search_off" : "folder_open"}
          title={filtered ? "Nothing here matches" : "This folder is empty"}
          description={filtered ? "Try fewer letters, or look in All documents." : "Add documents to the matter, or file one here from its page."}
        />
      </div>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed text-sm" data-testid="matter-documents">
        <thead>
          <tr className="border-b border-border text-left text-[11px] uppercase tracking-[0.08em] text-muted-foreground">
            <th className="w-24 px-4 py-2 font-medium" title="Document number and version">No.</th>
            <th className="px-2 py-2 font-medium">Name</th>
            {showFolder && <th className="hidden w-40 px-2 py-2 font-medium lg:table-cell">Folder</th>}
            <th className="w-40 px-2 py-2 font-medium">Type</th>
            <th className={cn("w-32 px-2 py-2 font-medium", showFolder && "hidden 2xl:table-cell")}>Author</th>
            <th className="w-28 px-4 py-2 text-right font-medium">Modified</th>
          </tr>
        </thead>
        <tbody>
          {folders.map((f) => (
            <tr key={f.path} className="cursor-pointer border-b border-border/60 hover:bg-secondary/60" onClick={() => onOpenFolder(f.path)} data-testid="matter-browser-folder">
              <td className="px-4 py-2" />
              <td className="px-2 py-2" colSpan={showFolder ? 5 : 4}>
                <span className="flex items-center gap-2">
                  <Icon
                    name="folder"
                    className={f.document_count > 0 ? "text-[hsl(38_70%_45%)]" : "text-muted-foreground"}
                    style={{ fontSize: 18, fontVariationSettings: f.document_count > 0 ? "'FILL' 1" : undefined }}
                  />
                  <span className="font-medium">{f.name}</span>
                  <span className="text-xs text-muted-foreground">{f.document_count} {f.document_count === 1 ? "document" : "documents"}</span>
                </span>
              </td>
            </tr>
          ))}
          {items.map((it) =>
            isDoc(it) ? (
              <tr
                key={`${it.document_id}-${it.link_id ?? "home"}`}
                className="cursor-pointer border-b border-border/60 transition-colors hover:bg-secondary/60"
                onClick={() => navigate(`/documents/${encodeURIComponent(it.document_id)}`)}
                data-testid="matter-browser-row"
              >
                <td className="whitespace-nowrap px-4 py-2 font-mono-id text-xs text-muted-foreground">
                  {it.doc_number != null ? `${it.doc_number}${it.version_number != null ? `.${it.version_number}` : ""}` : "—"}
                </td>
                <td className="px-2 py-2">
                  <span className="flex min-w-0 items-center gap-2">
                    <Icon name={fileIcon(it)} className="shrink-0 text-muted-foreground" style={{ fontSize: 17 }} />
                    <Link
                      to={`/documents/${encodeURIComponent(it.document_id)}`}
                      onClick={(e) => e.stopPropagation()}
                      className="truncate text-foreground hover:text-wine hover:underline"
                      title={it.title}
                    >
                      {it.title}
                    </Link>
                    {it.checked_out_by && (
                      <span
                        className={cn("inline-flex shrink-0 items-center gap-0.5 rounded px-1 text-[11px]", it.checkout_overdue ? "bg-destructive/10 text-destructive" : "bg-wine-soft text-wine")}
                        title={`Checked out by ${it.checked_out_by_name ?? "someone"}${it.checkout_overdue ? " (overdue)" : ""}`}
                        data-testid="matter-browser-lock"
                      >
                        <Icon name="lock" style={{ fontSize: 13, fontVariationSettings: "'FILL' 1" }} />
                        {(it.checked_out_by_name ?? "").split(" ")[0]}
                      </span>
                    )}
                    {it.placement === "link" && (
                      <span className="shrink-0 text-[11px] text-muted-foreground" title="Also filed here; it lives in another folder or matter">
                        also filed
                      </span>
                    )}
                  </span>
                </td>
                {showFolder && <td className="hidden truncate px-2 py-2 text-muted-foreground lg:table-cell">{it.folder ? it.folder.split("/").join(" / ") : "—"}</td>}
                <td className="truncate px-2 py-2 text-muted-foreground" title={it.document_type ?? undefined}>{it.document_type ?? "—"}</td>
                <td className={cn("truncate px-2 py-2 text-muted-foreground", showFolder && "hidden 2xl:table-cell")}>{it.author_name ?? "—"}</td>
                <td className="whitespace-nowrap px-4 py-2 text-right tabular-nums text-muted-foreground">{formatDate(it.updated_at ?? it.doc_date)}</td>
              </tr>
            ) : (
              <tr key={`restricted-${it.link_id}`} className="border-b border-border/60 text-muted-foreground">
                <td className="px-4 py-2">—</td>
                <td className="px-2 py-2" colSpan={showFolder ? 5 : 4}>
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

function SkeletonRows() {
  return (
    <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading the folder">
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="h-8 animate-pulse rounded bg-secondary/70" style={{ width: `${92 - i * 6}%` }} />
      ))}
    </div>
  );
}
