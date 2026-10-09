import { useState, type DragEvent, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import {
  copyDocument,
  createFolder,
  deleteFolder,
  linkDocument,
  moveHome,
  placeInFolder,
  renameDocument,
  renameFolder,
  unlinkDocument,
  useWorkspaceItems,
  type WorkspaceDocument,
  type WorkspaceFolder,
  type WorkspaceItem,
  type WorkspaceKind,
} from "@/api/workspaces";
import { copyContentFrom } from "@/api/editor";
import { downloadDocument } from "@/api/resources";
import { useConfirm } from "@/components/common/Confirm";
import { Icon } from "@/components/common/primitives";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { useWorkspaceUpload } from "./useWorkspaceUpload";
import { NewFromTemplateDialog, PromptDialog, TagsDialog, TargetDialog, type TargetChoice } from "./dialogs";

export type OpenRequest = { documentId: string; title: string; preview?: boolean; toSide?: boolean; params?: string; write?: boolean };

type Ctx = {
  kind: WorkspaceKind;
  id: string;
  canEdit: boolean;
  activeDocumentId: string | null;
  onOpen: (r: OpenRequest) => void;
  onUpload: (folder: string, files?: File[]) => void;
  ask: (a: Ask) => void;
  removeFolder: (path: string) => void;
  unlink: (doc: WorkspaceDocument) => void;
  /** A document dragged onto a folder (or the top level): file it there, or — from another workspace — add it there. */
  moveDoc: (source: DragSource, folder: string) => void;
  /** A document dragged onto another document: replace the target's content with it (after a confirmation). */
  replaceFrom: (source: { documentId: string; title: string }, target: WorkspaceDocument) => void;
  /** Make this workspace the document's home, so everyone here can open it. */
  bringHere: (doc: WorkspaceDocument) => void;
};

const DOC_DRAG = "application/x-precentis-explorer-doc";
type DragSource = { documentId: string; title: string; kind: WorkspaceKind; id: string };

type Ask =
  | { type: "new-folder"; parent: string }
  | { type: "rename-folder"; path: string }
  | { type: "move"; doc: WorkspaceDocument }
  | { type: "rename"; doc: WorkspaceDocument }
  | { type: "link" | "copy" | "file"; doc: WorkspaceDocument }
  | { type: "tags"; doc: WorkspaceDocument };

export function iconFor(doc: { mime_type?: string | null; title?: string }): string {
  const t = (doc.mime_type ?? "") + (doc.title ?? "").toLowerCase();
  if (t.includes("pdf")) return "picture_as_pdf";
  if (t.includes("word") || t.includes(".docx")) return "article";
  if (t.includes("sheet") || t.includes(".xlsx") || t.includes(".csv")) return "table_chart";
  return "description";
}

/**
 * The explorer: the workspace being worked in, then — as collapsible sections — the person's library and the firm's
 * templates, so documents can be opened, filed and dragged between workspaces without leaving the workbench.
 */
export function Explorer(props: {
  kind: WorkspaceKind;
  id: string;
  label: string;
  canEdit: boolean;
  activeDocumentId: string | null;
  onOpen: (r: OpenRequest) => void;
  onUpload: (folder: string, files?: File[]) => void;
  /** A document just made from a template: hand it to the Assistant to fill in. */
  onFill?: (doc: { document_id: string; title: string }) => void;
}) {
  const others = ([
    ["library", "me", "My library"],
    ["firm", "templates", "Firm templates"],
  ] as const).filter(([k]) => k !== props.kind);
  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="workbench-explorer">
      <ExplorerRoot {...props} />
      <div className="max-h-[45%] shrink-0 overflow-y-auto border-t border-border" data-testid="explorer-sections">
        {others.map(([k, i, l]) => (
          <SectionRoot key={k} kind={k} id={i} label={l} activeDocumentId={props.activeDocumentId} onOpen={props.onOpen} />
        ))}
      </div>
    </div>
  );
}

