import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import { useMatter } from "@/api/resources";
import { archiveProject, copyDocument, deleteProject, workspaceHref, useProject, useWorkspaceItems, type Level, type WorkspaceDocument, type WorkspaceKind } from "@/api/workspaces";
import { useConfirm } from "@/components/common/Confirm";
import { EmptyState, Icon, MonoId } from "@/components/common/primitives";
import { EditorGroup } from "@/components/workbench/EditorGroup";
import { Explorer, type OpenRequest } from "@/components/workbench/Explorer";
import { ChangesView, QuickOpen, SearchView, StatusBar, WorkbenchCommands, type WorkbenchCommand } from "@/components/workbench/panels";
import { EditProjectDialog, ProjectMembersDialog } from "@/components/workbench/ProjectDialogs";
import { NewReviewDialog, ReviewsView } from "@/components/workbench/ReviewDialogs";
import { PlaybooksView } from "@/components/workbench/Playbooks";
import type { PlaybookSummary } from "@/api/playbooks";
import { AssistantView } from "@/components/workbench/AssistantView";
import { registerAssistantRequests } from "@/lib/assistantRequest";
import { useWorkbench, type SideView } from "@/components/workbench/state";
import { useWorkspaceUpload } from "@/components/workbench/useWorkspaceUpload";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { NewFromTemplateDialog, TargetDialog, type TargetChoice } from "@/components/workbench/dialogs";
import { useApp } from "@/context/AppContext";
import { usePageTitle } from "@/lib/use-page-title";
import { cn } from "@/lib/utils";
import { formatDate } from "@/lib/format";
import { useMediaQuery } from "@/lib/use-media-query";

const KINDS: WorkspaceKind[] = ["matter", "project", "library", "firm"];

/**
 * The workbench (plan 22, W1): a matter, a project or your library opened as one workspace — its folders and
 * documents on the left, several documents as tabs, two side by side, everything reachable from the keyboard.
 */
export function WorkbenchPage() {
  const { kind = "", id = "" } = useParams();
  if (!KINDS.includes(kind as WorkspaceKind)) return <Navigate to="/projects" replace />;
  return <Workbench key={`${kind}:${id}`} kind={kind as WorkspaceKind} id={id} />;
}

type Info = { label: string; code?: string; level?: Level; ready: boolean; missing: boolean };

function useWorkspaceInfo(kind: WorkspaceKind, id: string): Info {
  const matter = useMatter(kind === "matter" ? id : "");
  const project = useProject(id, kind === "project");
  const firmRoot = useWorkspaceItems("firm", "templates", { enabled: kind === "firm" });
  if (kind === "matter") {
    const m = matter.data;
    const lvl = m?.my_level;
    return { label: m?.matter.title ?? id, code: m?.matter.matter_code, level: lvl && lvl !== "none" ? lvl : undefined, ready: !!m || matter.isError, missing: matter.isError };
  }
  if (kind === "project") {
    const p = project.data;
    return { label: p?.title ?? "Project", level: p?.my_level, ready: !!p || project.isError, missing: project.isError };
  }
  if (kind === "firm") {
    const lvl = firmRoot.data?.my_level;
    return { label: "Firm templates", level: lvl, ready: !!firmRoot.data, missing: firmRoot.isError };
  }
  return { label: "My library", level: "manage", ready: true, missing: false };
}

