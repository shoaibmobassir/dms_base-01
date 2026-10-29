import { useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { archiveDocument, firmError, restoreDocument } from "@/api/firm";
import { downloadDocument } from "@/api/resources";
import {
  addTag,
  copyDocument,
  createFolder,
  deleteFolder,
  displayTitle,
  linkDocument,
  moveHome,
  placeInFolder,
  renameDocument,
  renameFolder,
  unlinkDocument,
  useWorkspaceItems,
  type WorkspaceDocument,
  type WorkspaceKind,
} from "@/api/workspaces";
import { useConfirm } from "@/components/common/Confirm";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenuItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu";
import { useApp } from "@/context/AppContext";
import { FolderPicker } from "./FolderPicker";
import { LibraryShareDialog, NewFromTemplateDialog, PromptDialog, TagsDialog, TargetDialog, type TargetChoice } from "./dialogs";

/**
 * What can be done to the documents and folders of one container (matter, project, library, firm templates), with
 * the dialogs those actions need. The workbench explorer and the container browser share it, so both offer the
 * same actions under the same names.
 */

export type DocAsk =
  | { type: "new-folder"; parent: string }
  | { type: "rename-folder"; path: string }
  | { type: "move"; docs: WorkspaceDocument[] }
  | { type: "link" | "copy" | "file"; doc: WorkspaceDocument }
  | { type: "link-many"; docs: WorkspaceDocument[] }
  | { type: "tags"; doc: WorkspaceDocument }
  | { type: "tag-many"; docs: WorkspaceDocument[] }
  | { type: "rename"; doc: WorkspaceDocument }
  | { type: "share"; doc: WorkspaceDocument };

/** A document dragged from one place onto a folder of another (or the same) container. */
export type DragSource = { documentId: string; title: string; kind: WorkspaceKind; id: string };

export type ContainerActions = {
  canEdit: boolean;
  /** Moving a document to the trash needs manage rights where it lives. */
  canManage: boolean;
  /** May add documents to the firm's templates (km.publish). */
  canCurate: boolean;
  ask: (a: DocAsk) => void;
  /** Copy a firm template in (into the open folder, if given). */
  fromTemplate: (folder?: string) => void;
  /** Copy one of your own library documents in: the matter gets its own copy; your draft stays yours. */
  fromLibrary: (folder?: string) => void;
  removeFolder: (path: string) => void;
  unlink: (doc: WorkspaceDocument) => void;
  trash: (docs: WorkspaceDocument[]) => void;
  moveDoc: (source: DragSource, folder: string) => void;
  copyToTemplates: (doc: WorkspaceDocument) => void;
  refresh: () => Promise<unknown>;
  /** The dialogs the actions open; render once beside the list. */
  dialogs: ReactNode;
};

export function useContainerActions({
  kind,
  id,
  label,
  canEdit,
  canManage,
  curate = true,
  onOpened,
  onFill,
  onSettled,
}: {
  kind: WorkspaceKind;
  id: string;
  label: string;
  canEdit: boolean;
  canManage: boolean;
  /** Ask whether the person may copy into the firm's templates (off for secondary lists). */
  curate?: boolean;
  /** A document was just made here (from a template, or a copy into this place). */
  onOpened?: (doc: { document_id: string; title: string }) => void;
  /** A document just made from a template: hand it to the Assistant to fill in. */
  onFill?: (doc: { document_id: string; title: string }) => void;
  /** After a bulk action: clear the selection. */
  onSettled?: () => void;
}): ContainerActions {
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const confirm = useConfirm();
  const [asking, setAsking] = useState<DocAsk | null>(null);
  const [copyIn, setCopyIn] = useState<{ source: "templates" | "library"; folder: string } | null>(null);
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
      if (!(await confirm({ title: `Delete folder “${path}”?`, description: "Only empty folders can be deleted.", confirmLabel: "Delete folder", destructive: true }))) return;
      await deleteFolder(kind, id, path);
      toast(`Folder “${path}” deleted`);
    });
  const unlink = (doc: WorkspaceDocument) =>
    void guarded(async () => {
      if (await confirm({ title: `Remove “${displayTitle(doc.title)}” from ${label}?`, description: "Only this place is removed. The document stays where it lives, with its history.", confirmLabel: "Remove from here" }))
        await unlinkDocument(doc.document_id, kind, id);
    });
  const trash = (docs: WorkspaceDocument[]) =>
    void guarded(async () => {
      const homes = docs.filter((d) => d.placement === "home");
      const links = docs.filter((d) => d.placement === "link");
      if (!homes.length && links.length === 1) return unlink(links[0]);
      const ok = await confirm({
        title: homes.length === 1 && !links.length ? `Move “${displayTitle(homes[0].title)}” to the trash?` : `Move ${homes.length} documents to the trash?`,
        description:
          `${homes.length === 1 ? "It leaves" : "They leave"} every place ${homes.length === 1 ? "it was" : "they were"} shown and every search, for everyone. You can undo this straight afterwards; an administrator can restore it later from Admin → Trash.` +
          (links.length ? ` ${links.length} ${links.length === 1 ? "document that lives elsewhere is" : "documents that live elsewhere are"} only removed from here.` : ""),
        confirmLabel: "Move to trash",
        destructive: true,
      });
      if (!ok) return;
      for (const d of homes) await archiveDocument(d.document_id, `Moved to trash from ${label}`);
      for (const d of links) await unlinkDocument(d.document_id, kind, id);
      onSettled?.();
      toast(homes.length === 1 ? `“${displayTitle(homes[0].title)}” moved to the trash` : `${homes.length} documents moved to the trash`, {
        action: {
          label: "Undo",
          onClick: () => void (async () => {
            try {
              for (const d of homes) await restoreDocument(d.document_id);
              for (const d of links) await linkDocument(d.document_id, { kind, id, folder: d.folder });
              await refresh();
              toast(homes.length === 1 ? `“${displayTitle(homes[0].title)}” is back` : `${homes.length} documents are back`);
            } catch (err) {
              toast(firmError(err));
            }
          })(),
        },
      });
    });
  const moveDoc = (source: DragSource, folder: string) =>
    void guarded(async () => {
      if (source.kind === kind && source.id === id) {
        await placeInFolder(source.documentId, { kind, id, folder });
        toast(`“${displayTitle(source.title)}” moved to ${folder || "the top level"}`);
      } else {
        // From another place: not a move. Ask, because the document will show here and keep its own access.
        const ok = await confirm({
          title: `Show “${displayTitle(source.title)}” in ${label} too?`,
          description: "It is not copied or moved: it stays one document with one history, and people here see it only if they can already read it where it lives.",
          confirmLabel: "Add here",
        });
        if (!ok) return;
        await linkDocument(source.documentId, { kind, id, folder });
        toast(`“${displayTitle(source.title)}” added to ${label}${folder ? ` / ${folder}` : ""}`);
      }
    });
  const firmRoot = useWorkspaceItems("firm", "templates", { folder: "", enabled: curate && kind !== "firm" });
  const canCurate = curate && kind !== "firm" && !!firmRoot.data && firmRoot.data.my_level !== "read";
  const copyToTemplates = (doc: WorkspaceDocument) =>
    void guarded(async () => {
      const ok = await confirm({
        title: `Copy “${displayTitle(doc.title)}” into the firm's templates?`,
        description: "Every member will be able to start new documents from the copy. Remove client names and confidential details from it first; the original is not changed.",
        confirmLabel: "Copy into templates",
      });
      if (!ok) return;
      await copyDocument(doc.document_id, { kind: "firm", id: "templates", folder: "" });
      toast(`“${displayTitle(doc.title)}” copied into Firm templates`);
    });

  const close = () => setAsking(null);
  const docAsk = asking && "doc" in asking ? asking : null;
  const manyAsk = asking && "docs" in asking ? asking : null;
  const dialogs = (
    <>
      <NewFromTemplateDialog kind={kind} id={id} open={!!copyIn} onOpenChange={(o) => !o && setCopyIn(null)} canFill={!!onFill}
        source={copyIn?.source ?? "templates"} initialFolder={copyIn?.folder ?? ""}
        onCreated={(d, fill) => {
          void refresh();
          toast(copyIn?.source === "library"
            ? `“${displayTitle(d.title)}” copied in from your library${copyIn.folder ? ` to ${copyIn.folder}` : ""}`
            : `“${displayTitle(d.title)}” made from the template: it is your own copy`);
          onOpened?.(d);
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
          await createFolder(kind, id, parent ? `${parent}/${name.replace(/\//g, "-")}` : name.replace(/\//g, "-"));
          await refresh();
          toast(`Folder “${name}” made${parent ? ` in ${parent}` : ""}`);
        }}
      />
      <RenameOrMoveFolder kind={kind} id={id} path={asking?.type === "rename-folder" ? asking.path : null} onClose={close} onDone={() => void refresh()} />
      <PromptDialog
        open={asking?.type === "rename"}
        onOpenChange={(o) => !o && close()}
        title="Rename document"
        label="Name"
        hint="Only the name changes; the file and its versions stay as they are."
        initial={asking?.type === "rename" ? displayTitle(asking.doc.title) : ""}
        confirm="Rename"
        onConfirm={async (typed) => {
          if (asking?.type !== "rename") return;
          // The list shows names without their file type: keep the type unless the person typed one.
          const ext = asking.doc.title.match(/\.(pdf|docx?|txt|md|xlsx?|rtf)$/i)?.[0] ?? "";
          const title = ext && !/\.[A-Za-z0-9]{2,4}$/.test(typed) ? `${typed}${ext}` : typed;
          await renameDocument(asking.doc.document_id, title);
          toast(`Renamed to “${displayTitle(title)}”`);
          await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(asking.doc.document_id) });
          await refresh();
        }}
      />
      <MoveDialog kind={kind} id={id} docs={asking?.type === "move" ? asking.docs : null} onClose={close}
        onDone={(n, folder, names) => { void refresh(); toast(`${n === 1 ? `“${names[0]}” moved` : `${n} documents moved`} to ${folder || "the top level"}`); onSettled?.(); }} />
      <TargetDialog
        open={asking?.type === "link" || asking?.type === "link-many"}
        onOpenChange={(o) => !o && close()}
        title={manyAsk && asking?.type === "link-many" ? `Add ${manyAsk.docs.length} documents to a matter or project` : `Add “${displayTitle(docAsk?.doc.title)}” to a matter or project`}
        description={
          <>
            Nothing is copied: it shows in both places and stays one document with one history.{" "}
            {(manyAsk?.docs ?? (docAsk ? [docAsk.doc] : [])).some((d) => d.home_kind === "library")
              ? "A file from your library is private to you, so people there will not be able to open it. To let them read it, use “Move to a matter or project…” instead."
              : "People there see it only if they can already read it where it lives."}
          </>
        }
        confirm="Add"
        kinds={["project", "matter", "library"]}
        exclude={{ kind, id }}
        onConfirm={async (t: TargetChoice) => {
          const docs = asking?.type === "link-many" ? asking.docs : docAsk ? [docAsk.doc] : [];
          for (const d of docs) await linkDocument(d.document_id, t);
          await refresh();
          onSettled?.();
          toast(docs.length === 1 ? `“${displayTitle(docs[0].title)}” added to ${t.label ?? "the place you chose"}: the same document in both places` : `${docs.length} documents added to ${t.label ?? "the place you chose"}`);
        }}
      />
      <TargetDialog
        open={asking?.type === "copy"}
        onOpenChange={(o) => !o && close()}
        title={kind === "firm" ? "Use this template" : "Make a copy"}
        description={kind === "firm"
          ? "A copy is made where you choose, as your own new document. The template itself never changes."
          : "A separate document with its own history, starting from the current version. Use this for a draft that should go its own way."}
        confirm={kind === "firm" ? "Make my copy" : "Make copy"}
        kinds={["library", "project", "matter"]}
        askTitle
        defaultTitle={docAsk ? (kind === "firm" ? displayTitle(docAsk.doc.title) : `${displayTitle(docAsk.doc.title)} (copy)`) : ""}
        onConfirm={async (t: TargetChoice) => {
          if (!docAsk) return;
          const made = await copyDocument(docAsk.doc.document_id, t);
          await refresh();
          toast(`“${displayTitle(made.title)}” made${t.label ? ` in ${t.label}` : ""}`, { action: { label: "Open", onClick: () => onOpened?.(made) } });
        }}
      />
      <TargetDialog
        open={asking?.type === "file"}
        onOpenChange={(o) => !o && close()}
        title={`${docAsk?.doc.home_kind === "library" ? "Move" : "File"} “${displayTitle(docAsk?.doc.title)}” ${docAsk?.doc.home_kind === "library" ? "to a matter or project" : "into a matter"}`}
        description="Where it is moved decides who can read it from now on. It also stays listed here, as a link."
        confirm="Move"
        kinds={docAsk?.doc.home_kind === "library" ? ["matter", "project"] : ["matter"]}
        onConfirm={async (t: TargetChoice) => {
          if (!docAsk) return;
          await moveHome(docAsk.doc.document_id, t);
          await refresh();
          toast(`“${displayTitle(docAsk.doc.title)}” ${t.kind === "matter" ? "filed into" : "moved to"} ${t.label ?? (t.kind === "matter" ? "the matter" : "the project")}`);
        }}
      />
      <PromptDialog
        open={asking?.type === "tag-many"}
        onOpenChange={(o) => !o && close()}
        title={manyAsk ? `Tag ${manyAsk.docs.length} documents` : "Tag"}
        label="Tag"
        confirm="Add tag"
        onConfirm={async (t) => {
          if (asking?.type !== "tag-many") return;
          let failed = 0;
          for (const d of asking.docs) await addTag(d.document_id, t).catch(() => { failed += 1; });
          await refresh();
          onSettled?.();
          toast(failed ? `Tagged ${asking.docs.length - failed}; ${failed} you cannot edit` : `Tagged ${asking.docs.length}`);
        }}
      />
      {docAsk?.type === "tags" && (
        <TagsDialog documentId={docAsk.doc.document_id} open onOpenChange={(o) => !o && close()} onChanged={() => void refresh()} />
      )}
      {docAsk?.type === "share" && (
        <LibraryShareDialog documentId={docAsk.doc.document_id} title={displayTitle(docAsk.doc.title)} open
          onOpenChange={(o) => { if (!o) { close(); void refresh(); } }} />
      )}
    </>
  );

  return {
    canEdit,
    canManage: canManage && canEdit,
    canCurate,
    ask: setAsking,
    fromTemplate: (folder = "") => setCopyIn({ source: "templates", folder }),
    fromLibrary: (folder = "") => setCopyIn({ source: "library", folder }),
    removeFolder,
    unlink,
    trash,
    moveDoc,
    copyToTemplates,
    refresh,
    dialogs,
  };
}