/** A secondary root (library, templates): collapsed until opened, with its own uploads. */
function SectionRoot({ kind, id, label, activeDocumentId, onOpen }: {
  kind: WorkspaceKind; id: string; label: string; activeDocumentId: string | null; onOpen: (r: OpenRequest) => void;
}) {
  const root = useWorkspaceItems(kind, id, { folder: "" });
  const uploader = useWorkspaceUpload(kind, id, undefined, `workspace-upload-input-${kind}`);
  const canEdit = root.data ? root.data.my_level !== "read" : false;
  return (
    <>
      <ExplorerRoot kind={kind} id={id} label={label} canEdit={canEdit} activeDocumentId={activeDocumentId} onOpen={onOpen}
        onUpload={(folder, files) => (files ? void uploader.upload(files, folder) : uploader.pick(folder))} section />
      {uploader.element}
    </>
  );
}

/** One workspace's folders and documents (home and linked), with the actions a workbench needs. */
function ExplorerRoot({
  kind,
  id,
  label,
  canEdit,
  activeDocumentId,
  onOpen,
  onUpload,
  onFill,
  section = false,
}: {
  kind: WorkspaceKind;
  id: string;
  label: string;
  canEdit: boolean;
  activeDocumentId: string | null;
  onOpen: (r: OpenRequest) => void;
  onUpload: (folder: string, files?: File[]) => void;
  onFill?: (doc: { document_id: string; title: string }) => void;
  /** A collapsible section under the main root. */
  section?: boolean;
}) {
  const [expanded, setExpanded] = useState(!section);
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const confirm = useConfirm();
  const [asking, setAsking] = useState<Ask | null>(null);
  const [fromTemplate, setFromTemplate] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("workspace") || q.queryKey.includes("document-places") });
  const guarded = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await refresh();
    } catch (err) {
      toast(firmError(err));
    }
  };
  const removeFolder = (path: string) =>
    void guarded(async () => {
      if (await confirm({ title: `Delete folder “${path}”?`, description: "Only empty folders can be deleted.", confirmLabel: "Delete folder", destructive: true }))
        await deleteFolder(kind, id, path);
    });
  const unlink = (doc: WorkspaceDocument) =>
    void guarded(async () => {
      if (await confirm({ title: `Remove “${doc.title}” from this workspace?`, description: `The document is not deleted: it stays in ${doc.home_label ?? "the place it lives"}.`, confirmLabel: "Remove" }))
        await unlinkDocument(doc.document_id, kind, id);
    });
  const bringHere = (doc: WorkspaceDocument) =>
    void guarded(async () => {
      const ok = await confirm({
        title: `Move “${doc.title}” into ${label}?`,
        description: `It leaves ${doc.home_label ?? "where it lives"} and takes this workspace's access, so everyone here can open it. It stays one document with its history.`,
        confirmLabel: "Move here",
      });
      if (!ok) return;
      await moveHome(doc.document_id, { kind, id, folder: doc.folder });
      toast(`“${doc.title}” now lives in ${label}`);
    });
  const moveDoc = (source: DragSource, folder: string) =>
    void guarded(async () => {
      if (source.kind === kind && source.id === id) {
        await placeInFolder(source.documentId, { kind, id, folder });
        toast(folder ? `Moved to ${folder}` : "Moved to the top level");
      } else {
        // From another workspace: not a move — the document is added here and stays one document in both places.
        await linkDocument(source.documentId, { kind, id, folder });
        toast(`“${source.title}” added to ${label}${folder ? ` / ${folder}` : ""} — the same document in both places`);
      }
    });
  const replaceFrom = (source: { documentId: string; title: string }, target: WorkspaceDocument) =>
    void guarded(async () => {
      const ok = await confirm({
        title: `Replace the content of “${target.title}”?`,
        description:
          `“${target.title}” gets a new version with the content of “${source.title}”. ` +
          `“${source.title}” is not changed and keeps its own history; the earlier versions of “${target.title}” stay in its history and can be restored.`,
        confirmLabel: "Replace content",
      });
      if (!ok) return;
      const out = await copyContentFrom(target.document_id, { source_document_id: source.documentId });
      toast(`“${target.title}” is now version ${out.version_number}, with the content of “${source.title}”`);
    });
  const ctx: Ctx = { kind, id, canEdit, activeDocumentId, onOpen, onUpload, ask: setAsking, removeFolder, unlink, moveDoc, replaceFrom, bringHere };
  const close = () => setAsking(null);

  const docAsk = asking && "doc" in asking ? asking : null;

  return (
    <div className={section ? "" : "flex min-h-0 flex-1 flex-col"} data-testid={section ? `explorer-root-${kind}` : "explorer-primary"}>
      <div className={cn("flex items-center gap-1 px-3 py-2", !section && "border-b border-border", section && "hover:bg-secondary/50")}>
        {section ? (
          <button type="button" className="flex min-w-0 flex-1 items-center gap-1 text-left" aria-expanded={expanded}
            onClick={() => setExpanded((e) => !e)} data-testid={`explorer-section-${kind}`}>
            <Icon name={expanded ? "expand_more" : "chevron_right"} className="text-muted-foreground" style={{ fontSize: 16 }} />
            <Icon name={kind === "firm" ? "library_books" : "person_book"} className="text-muted-foreground" style={{ fontSize: 15 }} />
            <span className="min-w-0 flex-1 truncate text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</span>
          </button>
        ) : (
          // The page header already names the workspace (UX audit WB-8).
          <div className="min-w-0 flex-1 truncate text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
            Files
          </div>
        )}
        {(!section || expanded) && canEdit && (
          // One labelled "New" menu instead of three bare icons (UX audit UP-7).
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button type="button" className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-xs font-medium text-muted-foreground hover:bg-secondary hover:text-foreground"
                aria-label={section ? `Add to ${label}` : undefined} title="Upload files, new folder or from a template"
                data-testid={section ? `explorer-new-${kind}` : "explorer-new"}>
                <Icon name="add" style={{ fontSize: 16 }} /> {section ? "" : "New"}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => onUpload("")} data-testid="explorer-upload">
                <Icon name="upload_file" style={{ fontSize: 16 }} /> Upload files…
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setAsking({ type: "new-folder", parent: "" })} data-testid="explorer-new-folder">
                <Icon name="create_new_folder" style={{ fontSize: 16 }} /> New folder…
              </DropdownMenuItem>
              {kind !== "firm" && (
                <DropdownMenuItem onSelect={() => setFromTemplate(true)} data-testid="explorer-from-template">
                  <Icon name="note_add" style={{ fontSize: 16 }} /> New from a firm template…
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {expanded && <div
        className={section ? "py-1" : "min-h-0 flex-1 overflow-y-auto py-1"}
        role="region"
        aria-label={`${label} files`}
        onDragOver={(e) => { if (canEdit && e.dataTransfer.types.includes(DOC_DRAG)) e.preventDefault(); }}
        onDrop={(e) => {
          const raw = e.dataTransfer.getData(DOC_DRAG);
          if (!canEdit || !raw) return;
          e.preventDefault();
          moveDoc(JSON.parse(raw) as DragSource, "");
        }}
      >
        <FolderContents ctx={ctx} folder="" depth={0} />
      </div>}

      <NewFromTemplateDialog kind={kind} id={id} open={fromTemplate} onOpenChange={setFromTemplate} canFill={!!onFill}
        onCreated={(d, fill) => {
          void refresh();
          toast("Created from the template — it is your own copy");
          onOpen({ documentId: d.document_id, title: d.title });
          if (fill) onFill?.(d);
        }} />
      <PromptDialog
        open={asking?.type === "new-folder"}
        onOpenChange={(o) => !o && close()}
        title="New folder"
        label="Folder name"
        hint={asking?.type === "new-folder" && asking.parent ? `Inside ${asking.parent}` : undefined}
        confirm="Create folder"
        onConfirm={async (name) => {
          const parent = asking?.type === "new-folder" ? asking.parent : "";
          await createFolder(kind, id, parent ? `${parent}/${name}` : name);
          await refresh();
        }}
      />
      <PromptDialog
        open={asking?.type === "rename-folder"}
        onOpenChange={(o) => !o && close()}
        title="Rename or move folder"
        label="Folder path"
        hint="Use / to move it inside another folder. Everything in it moves too."
        initial={asking?.type === "rename-folder" ? asking.path : ""}
        confirm="Save"
        onConfirm={async (path) => {
          if (asking?.type !== "rename-folder") return;
          await renameFolder(kind, id, asking.path, path);
          await refresh();
        }}
      />
      <PromptDialog
        open={asking?.type === "rename"}
        onOpenChange={(o) => !o && close()}
        title="Rename document"
        label="Name"
        hint="It is renamed everywhere it shows."
        initial={docAsk?.doc.title ?? ""}
        confirm="Rename"
        onConfirm={async (title) => {
          if (!docAsk) return;
          await renameDocument(docAsk.doc.document_id, title);
          await refresh();
          await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("document") });
        }}
      />
      <PromptDialog
        open={asking?.type === "move"}
        onOpenChange={(o) => !o && close()}
        title="Move to folder"
        label="Folder"
        hint="Leave empty for the top level of this workspace."
        initial={docAsk?.doc.folder ?? ""}
        confirm="Move"
        onConfirm={async (folder) => {
          if (!docAsk) return;
          await placeInFolder(docAsk.doc.document_id, { kind, id, folder });
          await refresh();
        }}
      />
      <TargetDialog
        open={asking?.type === "link"}
        onOpenChange={(o) => !o && close()}
        title="Add to another workspace"
        description="The document is not copied: it shows in both places and stays one document with one history. People there see it only if they can already read it."
        confirm="Add"
        kinds={["project", "matter", "library"]}
        exclude={{ kind, id }}
        onConfirm={async (t: TargetChoice) => {
          if (!docAsk) return;
          await linkDocument(docAsk.doc.document_id, t);
          await refresh();
          toast("Added — it is the same document in both places");
        }}
      />
      <TargetDialog
        open={asking?.type === "copy"}
        onOpenChange={(o) => !o && close()}
        title="Make a copy"
        description="A separate document with its own history, starting from the current version. Use this for a draft that should go its own way."
        confirm="Make copy"
        kinds={["library", "project", "matter"]}
        askTitle
        defaultTitle={docAsk ? `${docAsk.doc.title}` : ""}
        onConfirm={async (t: TargetChoice) => {
          if (!docAsk) return;
          const made = await copyDocument(docAsk.doc.document_id, t);
          await refresh();
          toast("Copy made");
          if (t.kind === kind && t.id === id) onOpen({ documentId: made.document_id, title: made.title });
        }}
      />
      <TargetDialog
        open={asking?.type === "file"}
        onOpenChange={(o) => !o && close()}
        title={docAsk?.doc.home_kind === "library" ? "Move to a matter or project" : "File into a matter"}
        description="The matter becomes the document's home and its access rules apply from now on. It stays visible here as a link."
        confirm="File"
        kinds={docAsk?.doc.home_kind === "library" ? ["matter", "project"] : ["matter"]}
        onConfirm={async (t: TargetChoice) => {
          if (!docAsk) return;
          await moveHome(docAsk.doc.document_id, t);
          await refresh();
          toast(t.kind === "matter" ? "Filed into the matter" : "Moved");
        }}
      />
      {docAsk?.type === "tags" && (
        <TagsDialog documentId={docAsk.doc.document_id} open onOpenChange={(o) => !o && close()} onChanged={() => void refresh()} />
      )}
    </div>
  );
}