function Workbench({ kind, id }: { kind: WorkspaceKind; id: string }) {
  const info = useWorkspaceInfo(kind, id);
  usePageTitle(info.label);
  // Below a tablet's width: one editor group at a time, the side bar as a drawer (UX audit RS-1, WB-3).
  const narrow = useMediaQuery("(max-width: 899px)");
  const { state, dispatch, loaded } = useWorkbench(kind, id);
  const [searchParams, setSearchParams] = useSearchParams();
  const [quickOpen, setQuickOpen] = useState(false);
  const [commands, setCommands] = useState(false);
  const [people, setPeople] = useState(false);
  const [details, setDetails] = useState(false);
  const [seed, setSeed] = useState<{ text: string; nonce: number; send?: boolean } | undefined>(undefined);
  // A question raised inside an open document (e.g. "compare with precedent") is asked in the side Assistant.
  useEffect(() => {
    if (kind === "firm") return undefined;
    return registerAssistantRequests((r) => {
      setSeed({ text: r.prompt, nonce: Date.now(), send: true });
      dispatch({ type: "side", side: "assistant" });
    });
  }, [kind]);
  const [reviewPlaybook, setReviewPlaybook] = useState<PlaybookSummary | null>(null);
  const project = useProject(id, kind === "project");
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const { toast } = useApp();
  const canEdit = info.level === "edit" || info.level === "manage";

  const open = useCallback(
    (r: OpenRequest) => {
      dispatch({ type: "open", tab: r.write ? { kind: "write", documentId: r.documentId, title: r.title }
        : { kind: "document", documentId: r.documentId, title: r.title, params: r.params }, toSide: r.toSide && !narrow, preview: r.preview && !r.write });
      if (narrow) dispatch({ type: "side", side: null }); // the drawer closes on what was chosen
    },
    [dispatch, narrow],
  );
  const uploader = useWorkspaceUpload(kind, id, (ids) => {
    if (ids.length === 1) open({ documentId: ids[0], title: "" });
  });

  // ?doc=DOC-… (from a document page or a link) opens that document once the saved layout is in.
  const handled = useRef(false);
  useEffect(() => {
    if (!loaded || handled.current) return;
    handled.current = true;
    const doc = searchParams.get("doc");
    const review = searchParams.get("review");
    if (doc) open({ documentId: doc, title: "" });
    if (review) dispatch({ type: "open", tab: { kind: "review", reviewId: review, title: "Review" } });
    if (doc || review) {
      const next = new URLSearchParams(searchParams);
      next.delete("doc");
      next.delete("review");
      setSearchParams(next, { replace: true });
    }
  }, [loaded, searchParams, setSearchParams, open, dispatch]);

  const focusedGroup = state.groups[state.focused];
  const activeTab = focusedGroup?.tabs.find((t) => t.id === focusedGroup.active) ?? null;
  const activeDocumentId = activeTab && activeTab.kind !== "review" ? activeTab.documentId : null;
  const openDocs = useMemo(() => {
    const seen = new Map<string, string>();
    for (const g of state.groups) for (const t of g.tabs) if (t.kind === "document" && !seen.has(t.documentId)) seen.set(t.documentId, t.title ?? "");
    return [...seen].map(([documentId, title]) => ({ documentId, title }));
  }, [state.groups]);
  // Clicking a view's icon always shows it (it used to hide the side bar when already shown, which read as the
  // panel vanishing: UX audit WB-2). The side bar is hidden with the button at the bottom or ⌘B.
  const setSide = useCallback((side: SideView) => dispatch({ type: "side", side }), [dispatch]);

  const archive = useCallback(async () => {
    if (!project.data) return;
    const archived = !!project.data.archived_at;
    if (!archived && !(await confirm({ title: "Archive this project?", description: "It becomes read-only and moves to Archived. Owners can restore it.", confirmLabel: "Archive project" }))) return;
    try {
      await archiveProject(id, !archived);
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes(id) || q.queryKey.includes("projects") });
      toast(archived ? "Project restored" : "Project archived");
    } catch (err) {
      toast(firmError(err));
    }
  }, [project.data, id, confirm, queryClient, toast]);

  const navigate = useNavigate();
  const remove = useCallback(async () => {
    if (!project.data) return;
    const ok = await confirm({
      title: `Delete “${project.data.title}”?`,
      description: "The project, its folders, reviews and people go. Documents that live elsewhere are not touched. A project that still holds its own documents cannot be deleted — move them out first, or archive it instead.",
      confirmLabel: "Delete project",
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteProject(id);
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("projects") });
      toast("Project deleted");
      navigate("/projects");
    } catch (err) {
      toast(firmError(err));
    }
  }, [project.data, id, confirm, queryClient, toast, navigate]);
  const [fromTemplate, setFromTemplate] = useState(false);
  const items = useWorkspaceItems(kind, id, { recursive: true });
  const recent = useMemo(
    () => ((items.data?.documents ?? []).filter((d) => !d.restricted) as WorkspaceDocument[])
      .sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? "")).slice(0, kind === "library" || kind === "firm" ? 100 : 6),
    [items.data, kind],
  );

  const commandList: WorkbenchCommand[] = useMemo(
    () => [
      { id: "quick-open", group: "Go", title: "Open a document by name", keys: "⌘P", run: () => setQuickOpen(true) },
      { id: "explorer", group: "View", title: "Show explorer", keys: "⇧⌘E", run: () => dispatch({ type: "side", side: "explorer" }) },
      { id: "search", group: "View", title: "Search this workspace", keys: "⇧⌘F", run: () => dispatch({ type: "side", side: "search" }) },
      { id: "changes", group: "View", title: "Show the document's changes and versions", keys: "⇧⌘H", run: () => dispatch({ type: "side", side: "changes" }) },
      { id: "assistant", group: "View", title: "Ask the Assistant about this workspace", keys: "⇧⌘A", run: () => dispatch({ type: "side", side: "assistant" }) },
      { id: "playbooks", group: "View", title: "Playbooks", run: () => dispatch({ type: "side", side: "playbooks" }) },
      { id: "reviews", group: "View", title: "Tabular reviews", run: () => dispatch({ type: "side", side: "reviews" }) },
      { id: "toggle-side", group: "View", title: "Show or hide the side bar", keys: "⌘B", run: () => dispatch({ type: "side", side: state.side ? null : "explorer" }) },
      { id: "split", group: "Editor", title: "Split editor", keys: "⌘\\", run: () => dispatch({ type: "split" }), when: !!activeTab },
      { id: "close-tab", group: "Editor", title: "Close tab", keys: "⌥W", run: () => activeTab && dispatch({ type: "close", group: state.focused, tabId: activeTab.id }), when: !!activeTab },
      { id: "close-all", group: "Editor", title: "Close all tabs", run: () => dispatch({ type: "closeAll" }) },
      { id: "move-tab", group: "Editor", title: "Move tab to the other group", run: () => activeTab && dispatch({ type: "moveToOtherGroup", group: state.focused, tabId: activeTab.id }), when: !!activeTab },
      { id: "edit-word", group: "Editor", title: "Edit this document in the Word editor", run: () => activeTab?.kind === "document" && open({ documentId: activeTab.documentId, title: activeTab.title ?? "", write: true }), when: activeTab?.kind === "document" },
      { id: "keep-open", group: "Editor", title: "Keep this tab open (not a preview)", run: () => activeTab && dispatch({ type: "pin", group: state.focused, tabId: activeTab.id }), when: !!activeTab?.preview },
      { id: "upload", group: "Workspace", title: "Upload files", run: () => uploader.pick(""), when: canEdit },
      { id: "people", group: "Workspace", title: "People in this project", run: () => setPeople(true), when: kind === "project" && !!project.data },
      { id: "details", group: "Workspace", title: "Project details", run: () => setDetails(true), when: kind === "project" && info.level === "manage" },
      { id: "archive", group: "Workspace", title: project.data?.archived_at ? "Restore project" : "Archive project", run: () => void archive(), when: kind === "project" && info.level === "manage" },
      { id: "delete", group: "Workspace", title: "Delete project", run: () => void remove(), when: kind === "project" && info.level === "manage" },
      { id: "from-template", group: "Workspace", title: "New document from a firm template", run: () => setFromTemplate(true), when: canEdit && kind !== "firm" },
      { id: "new-review", group: "Workspace", title: "New tabular review", run: () => dispatch({ type: "side", side: "reviews" }), when: kind !== "firm" },
    ],
    [dispatch, state.side, state.focused, activeTab, uploader, canEdit, kind, project.data, info.level, archive, remove, open],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      const k = e.key.toLowerCase();
      if (meta && e.shiftKey && k === "p") {
        e.preventDefault();
        setCommands(true);
      } else if (meta && !e.shiftKey && k === "p") {
        e.preventDefault();
        setQuickOpen(true);
      } else if (meta && e.key === "\\") {
        e.preventDefault();
        dispatch({ type: "split" });
      } else if (meta && !e.shiftKey && k === "b") {
        e.preventDefault();
        dispatch({ type: "side", side: state.side ? null : "explorer" });
      } else if (meta && e.shiftKey && k === "f") {
        e.preventDefault();
        dispatch({ type: "side", side: "search" });
      } else if (meta && e.shiftKey && k === "a") {
        e.preventDefault();
        dispatch({ type: "side", side: "assistant" });
      } else if (meta && e.shiftKey && k === "h") {
        e.preventDefault();
        dispatch({ type: "side", side: "changes" });
      } else if (meta && e.shiftKey && k === "e") {
        e.preventDefault();
        dispatch({ type: "side", side: "explorer" });
      } else if (e.altKey && k === "w" && activeTab) {
        e.preventDefault();
        dispatch({ type: "close", group: state.focused, tabId: activeTab.id });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dispatch, state.side, state.focused, activeTab]);

  if (info.missing) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState icon="lock" title="Workspace not found" description="It does not exist, or you are not one of its people." action={<Button asChild variant="outline"><Link to="/projects">Your projects</Link></Button>} />
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="workbench">
      <header className="flex h-11 shrink-0 items-center gap-2 border-b border-border bg-paper px-3">
        <Icon name={kind === "matter" ? "gavel" : kind === "project" ? "folder_special" : kind === "firm" ? "library_books" : "person"} className="text-wine" style={{ fontSize: 20 }} />
        <h1 className="min-w-0 truncate font-display text-lg text-ink" data-testid="workbench-title">{info.label}</h1>
        {info.code && <MonoId>{info.code}</MonoId>}
        {project.data?.matter && (
          <Link to={`/matters/${encodeURIComponent(project.data.matter.matter_id)}`} className="hidden items-center gap-1 rounded-full bg-wine-soft px-2 py-0.5 text-xs text-wine hover:underline md:flex">
            <Icon name="gavel" style={{ fontSize: 13 }} /> {project.data.matter.matter_code}
          </Link>
        )}
        {project.data?.archived_at && <span className="rounded-full bg-warning-soft px-2 py-0.5 text-xs text-warning-ink">Archived · read only</span>}
        <div className="flex-1" />
        {kind === "project" && project.data && (
          <Button variant="outline" size="sm" onClick={() => setPeople(true)} data-testid="workbench-people"
            title="People in this project">
            <Icon name="group_add" style={{ fontSize: 16 }} /> Share
            <span className="rounded-full bg-secondary px-1.5 text-[11px] text-muted-foreground">{project.data.members.length}</span>
          </Button>
        )}
        {kind === "project" && project.data && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Project settings" data-testid="project-menu">
                <Icon name="more_horiz" style={{ fontSize: 20 }} />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {info.level === "manage" && (
                <DropdownMenuItem onSelect={() => setDetails(true)} data-testid="project-menu-details">
                  <Icon name="edit" style={{ fontSize: 16 }} /> Rename and details…
                </DropdownMenuItem>
              )}
              <DropdownMenuItem onSelect={() => setPeople(true)}>
                <Icon name="group" style={{ fontSize: 16 }} /> People…
              </DropdownMenuItem>
              {info.level === "manage" && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onSelect={() => void archive()} data-testid="project-menu-archive">
                    <Icon name={project.data.archived_at ? "unarchive" : "archive"} style={{ fontSize: 16 }} />
                    {project.data.archived_at ? "Restore project" : "Archive project"}
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => void remove()} className="text-destructive" data-testid="project-menu-delete">
                    <Icon name="delete" style={{ fontSize: 16 }} /> Delete project…
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        {kind === "matter" && (
          <Button variant="ghost" size="sm" asChild>
            <Link to={`/matters/${encodeURIComponent(id)}`}><Icon name="info" style={{ fontSize: 16 }} /> Matter page</Link>
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={() => setCommands(true)} title="Commands (⇧⌘P)" data-testid="workbench-commands-button">
          <Icon name="terminal" style={{ fontSize: 16 }} /> Commands
        </Button>
      </header>

      <div className="flex min-h-0 flex-1">
        <nav className="flex w-11 shrink-0 flex-col items-center gap-1 border-r border-border bg-paper py-2" aria-label="Workbench views">
          <ActivityButton icon="folder_copy" label="Explorer (⇧⌘E)" active={state.side === "explorer"} onClick={() => setSide("explorer")} testId="activity-explorer" />
          <ActivityButton icon="search" label="Search (⇧⌘F)" active={state.side === "search"} onClick={() => setSide("search")} testId="activity-search" />
          {kind !== "firm" && <ActivityButton icon="edit_note" label="Assistant (⇧⌘A)" active={state.side === "assistant"}
            onClick={() => { setSide("assistant"); if (state.sideWidth < 360) dispatch({ type: "sideWidth", width: 400 }); }} testId="activity-assistant" />}
          <ActivityButton icon="table_chart" label="Tabular reviews" active={state.side === "reviews"} onClick={() => setSide("reviews")} testId="activity-reviews" />
          <ActivityButton icon="menu_book" label="Playbooks" active={state.side === "playbooks"} onClick={() => setSide("playbooks")} testId="activity-playbooks" />
          <ActivityButton icon="history" label="Changes (⇧⌘H)" active={state.side === "changes"} onClick={() => setSide("changes")} testId="activity-changes" />
          <div className="flex-1" />
          <ActivityButton icon={state.side ? "left_panel_close" : "left_panel_open"} label={state.side ? "Hide the side bar (⌘B)" : "Show the side bar (⌘B)"}
            active={false} onClick={() => dispatch({ type: "side", side: state.side ? null : "explorer" })} testId="activity-toggle" />
        </nav>
        {state.side && (
          <SidePanel width={state.sideWidth} onResize={(w) => dispatch({ type: "sideWidth", width: w })}
            overlay={narrow} onClose={() => dispatch({ type: "side", side: null })}>
            {state.side === "explorer" && (
              <Explorer
                kind={kind}
                id={id}
                label={info.label}
                canEdit={canEdit && !project.data?.archived_at}
                activeDocumentId={activeDocumentId}
                onOpen={open}
                onUpload={(folder, files) => (files ? void uploader.upload(files, folder) : uploader.pick(folder))}
                onFill={kind === "firm" ? undefined : (d) => {
                  setSeed({
                    text: `Fill in the blanks of “${d.title}” (the open document): replace each placeholder in [square brackets], and any ` +
                      `blank such as “____”, with the right details. Ask me first for anything you need, then propose the edits.`,
                    nonce: Date.now(),
                  });
                  dispatch({ type: "side", side: "assistant" });
                  if (state.sideWidth < 360) dispatch({ type: "sideWidth", width: 400 });
                }}
              />
            )}
            {state.side === "search" && <SearchView kind={kind} id={id} onOpen={open} />}
            {state.side === "assistant" && kind !== "firm" && (
              <AssistantView kind={kind} id={id} label={info.label} openDocs={openDocs} onOpen={open} seed={seed} />
            )}
            {state.side === "playbooks" && (
              <PlaybooksView
                onUse={(p) => {
                  setSeed({ text: `Follow the playbook “${p.title}” (${p.playbook_id}). `, nonce: Date.now() });
                  dispatch({ type: "side", side: "assistant" });
                  if (state.sideWidth < 360) dispatch({ type: "sideWidth", width: 400 });
                }}
                onStartReview={(p) => setReviewPlaybook(p)}
              />
            )}
            {state.side === "reviews" && (
              <ReviewsView kind={kind} id={id} canEdit={canEdit && !project.data?.archived_at}
                onOpen={(reviewId, title) => dispatch({ type: "open", tab: { kind: "review", reviewId, title } })} />
            )}
            {state.side === "changes" && (
              <ChangesView
                kind={kind}
                id={id}
                documentId={activeDocumentId}
                title={activeTab?.title}
                onOpenVersion={(versionId) => {
                  if (!activeTab) return;
                  const p = new URLSearchParams(activeTab.params ?? "");
                  p.set("version", versionId);
                  p.delete("page");
                  dispatch({ type: "params", group: state.focused, tabId: activeTab.id, params: p.toString() });
                }}
              />
            )}
          </SidePanel>
        )}
        <div className="flex min-w-0 flex-1">
          {state.groups.map((g, i) => (narrow && state.groups.length > 1 && i !== state.focused) ? null : (
            <div key={i} className={cn("flex min-w-0 flex-1", i > 0 && !narrow && "border-l border-border")}>
              <EditorGroup group={g} index={i} state={state} dispatch={dispatch} onOpen={open}
                empty={i === 0 ? (
                  <WorkspaceStart
                    kind={kind}
                    empty={!!items.data && (items.data.documents?.length ?? 0) === 0}
                    canEdit={canEdit}
                    canShare={kind === "project" && info.level === "manage"}
                    recent={recent}
                    onUpload={() => uploader.pick("")}
                    onShare={() => setPeople(true)}
                    onTemplate={() => setFromTemplate(true)}
                    onOpen={(d) => open({ documentId: d.document_id, title: d.title })}
                  />
                ) : undefined} />
            </div>
          ))}
        </div>
      </div>

      <StatusBar documentId={activeDocumentId} workspaceLabel={info.label} level={info.level} />
      {uploader.busy && (
        <div className="pointer-events-none fixed bottom-10 right-6 rounded-md bg-ink px-3 py-2 text-xs text-paper shadow-lg">Uploading…</div>
      )}
      {uploader.element}
      <NewReviewDialog kind={kind} id={id} open={!!reviewPlaybook} onOpenChange={(o) => !o && setReviewPlaybook(null)}
        playbook={reviewPlaybook} onCreated={(r) => { setReviewPlaybook(null); dispatch({ type: "open", tab: { kind: "review", reviewId: r.review_id, title: r.title } }); }} />
      <QuickOpen kind={kind} id={id} open={quickOpen} onOpenChange={setQuickOpen} onOpen={open} />
      <WorkbenchCommands open={commands} onOpenChange={setCommands} commands={commandList} />
      {project.data && <ProjectMembersDialog project={project.data} open={people} onOpenChange={setPeople} />}
      {kind !== "firm" && (
        <NewFromTemplateDialog kind={kind} id={id} open={fromTemplate} onOpenChange={setFromTemplate} canFill={false}
          onCreated={(d) => {
            void queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("workspace") });
            toast("Created from the template — it is your own copy");
            open({ documentId: d.document_id, title: d.title });
          }} />
      )}
      {project.data && details && <EditProjectDialog project={project.data} open={details} onOpenChange={setDetails} />}
    </div>
  );
}