/**
 * The menu of one document, the same wherever it is listed. ``open`` opens it where the list lives (the document
 * page, or a workbench tab); ``openSide`` and ``openWord`` are offered only where they make sense.
 */
export function DocumentMenuItems({
  doc,
  kind,
  actions,
  open,
  openSide,
  openWord,
}: {
  doc: WorkspaceDocument;
  kind: WorkspaceKind;
  actions: ContainerActions;
  open: () => void;
  openSide?: () => void;
  openWord?: () => void;
}) {
  const { me } = useApp();
  const { canCurate, ask } = actions;
  // Someone else has it checked out: no rename, move, edit or trash until they check it in (the server refuses them).
  const heldByOther = !!doc.checked_out_by && doc.checked_out_by !== me?.member_id;
  const canEdit = actions.canEdit && !heldByOther;
  const canManage = actions.canManage && !heldByOther;
  const isHome = doc.placement === "home";
  const canFile = canEdit && doc.home_kind !== "matter" && isHome;
  const canShare = kind === "library" && doc.home_kind === "library" && isHome && canEdit;
  const isWord = /word|docx/i.test((doc.mime_type ?? "") + doc.title);
  const hint = (text: string) => <span className="block text-xs font-normal text-muted-foreground">{text}</span>;
  return (
    <>
      {kind === "firm" && (
        <>
          <DropdownMenuItem onSelect={() => ask({ type: "copy", doc })} data-testid="doc-action-use-template">
            <Icon name="note_add" style={{ fontSize: 16 }} />
            <span>Use this template…{hint("Makes your own copy in a matter, project or your library")}</span>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
        </>
      )}
      <DropdownMenuItem onSelect={open}>
        <Icon name="open_in_new" style={{ fontSize: 16 }} /> Open
      </DropdownMenuItem>
      {openSide && (
        <DropdownMenuItem onSelect={openSide}>
          <Icon name="vertical_split" style={{ fontSize: 16 }} /> Open to the side
        </DropdownMenuItem>
      )}
      {openWord && isWord && canEdit && (
        <DropdownMenuItem onSelect={openWord} data-testid="explorer-edit-word">
          <Icon name="edit_document" style={{ fontSize: 16 }} /> Edit in Word
        </DropdownMenuItem>
      )}
      <DropdownMenuItem onSelect={() => void downloadDocument(doc.document_id)}>
        <Icon name="download" style={{ fontSize: 16 }} /> Download
      </DropdownMenuItem>
      {canEdit && (
        <DropdownMenuItem onSelect={() => ask({ type: "rename", doc })} data-testid="explorer-rename">
          <Icon name="drive_file_rename_outline" style={{ fontSize: 16 }} /> Rename
        </DropdownMenuItem>
      )}
      {kind !== "firm" && <DropdownMenuSeparator />}
      {canShare && (
        <DropdownMenuItem onSelect={() => ask({ type: "share", doc })} data-testid="explorer-share">
          <Icon name="person_add" style={{ fontSize: 16 }} /> Share with people…
        </DropdownMenuItem>
      )}
      {kind !== "firm" && (
        <>
          <DropdownMenuItem onSelect={() => ask({ type: "link", doc })} data-testid="doc-action-add-to">
            <Icon name="add_link" style={{ fontSize: 16 }} />
            <span>Add to a matter or project…{hint("Shows it there too; it stays here")}</span>
          </DropdownMenuItem>
          {canFile && (
            <DropdownMenuItem onSelect={() => ask({ type: "file", doc })} data-testid="doc-action-move-home">
              <Icon name="gavel" style={{ fontSize: 16 }} />
              <span>{doc.home_kind === "library" ? "Move to a matter or project…" : "File into a matter…"}{hint("It lives there from now on, and its people can read it")}</span>
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => ask({ type: "copy", doc })}>
            <Icon name="content_copy" style={{ fontSize: 16 }} />
            <span>Make a copy…{hint("A separate document that goes its own way")}</span>
          </DropdownMenuItem>
        </>
      )}
      {canEdit && (
        <DropdownMenuItem onSelect={() => ask({ type: "move", docs: [doc] })}>
          <Icon name="drive_file_move" style={{ fontSize: 16 }} /> Move to folder…
        </DropdownMenuItem>
      )}
      {canEdit && (
        <DropdownMenuItem onSelect={() => ask({ type: "tags", doc })}>
          <Icon name="sell" style={{ fontSize: 16 }} /> Tags…
        </DropdownMenuItem>
      )}
      {canCurate && (
        <DropdownMenuItem onSelect={() => actions.copyToTemplates(doc)} data-testid="explorer-to-templates">
          <Icon name="library_add" style={{ fontSize: 16 }} /> Copy into firm templates…
        </DropdownMenuItem>
      )}
      {canEdit && (
        <>
          <DropdownMenuSeparator />
          {doc.placement === "link" ? (
            <DropdownMenuItem onSelect={() => actions.unlink(doc)}>
              <Icon name="link_off" style={{ fontSize: 16 }} /> Remove from here
            </DropdownMenuItem>
          ) : canManage && (
            <DropdownMenuItem onSelect={() => actions.trash([doc])} className="text-destructive" data-testid="explorer-archive">
              <Icon name="delete" style={{ fontSize: 16 }} /> Move to trash
            </DropdownMenuItem>
          )}
        </>
      )}
    </>
  );
}

/** Move one or more documents to a folder of this container, picked from its folder tree. */
function MoveDialog({ kind, id, docs, onClose, onDone }: {
  kind: WorkspaceKind; id: string; docs: WorkspaceDocument[] | null; onClose: () => void; onDone: (n: number, folder: string, names: string[]) => void;
}) {
  const [folder, setFolder] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (docs) {
      setFolder(docs.length === 1 ? docs[0].folder : "");
      setError(null);
    }
  }, [docs]);
  return (
    <Dialog open={!!docs} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="move-dialog">
        <DialogHeader>
          <DialogTitle>{docs && docs.length > 1 ? `Move ${docs.length} documents to a folder` : `Move “${displayTitle(docs?.[0]?.title)}” to a folder`}</DialogTitle>
          <DialogDescription>Choose a folder in {kind === "matter" ? "this matter" : kind === "project" ? "this project" : kind === "library" ? "your library" : "the templates"}. Now: {docs && docs.length === 1 ? docs[0].folder || "the top level" : "see each document"}.</DialogDescription>
        </DialogHeader>
        <FolderPicker kind={kind} id={id} value={folder} onChange={setFolder} />
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={busy} data-testid="move-confirm" onClick={async () => {
            if (!docs) return;
            setBusy(true);
            setError(null);
            try {
              for (const d of docs) await placeInFolder(d.document_id, { kind, id, folder });
              onDone(docs.length, folder, docs.map((d) => displayTitle(d.title)));
              onClose();
            } catch (err) {
              setError(firmError(err));
            } finally {
              setBusy(false);
            }
          }}>Move</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Rename a folder, or move it (with everything in it) inside another folder. */
function RenameOrMoveFolder({ kind, id, path, onClose, onDone }: {
  kind: WorkspaceKind; id: string; path: string | null; onClose: () => void; onDone: () => void;
}) {
  const [name, setName] = useState("");
  const [parent, setParent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (path) {
      const parts = path.split("/");
      setName(parts.pop() ?? "");
      setParent(parts.join("/"));
      setError(null);
    }
  }, [path]);
  const target = parent ? `${parent}/${name.trim().replace(/\//g, "-")}` : name.trim().replace(/\//g, "-");
  const inside = !!path && (parent === path || parent.startsWith(`${path}/`));
  return (
    <Dialog open={!!path} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="rename-folder-dialog">
        <DialogHeader>
          <DialogTitle>Rename or move folder</DialogTitle>
          <DialogDescription>Everything in the folder moves with it.</DialogDescription>
        </DialogHeader>
        <label className="block space-y-1 text-sm font-medium">
          <span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoFocus
            className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-sm font-normal" data-testid="rename-folder-name" />
        </label>
        <FolderPicker kind={kind} id={id} value={parent} onChange={setParent} label="Inside" />
        {inside && <p className="text-sm text-destructive">A folder cannot go inside itself.</p>}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={busy || !name.trim() || inside || target === path} data-testid="rename-folder-confirm" onClick={async () => {
            if (!path) return;
            setBusy(true);
            setError(null);
            try {
              await renameFolder(kind, id, path, target);
              onDone();
              onClose();
            } catch (err) {
              setError(firmError(err));
            } finally {
              setBusy(false);
            }
          }}>Save</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