function FolderContents({ ctx, folder, depth }: { ctx: Ctx; folder: string; depth: number }) {
  const items = useWorkspaceItems(ctx.kind, ctx.id, { folder });
  if (items.isPending) return <div className="px-3 py-1 text-xs text-muted-foreground" style={{ paddingLeft: 12 + depth * 14 }}>Loading…</div>;
  if (items.isError) return <div className="px-3 py-1 text-xs text-destructive" style={{ paddingLeft: 12 + depth * 14 }}>Could not load this folder</div>;
  const data = items.data;
  if (depth === 0 && data.folders.length === 0 && data.documents.length === 0) {
    return (
      <div
        className="mx-3 my-3 rounded-md border border-dashed border-border px-3 py-6 text-center text-xs text-muted-foreground"
        onDragOver={(e) => ctx.canEdit && e.preventDefault()}
        onDrop={(e) => dropFiles(e, ctx, "")}
      >
        {ctx.canEdit
          ? "Nothing here yet. Use New above, or drop files here."
          : ctx.kind === "firm"
            ? "No templates yet. The firm's knowledge team publishes them here."
            : "Nothing here yet."}
      </div>
    );
  }
  return (
    <div>
      {data.folders.map((f) => <FolderNode key={f.path} ctx={ctx} folder={f} depth={depth} />)}
      {data.documents.map((d, i) => <DocumentNode key={d.restricted ? `r${d.link_id}` : d.document_id + i} ctx={ctx} item={d} depth={depth} />)}
    </div>
  );
}