/** What the editor area shows with nothing open: first steps in an empty workspace, else recent documents
 * (UX audit PR-4, WB-7). */
function WorkspaceStart({ kind, empty, canEdit, canShare, recent, onUpload, onShare, onTemplate, onOpen }: {
  kind: WorkspaceKind; empty: boolean; canEdit: boolean; canShare: boolean; recent: WorkspaceDocument[];
  onUpload: () => void; onShare: () => void; onTemplate: () => void; onOpen: (d: WorkspaceDocument) => void;
}) {
  if (kind === "firm") return <TemplateGallery templates={recent} empty={empty} canEdit={canEdit} onUpload={onUpload} onOpen={onOpen} />;
  if (empty) {
    const where = kind === "library" ? "your library" : kind === "project" ? "this project" : "this workspace";
    return (
      <div className="w-full max-w-md space-y-4 text-center" data-testid="workspace-start">
        <div>
          <h2 className="font-display text-xl text-ink">Get started</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {kind === "library" ? "Your own files: only you can open them unless you share one." : `Nothing in ${where} yet.`}
          </p>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          {canEdit && (
            <Button variant="outline" className="h-auto flex-col gap-1 py-3" onClick={onUpload} data-testid="start-upload">
              <Icon name="upload_file" style={{ fontSize: 22 }} /> Upload files
            </Button>
          )}
          {canEdit && (
            <Button variant="outline" className="h-auto flex-col gap-1 py-3" onClick={onTemplate} data-testid="start-template">
              <Icon name="note_add" style={{ fontSize: 22 }} /> From a template
            </Button>
          )}
          {canShare && (
            <Button variant="outline" className="h-auto flex-col gap-1 py-3" onClick={onShare} data-testid="start-share">
              <Icon name="group_add" style={{ fontSize: 22 }} /> Add people
            </Button>
          )}
        </div>
        <p className="text-xs text-muted-foreground">You can also drop files onto the explorer on the left.</p>
      </div>
    );
  }
  const library = kind === "library";
  return (
    <div className={cn("w-full", library ? "max-w-2xl self-start pt-6" : "max-w-md")} data-testid="workspace-start">
      <h2 className="font-display text-lg text-ink">{library ? "Your files" : "No document open"}</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        {library
          ? "Only you can open these unless you share one (Share on an open file). Newest first."
          : "Open one below, from the explorer, or press ⌘P to find one by name."}
      </p>
      {recent.length > 0 && (
        <ul className="mt-4 divide-y divide-border rounded-md border border-border bg-card">
          {recent.map((d) => (
            <li key={d.document_id}>
              <button type="button" onClick={() => onOpen(d)} className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-secondary/60" data-testid="start-recent">
                <Icon name="description" className="text-muted-foreground" style={{ fontSize: 16 }} />
                <span className="min-w-0 flex-1 truncate">{d.title}</span>
                {d.placement === "link" && <span className="shrink-0 text-xs text-muted-foreground">{d.home_label}</span>}
                {library && d.updated_at && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{formatDate(d.updated_at)}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The firm's templates as cards: preview one, or use it in a project, matter or your library (UX audit TP-3, TP-4). */
function TemplateGallery({ templates, empty, canEdit, onUpload, onOpen }: {
  templates: WorkspaceDocument[]; empty: boolean; canEdit: boolean; onUpload: () => void; onOpen: (d: WorkspaceDocument) => void;
}) {
  const { toast } = useApp();
  const navigate = useNavigate();
  const [using, setUsing] = useState<WorkspaceDocument | null>(null);
  if (empty) {
    return (
      <div className="w-full max-w-md text-center" data-testid="templates-empty">
        <h2 className="font-display text-xl text-ink">No templates yet</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {canEdit
            ? "Upload the firm's standard documents here. Everyone can then start new work from them; nobody edits the originals."
            : "The firm's knowledge team publishes templates here. Ask them if you need one."}
        </p>
        {canEdit && <Button className="mt-4" onClick={onUpload}><Icon name="upload_file" style={{ fontSize: 16 }} /> Upload templates</Button>}
      </div>
    );
  }
  return (
    <div className="w-full max-w-3xl self-start pt-6" data-testid="templates-gallery">
      <h2 className="font-display text-lg text-ink">Firm templates</h2>
      <p className="mt-1 text-sm text-muted-foreground">Use a template to get your own copy in a project, a matter or your library. The template itself never changes.</p>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2">
        {templates.map((t) => (
          <li key={t.document_id} className="flex flex-col rounded-lg border border-border bg-card p-3" data-testid="template-card">
            <div className="flex items-start gap-2">
              <Icon name="description" className="mt-0.5 text-muted-foreground" style={{ fontSize: 18 }} />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{t.title}</div>
                <div className="truncate text-xs text-muted-foreground">{[t.folder, t.updated_at ? `Updated ${formatDate(t.updated_at)}` : null].filter(Boolean).join(" · ")}</div>
              </div>
            </div>
            <div className="mt-3 flex gap-2">
              <Button size="sm" onClick={() => setUsing(t)} data-testid="template-use">Use template</Button>
              <Button size="sm" variant="ghost" onClick={() => onOpen(t)}>Preview</Button>
            </div>
          </li>
        ))}
      </ul>
      <TargetDialog
        open={!!using}
        onOpenChange={(o) => !o && setUsing(null)}
        title={`Use “${using?.title ?? ""}”`}
        description="You get your own copy, linked to the template it came from. The template stays as it is."
        confirm="Create my copy"
        kinds={["project", "matter", "library"]}
        askTitle
        defaultTitle={using?.title}
        onConfirm={async (t: TargetChoice) => {
          if (!using) return;
          const made = await copyDocument(using.document_id, { kind: t.kind, id: t.id, folder: t.folder, title: t.title || using.title });
          setUsing(null);
          toast("Created from the template — it is your own copy");
          navigate(`${workspaceHref(t.kind, t.kind === "library" ? "me" : t.id)}?doc=${encodeURIComponent(made.document_id)}`);
        }}
      />
    </div>
  );
}

function ActivityButton({ icon, label, active, onClick, testId }: { icon: string; label: string; active: boolean; onClick: () => void; testId: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onClick={onClick}
      className={cn(
        "relative flex h-9 w-9 items-center justify-center rounded-md transition-colors",
        active ? "text-wine" : "text-muted-foreground hover:bg-secondary hover:text-foreground",
      )}
      data-testid={testId}
    >
      {active && <span className="absolute -left-1 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full bg-wine" />}
      <Icon name={icon} style={{ fontSize: 21 }} />
    </button>
  );
}

/** The side bar: beside the editors, or on a small screen a drawer over them (UX audit RS-1). */
function SidePanel({ width, onResize, children, overlay = false, onClose }: {
  width: number; onResize: (w: number) => void; children: ReactNode; overlay?: boolean; onClose?: () => void;
}) {
  const start = (e: ReactPointerEvent) => {
    const x0 = e.clientX;
    const w0 = width;
    const move = (ev: PointerEvent) => onResize(w0 + ev.clientX - x0);
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  if (overlay) {
    return (
      <>
        <button type="button" aria-label="Close the side bar" className="fixed inset-0 z-30 bg-ink/20" onClick={onClose} />
        <aside className="fixed inset-y-0 left-0 z-40 flex w-[85vw] max-w-sm flex-col border-r border-border bg-paper shadow-xl" data-testid="side-drawer">
          {children}
        </aside>
      </>
    );
  }
  return (
    <aside className="relative hidden shrink-0 border-r border-border bg-paper/60 md:block" style={{ width }}>
      {children}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize side bar"
        onPointerDown={start}
        className="absolute inset-y-0 -right-1 z-10 w-2 cursor-col-resize hover:bg-wine/20"
      />
    </aside>
  );
}