function dropFiles(e: DragEvent, ctx: Ctx, folder: string) {
  if (!ctx.canEdit || !e.dataTransfer.files.length) return;
  e.preventDefault();
  e.stopPropagation();
  ctx.onUpload(folder, Array.from(e.dataTransfer.files));
}

function FolderNode({ ctx, folder, depth }: { ctx: Ctx; folder: WorkspaceFolder; depth: number }) {
  const [open, setOpen] = useState(false);
  const [over, setOver] = useState(false);
  return (
    <div>
      <div
        className={cn("group flex items-center gap-1 py-[3px] pr-2 text-[13px] hover:bg-secondary/70", over && "bg-wine-soft")}
        style={{ paddingLeft: 8 + depth * 14 }}
        onDragOver={(e) => {
          if (ctx.canEdit && (e.dataTransfer.types.includes("Files") || e.dataTransfer.types.includes(DOC_DRAG))) {
            e.preventDefault();
            setOver(true);
          }
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          setOver(false);
          const raw = e.dataTransfer.getData(DOC_DRAG);
          if (ctx.canEdit && raw) {
            e.preventDefault();
            e.stopPropagation();
            ctx.moveDoc(JSON.parse(raw) as DragSource, folder.path);
            return;
          }
          dropFiles(e, ctx, folder.path);
        }}
        data-testid="explorer-folder"
      >
        <button type="button" className="flex min-w-0 flex-1 items-center gap-1 text-left" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          <Icon name={open ? "expand_more" : "chevron_right"} className="text-muted-foreground" style={{ fontSize: 16 }} />
          <Icon name={open ? "folder_open" : "folder"} className="text-muted-foreground" style={{ fontSize: 16 }} />
          <span className="truncate">{folder.name}</span>
          <span className="ml-1 font-mono-id text-[11px] text-muted-foreground">{folder.document_count || ""}</span>
        </button>
        {ctx.canEdit && (
          <RowMenu label={`Folder ${folder.name} actions`}>
            <DropdownMenuItem onSelect={() => ctx.onUpload(folder.path)}>
              <Icon name="upload_file" style={{ fontSize: 16 }} /> Upload here
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => ctx.ask({ type: "new-folder", parent: folder.path })}>
              <Icon name="create_new_folder" style={{ fontSize: 16 }} /> New folder inside
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => ctx.ask({ type: "rename-folder", path: folder.path })}>
              <Icon name="drive_file_rename_outline" style={{ fontSize: 16 }} /> Rename or move
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => ctx.removeFolder(folder.path)} className="text-destructive">
              <Icon name="delete" style={{ fontSize: 16 }} /> Delete folder
            </DropdownMenuItem>
          </RowMenu>
        )}
      </div>
      {open && <FolderContents ctx={ctx} folder={folder.path} depth={depth + 1} />}
    </div>
  );
}

function DocumentNode({ ctx, item, depth }: { ctx: Ctx; item: WorkspaceItem; depth: number }) {
  if (item.restricted) {
    return (
      <div
        className="flex items-center gap-1.5 py-[3px] pr-2 text-[13px] text-muted-foreground"
        style={{ paddingLeft: 26 + depth * 14 }}
        title={`A document you cannot open: it keeps the access of the place it lives. Ask ${item.added_by ?? "the person who added it"} to share it or move it here.`}
        data-testid="explorer-restricted"
      >
        <Icon name="lock" style={{ fontSize: 15 }} />
        <span className="truncate italic">No access{item.added_by ? ` — added by ${item.added_by}` : ""}</span>
      </div>
    );
  }
  return <DocumentRow ctx={ctx} doc={item} depth={depth} />;
}

function DocumentRow({ ctx, doc, depth }: { ctx: Ctx; doc: WorkspaceDocument; depth: number }) {
  const active = ctx.activeDocumentId === doc.document_id;
  const open = (e: ReactMouseEvent, preview: boolean) =>
    ctx.onOpen({ documentId: doc.document_id, title: doc.title, preview, toSide: e.altKey || e.metaKey || e.ctrlKey });
  const canFile = ctx.canEdit && doc.home_kind !== "matter" && doc.placement === "home";
  const [over, setOver] = useState(false);
  return (
    <div
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(DOC_DRAG, JSON.stringify({ documentId: doc.document_id, title: doc.title, kind: ctx.kind, id: ctx.id } satisfies DragSource));
        e.dataTransfer.setData("text/plain", doc.title);
        e.dataTransfer.effectAllowed = "copyMove";
      }}
      onDragOver={(e) => {
        if (ctx.canEdit && e.dataTransfer.types.includes(DOC_DRAG)) {
          e.preventDefault();
          e.stopPropagation();
          setOver(true);
        }
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        setOver(false);
        const raw = e.dataTransfer.getData(DOC_DRAG);
        if (!ctx.canEdit || !raw) return;
        e.preventDefault();
        e.stopPropagation();
        const source = JSON.parse(raw) as DragSource;
        if (source.documentId !== doc.document_id) ctx.replaceFrom(source, doc);
      }}
      className={cn(
        "group flex items-center gap-1.5 py-[3px] pr-2 text-[13px]",
        active ? "bg-wine-soft text-wine" : "hover:bg-secondary/70",
        over && "outline outline-1 -outline-offset-1 outline-wine",
      )}
      style={{ paddingLeft: 26 + depth * 14 }}
      data-testid="explorer-document"
      data-document-id={doc.document_id}
    >
      <button
        type="button"
        className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        aria-current={active ? "true" : undefined}
        onClick={(e) => open(e, true)}
        onDoubleClick={(e) => open(e, false)}
        title={`${doc.title}${doc.placement === "link" ? ` — lives in ${doc.home_label ?? "another workspace"}; its access applies here` : ""}`}
      >
        <Icon name={iconFor(doc)} className={active ? "text-wine" : "text-muted-foreground"} style={{ fontSize: 15 }} />
        <span className="truncate">{doc.title}</span>
        {doc.placement === "link" && (
          <span className="flex max-w-[110px] shrink-0 items-center gap-0.5 truncate rounded bg-secondary px-1 text-[10.5px] text-muted-foreground" data-testid="explorer-home-tag">
            <Icon name="link" aria-hidden style={{ fontSize: 11 }} />
            <span className="truncate">{doc.home_label ?? "Linked"}</span>
          </span>
        )}
        {doc.private && <Icon name="lock" aria-label="Private" className="shrink-0 text-muted-foreground" style={{ fontSize: 13 }} />}
        {(doc.hidden_from?.length ?? 0) > 0 && (
          <span
            className="flex shrink-0 items-center text-warning-ink"
            title={`${doc.hidden_from!.join(", ")} can't open this: it keeps the access of ${doc.home_label ?? "where it lives"}.`}
            aria-label={`${doc.hidden_from!.length} ${doc.hidden_from!.length === 1 ? "person" : "people"} here can't open this`}
            data-testid="explorer-hidden-from"
          >
            <Icon name="visibility_off" style={{ fontSize: 13 }} />
            <span className="ml-0.5 text-[10.5px]">{doc.hidden_from!.length}</span>
          </span>
        )}
        {doc.tags.user.length > 0 && <span className="truncate text-[11px] text-muted-foreground">#{doc.tags.user[0]}</span>}
      </button>
      <RowMenu label={`${doc.title} actions`}>
        <DropdownMenuItem onSelect={() => ctx.onOpen({ documentId: doc.document_id, title: doc.title })}>
          <Icon name="open_in_new" style={{ fontSize: 16 }} /> Open
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => ctx.onOpen({ documentId: doc.document_id, title: doc.title, toSide: true })}>
          <Icon name="vertical_split" style={{ fontSize: 16 }} /> Open to the side
        </DropdownMenuItem>
        {/word|docx/i.test((doc.mime_type ?? "") + doc.title) && (
          <DropdownMenuItem onSelect={() => ctx.onOpen({ documentId: doc.document_id, title: doc.title, write: true })} data-testid="explorer-edit-word">
            <Icon name="edit_document" style={{ fontSize: 16 }} /> Edit in the Word editor
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => void downloadDocument(doc.document_id)}>
          <Icon name="download" style={{ fontSize: 16 }} /> Download
        </DropdownMenuItem>
        {ctx.canEdit && (
          <DropdownMenuItem onSelect={() => ctx.ask({ type: "rename", doc })} data-testid="explorer-rename">
            <Icon name="drive_file_rename_outline" style={{ fontSize: 16 }} /> Rename…
          </DropdownMenuItem>
        )}
        {ctx.canEdit && doc.placement === "link" && doc.home_kind === "library" && ctx.kind !== "library" && (
          <DropdownMenuItem onSelect={() => ctx.bringHere(doc)} data-testid="explorer-bring-here">
            <Icon name="move_down" style={{ fontSize: 16 }} /> Move into this workspace
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => ctx.ask({ type: "link", doc })}>
          <Icon name="add_link" style={{ fontSize: 16 }} /> Add to another workspace…
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => ctx.ask({ type: "copy", doc })}>
          <Icon name="content_copy" style={{ fontSize: 16 }} /> Make a copy…
        </DropdownMenuItem>
        {canFile && (
          <DropdownMenuItem onSelect={() => ctx.ask({ type: "file", doc })}>
            <Icon name="gavel" style={{ fontSize: 16 }} /> {doc.home_kind === "library" ? "Move to matter or project…" : "File into a matter…"}
          </DropdownMenuItem>
        )}
        {ctx.canEdit && (
          <DropdownMenuItem onSelect={() => ctx.ask({ type: "move", doc })}>
            <Icon name="drive_file_move" style={{ fontSize: 16 }} /> Move to folder…
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => ctx.ask({ type: "tags", doc })}>
          <Icon name="sell" style={{ fontSize: 16 }} /> Tags…
        </DropdownMenuItem>
        {ctx.canEdit && doc.placement === "link" && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => ctx.unlink(doc)}>
              <Icon name="link_off" style={{ fontSize: 16 }} /> Remove from this workspace (not deleted)
            </DropdownMenuItem>
          </>
        )}
      </RowMenu>
    </div>
  );
}

function RowMenu({ label, children }: { label: string; children: ReactNode }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={label}
          className="rounded p-0.5 text-muted-foreground opacity-0 hover:bg-secondary hover:text-foreground focus-visible:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
        >
          <Icon name="more_horiz" style={{ fontSize: 16 }} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">{children}</DropdownMenuContent>
    </DropdownMenu>
  );
}
