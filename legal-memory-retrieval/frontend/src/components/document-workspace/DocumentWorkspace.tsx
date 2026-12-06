import { joinChunks, reflow, sheets, splitEmail } from "@/lib/reflow";
import { NotFoundState } from "@/components/common/WayOn";
import { DocumentProfilePanel } from "@/components/documents/DocumentProfile";
import { useSurface } from "@/api/surface";
import { IfFeature } from "@/components/common/IfFeature";
import { DocNumber } from "@/components/documents/DocNumber";
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  useDocument,
  useDocumentBlocks,
  useDocumentChunks,
  useDocumentOutline,
  useDocumentVersions,
} from "@/api/resources";
import type { DocumentDetail, DocumentOutlineItem, DocVersion } from "@/api/types";
import { Icon, MonoId, SectionLabel } from "@/components/common/primitives";
import { QueryState } from "@/components/common/QueryState";
import { PrivacyControl } from "@/components/editor/PrivacyControl";
import { ArchiveDocument, useCanArchive } from "@/components/document-workspace/ArchiveDocument";
import { CheckOutControl } from "@/components/document-workspace/CheckOut";
import { DocumentRecordControl, useRecordActions } from "@/components/matter/RecordStatus";
import { useFollowToggle } from "@/pages/UpdatesPage";
import { ShareDocumentControl } from "@/components/documents/Sharing";
import { FavouriteStar, RelatedDocuments } from "@/components/documents/Personal";
import { useCheckout } from "@/api/checkout";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { downloadDocument } from "@/api/resources";
import { PrepareToSend } from "./PrepareToSend";
import { useApp } from "@/context/AppContext";
import { FindInDocument } from "@/components/document-workspace/FindInDocument";
import { CommentsPanel, SelectionComment, useDocComments } from "@/components/comments/DocComments";
import { askAssistant, comparePrompt } from "@/lib/assistantRequest";
import type { ViewerTarget } from "@/components/viewer/DocumentViewer";
import { NO_ORIGINAL } from "@/components/viewer/messages";
import { useMediaQuery } from "@/lib/use-media-query";
import { DocumentPlacesPanel } from "@/components/workbench/DocumentPlacesPanel";
import { formatDate, formatDateTime, versionStateText, versionText } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useWorkbenchHost } from "@/lib/workbenchHost";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { HistoryPanel } from "@/components/document-workspace/HistoryPanel";
import { GripVertical, X } from "lucide-react";
import type { Attachment } from "@/api/types";
import { attachmentKey, attachmentLabel, hasPageDrag, pageAttachment, readPageDrag, startPageDrag, type PageDrag } from "@/lib/pageDrag";

/** Chunks (or blocks) shown as one reader "part" when there is no real page count. */
export const PART_SIZE = 5;

/** The page (or, without real pages, the reader part) an outline item is on. */
function unitOf(item: DocumentOutlineItem, usePages: boolean) {
  if (usePages || !item.sequence) return item.page_number || 1;
  return Math.max(1, Math.ceil(item.sequence / PART_SIZE));
}

/** "5. Remuneration" for a numbered section; an unnumbered heading's internal id (a slug) is not shown. */
function outlineLabel(item: DocumentOutlineItem) {
  const id = item.section_id ?? "";
  const numbered = /^(?:\d+(?:\.\d+)*|[IVXLCDM]+|[A-Z])$/.test(id);
  return numbered && !item.section_title.startsWith(id) ? `${id}. ${item.section_title}` : item.section_title;
}

const DocumentViewer = lazy(() => import("@/components/viewer/DocumentViewer").then((m) => ({ default: m.DocumentViewer })));

type RightTab = "comments" | "versions" | "info" | "ai";
type LeftTab = "outline" | "thumbnails";

type Address = {
  versionId: string | undefined;
  part: number;
  blockId: string | undefined;
  chunkId: string | undefined;
};

function parseAddress(params: URLSearchParams): Address {
  const partRaw = Number(params.get("page") ?? params.get("part") ?? "1");
  return {
    versionId: params.get("version") ?? undefined,
    part: Number.isFinite(partRaw) && partRaw >= 1 ? Math.floor(partRaw) : 1,
    blockId: params.get("block") ?? undefined,
    chunkId: params.get("chunk") ?? undefined,
  };
}

/** The width of the workbench pane a document is shown in (null outside a workbench, where the window decides). */
/** The width of the workbench pane a document is shown in (null outside a workbench, where the window decides). */
function useFrameWidth(enabled: boolean, ref: RefObject<HTMLElement | null>): number | null {
  const [width, setWidth] = useState<number | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!enabled || !el) return;
    setWidth(Math.round(el.getBoundingClientRect().width));
    const ro = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [enabled, ref]);
  return enabled ? width : null;
}

function isTypingTarget(el: EventTarget | null) {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

export type ParamsState = [URLSearchParams, ReturnType<typeof useSearchParams>[1]];

/**
 * A document's page. On its own route it keeps its place (version, page, panel) in the URL; inside a workbench
 * tab the tab passes ``paramsState`` (the same shape, kept in memory per tab) and ``keyboardActive`` so only the
 * focused editor group answers the page keys.
 */
export function DocumentWorkspace({
  documentId,
  paramsState,
  keyboardActive = true,
}: {
  documentId: string;
  paramsState?: ParamsState;
  keyboardActive?: boolean;
}) {
  const urlState = useSearchParams();
  const [params, setParams] = paramsState ?? urlState;
  const address = parseAddress(params);
  const doc = useDocument(documentId, { lean: true });

  return (
    <QueryState
      query={doc}
      notFound={<NotFoundState title="Document not found" what="This document" here="documents" />}
      loading={
        <div
          className="flex h-full items-center justify-center text-sm text-muted-foreground"
          data-testid="document-workspace-loading"
        >
          Opening document…
        </div>
      }
    >
      {(d) => (
        <WorkspaceFrame
          doc={d}
          address={address}
          setParams={setParams}
          panelParam={params.get("panel")}
          commentParam={params.get("comment")}
          highlightChunk={address.chunkId}
          keyboardActive={keyboardActive}
          embedded={!!paramsState}
        />
      )}
    </QueryState>
  );
}

function WorkspaceFrame({
  doc,
  address,
  setParams,
  panelParam,
  commentParam,
  highlightChunk,
  keyboardActive = true,
  embedded = false,
}: {
  doc: DocumentDetail;
  address: Address;
  setParams: ReturnType<typeof useSearchParams>[1];
  panelParam: string | null;
  /** A comment to open (a link from the Assistant's "comments added" card). */
  commentParam?: string | null;
  highlightChunk?: string;
  keyboardActive?: boolean;
  /** Inside a workbench tab: lay out by the pane's width, not the window's. */
  embedded?: boolean;
}) {
  const versions = useDocumentVersions(doc.document_id);
  const navigateTo = useNavigate();
  const surface = useSurface();
  const compareWithPrecedent = (quote: string, page: number) => {
    const url = askAssistant({ prompt: comparePrompt(doc.title, quote, page), documentId: doc.document_id });
    if (url) navigateTo(url);
  };
  const versionRows = versions.data ?? [];
  const currentVersionId = doc.current_version_id ?? versionRows[0]?.version_id;
  const openVersionId = address.versionId ?? currentVersionId;
  const openVersion = versionRows.find((v) => v.version_id === openVersionId) ?? doc.current_version;

  const chunkCount = doc.chunk_count ?? 0;
  const pageCountFromVersion = openVersion?.page_count ?? doc.page_count ?? null;
  // The page as filed (rendered pages, comments) is the default; "Text" is the plain reading view.
  // A phone shows a page at a third of its size: open on the readable text there; pages are one tap away.
  // Files with no page of their own (plain text, a CSV) read better laid out than as a printout (plan 29 W5).
  const [viewMode, setViewMode] = useState<"pages" | "text">(() =>
    (typeof window !== "undefined" && window.innerWidth < 640) || readerLayout(doc.mime_type, doc.title) !== "text" || /\.(txt|md)$/i.test(doc.title ?? "")
      ? "text" : "pages");
  const [pagesOff, setPagesOff] = useState(false); // the file could not be rendered as pages
  // An extracted-text reading copy is not a faithful legal-document preview. For
  // paginated originals, keep the page viewer's explicit error instead of silently
  // swapping to reflowed text when the converter is unavailable.
  const pageFidelityRequired = /\.(docx?|odt|rtf|pdf|pptx?|xlsx?)$/i.test(doc.title);
  const [renderedPages, setRenderedPages] = useState<number | null>(null);
  const [jump, setJump] = useState<ViewerTarget | null>(null);
  const pagesMode = Boolean(doc.has_original) && viewMode === "pages" && !pagesOff;
  // Real page numbers only when pages are shown or an original/rendition exists; otherwise label as Parts.
  const usePages =
    pagesMode || (Boolean(doc.has_original) && typeof pageCountFromVersion === "number" && pageCountFromVersion > 0);
  const unitLabel = usePages ? "Page" : "Part";

  // Probe the open version for a total without loading the whole document.
  const unitsProbe = useDocumentBlocks(doc.document_id, openVersionId, {
    from: 0,
    limit: 1,
    enabled: Boolean(openVersionId) && !usePages,
  });
  const readerUnits =
    (unitsProbe.data?.total && unitsProbe.data.total > 0
      ? unitsProbe.data.total
      : null) ??
    (doc.block_count && doc.block_count > 0 ? doc.block_count : null) ??
    chunkCount;
  const unitTotal = pagesMode
    ? (renderedPages ?? pageCountFromVersion ?? Math.max(1, address.part))
    : usePages
      ? (pageCountFromVersion ?? 1)
      : Math.max(1, Math.ceil(readerUnits / PART_SIZE) || 1);

  const part = Math.min(Math.max(1, address.part), unitTotal);

  const setAddress = useCallback(
    (patch: Partial<Address> & { clearBlock?: boolean; clearChunk?: boolean }, replace = false) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          const version = patch.versionId !== undefined ? patch.versionId : address.versionId;
          const nextPart = patch.part !== undefined ? patch.part : address.part;
          if (version) next.set("version", version);
          else next.delete("version");
          next.set("page", String(nextPart));
          if (patch.clearBlock) next.delete("block");
          else if (patch.blockId) next.set("block", patch.blockId);
          if (patch.clearChunk) next.delete("chunk");
          else if (patch.chunkId) next.set("chunk", patch.chunkId);
          return next;
        },
        { replace },
      );
    },
    [address.part, address.versionId, setParams],
  );

  const goToPart = useCallback(
    (n: number, opts?: { replace?: boolean; allowClamp?: boolean }) => {
      const floor = Math.floor(n);
      if (!Number.isFinite(floor)) return false;
      if ((floor < 1 || floor > unitTotal) && !opts?.allowClamp) return false;
      const clamped = Math.min(Math.max(1, floor), unitTotal);
      setAddress({ part: clamped, clearBlock: true, clearChunk: true }, opts?.replace);
      if (pagesMode) setJump({ page: clamped, quote: "", nonce: Date.now() });
      return true;
    },
    [setAddress, unitTotal, pagesMode],
  );

  const [leftTab, setLeftTab] = useState<LeftTab>("outline");
  // A document opens on its profile, as in any DMS; a link can ask for versions or comments instead.
  const [rightTab, setRightTab] = useState<RightTab>(panelParam === "versions" || panelParam === "comments" ? panelParam : "info");
  // Inside a workbench tab the explorer already lists the files: the outline starts closed to give the page the width.
  const inWorkbench = useWorkbenchHost() !== null;
  // Elsewhere it opens only on a wide screen, unless the person chose otherwise (their choice is remembered).
  const [leftOpen, setLeftOpenState] = useState(() => {
    if (inWorkbench) return false;
    try {
      const saved = localStorage.getItem("precentis.document.outline");
      if (saved) return saved === "open";
    } catch {
      // storage unavailable: fall back to the screen width
    }
    return typeof window !== "undefined" && window.innerWidth >= 1600;
  });
  const setLeftOpen = (next: boolean | ((v: boolean) => boolean)) =>
    setLeftOpenState((v) => {
      const value = typeof next === "function" ? next(v) : next;
      try {
        if (!inWorkbench) localStorage.setItem("precentis.document.outline", value ? "open" : "closed");
      } catch {
        // storage unavailable: the choice lasts this visit
      }
      return value;
    });
  const [rightOpen, setRightOpen] = useState(true);
  // Below these widths the rails are drawers, opened from the toolbar.
  const isMdWindow = useMediaQuery("(min-width: 768px)");
  const isLgWindow = useMediaQuery("(min-width: 1024px)");
  const frameRef = useRef<HTMLDivElement>(null);
  const frameWidth = useFrameWidth(embedded, frameRef);
  const isMd = frameWidth != null ? frameWidth >= 768 : isMdWindow;
  const isLg = frameWidth != null ? frameWidth >= 1024 : isLgWindow;
  const [leftSheet, setLeftSheet] = useState(false);
  const [rightSheet, setRightSheet] = useState(false);
  // "Review changes" opens History on what the current version changed against the one before it.
  const [reviewNonce, setReviewNonce] = useState(0);
  const [goOpen, setGoOpen] = useState(false);
  const [findOpen, setFindOpen] = useState(false);
  const workspaceRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (panelParam === "versions" || panelParam === "comments") {
      setRightTab(panelParam);
      setRightOpen(true);
      setRightSheet(true);
    }
  }, [panelParam]);

  useEffect(() => {
    if (address.part !== part) setAddress({ part }, true);
  }, [address.part, part, setAddress]);

  useEffect(() => {
    if (!keyboardActive) return;
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      const meta = e.metaKey || e.ctrlKey;
      if (e.key === "/" && !meta) {
        e.preventDefault();
        setFindOpen(true);
        return;
      }
      if (e.key === "g" || e.key === "G" || (meta && (e.key === "g" || e.key === "G"))) {
        e.preventDefault();
        setGoOpen(true);
        return;
      }
      if (e.key === "ArrowLeft" || e.key === "PageUp") {
        e.preventDefault();
        goToPart(part - 1, { allowClamp: true });
        return;
      }
      if (e.key === "ArrowRight" || e.key === "PageDown") {
        e.preventDefault();
        goToPart(part + 1, { allowClamp: true });
        return;
      }
      if (e.key === "Home") {
        e.preventDefault();
        goToPart(1, { allowClamp: true });
        return;
      }
      if (e.key === "End") {
        e.preventDefault();
        goToPart(unitTotal, { allowClamp: true });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [goToPart, part, unitTotal, keyboardActive]);

  const outline = useDocumentOutline(doc.document_id, openVersionId);
  // Plain files with no headings have no outline: show only the page list.
  const hasOutline = outline.isPending || (outline.data?.outline?.length ?? 0) > 0;
  const railTab: LeftTab = hasOutline ? leftTab : "thumbnails";
  const sectionLabel = useMemo(() => {
    const items = outline.data?.outline ?? [];
    if (!items.length) return null;
    const match = items.find((o) => unitOf(o, usePages) === part) ?? [...items].reverse().find((o) => unitOf(o, usePages) < part);
    // A clause number ("4.2", "B", "IV") helps; an internal slug ("in-the-matter-of") does not.
    const ref = match?.section_id && /^[0-9A-Za-z]{1,6}([.\-][0-9A-Za-z]{1,4})*$/.test(match.section_id) && !/^[a-z]+(-[a-z]+)+$/.test(match.section_id)
      ? match.section_id : null;
    return match ? (ref ? `${ref} — ${match.section_title}` : match.section_title) : null;
  }, [outline.data, part, usePages]);

  const newerAvailable =
    Boolean(currentVersionId) && Boolean(openVersionId) && currentVersionId !== openVersionId;
  // Comments are made on the current version, on pages as filed.
  // Risk reading a private file under oversight reads only: no comments (the server refuses them too).
  const oversight = !!useCheckout(doc.document_id).data?.oversight;
  const dc = useDocComments({ documentId: doc.document_id, versionId: address.versionId, canAdd: pagesMode && !newerAvailable && !oversight });
  const viewerTarget = jump && (!dc.target || jump.nonce > dc.target.nonce) ? jump : dc.target;

  // A document that is being discussed opens on its comments; one that is not opens on its details.
  const openedOnThreads = useRef(false);
  useEffect(() => {
    if (openedOnThreads.current || panelParam) return;
    if (dc.threads.some((t) => t.status === "open")) {
      openedOnThreads.current = true;
      setRightTab("comments");
    }
  }, [dc.threads, panelParam]);

  // Starting a comment, or picking one on the page, brings the comments into view.
  useEffect(() => {
    if (!dc.active && !dc.composing) return;
    setRightTab("comments");
    setRightOpen(true);
  }, [dc.active, dc.composing]);

  // Arriving from a link to one comment: open the comments, and mark that thread's text.
  const openedComment = useRef<string | null>(null);
  useEffect(() => {
    if (!commentParam || openedComment.current === commentParam || !pagesMode) return;
    const thread = dc.threads.find((t) => t.comment_id === commentParam);
    if (!thread) return;
    openedComment.current = commentParam;
    setRightTab("comments");
    setRightOpen(true);
    dc.focusThread(thread);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [commentParam, dc.threads, pagesMode]);

  // Dragging this page to the Assistant: in Pages mode it is the page as rendered; otherwise the reader's page or part.
  const dragCurrent: PageDrag = {
    document_id: doc.document_id,
    filename: doc.title,
    unit: usePages || pagesMode ? "page" : "part",
    number: part,
    version_id: openVersionId,
    part_size: PART_SIZE,
    rendered: pagesMode,
  };

  const leftRail = (
    <>
      <div role="tablist" aria-label="Panel" onKeyDown={moveBetweenTabs} className="flex shrink-0 gap-1 border-b border-border px-2 py-1.5">
        {hasOutline && (
          <RailTab active={railTab === "outline"} onClick={() => setLeftTab("outline")}>
            Outline
          </RailTab>
        )}
        <RailTab active={railTab === "thumbnails"} onClick={() => setLeftTab("thumbnails")}>
          {unitLabel}s
        </RailTab>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {railTab === "outline" ? (
          <OutlineList
            items={outline.data?.outline ?? []}
            loading={outline.isPending}
            currentPart={part}
            usePages={usePages}
            onJump={(item) => {
              setAddress({
                part: unitOf(item, usePages),
                blockId: item.block_id,
              });
              if (pagesMode) setJump({ page: item.page_number || 1, quote: "", nonce: Date.now() });
            }}
          />
        ) : (
          <ThumbnailList
            total={unitTotal}
            current={part}
            unitLabel={unitLabel}
            onJump={(n) => goToPart(n, { allowClamp: true })}
            dragOf={(n) => ({ ...dragCurrent, number: n })}
          />
        )}
      </div>
    </>
  );
  const openThreads = dc.threads.filter((t) => t.status === "open").length;
  const rightRail = (
    <>
      <div role="tablist" aria-label="Panel" onKeyDown={moveBetweenTabs} className="flex shrink-0 gap-1 border-b border-border px-2 py-1.5">
        <RailTab active={rightTab === "info"} onClick={() => setRightTab("info")}>
          Details
        </RailTab>
        <RailTab active={rightTab === "versions"} onClick={() => setRightTab("versions")}>
          History
        </RailTab>
        <RailTab active={rightTab === "comments"} onClick={() => setRightTab("comments")}>
          Comments{openThreads > 0 ? ` ${openThreads}` : ""}
        </RailTab>
        <IfFeature feature="assistant">
          <RailTab active={rightTab === "ai"} onClick={() => setRightTab("ai")}>
            Assistant
          </RailTab>
        </IfFeature>
      </div>
      <div className={cn("min-h-0 flex-1", rightTab === "comments" ? "flex flex-col overflow-hidden" : "overflow-y-auto p-4")}>
        {rightTab === "comments" && (
          <CommentsPanel
            dc={dc}
            onViewVersion={(versionId) => setAddress({ versionId })}
            note={
              !pagesMode
                ? "Switch to Pages to comment on the document as filed."
                : newerAvailable
                  ? "You are reading an earlier version. Comments are added on the current one."
                  : undefined
            }
          />
        )}
        {rightTab === "versions" && (
          <HistoryPanel
            reviewNonce={reviewNonce}
            documentId={doc.document_id}
            openVersionId={openVersionId}
            onOpen={(versionId) => setAddress({ versionId })}
          />
        )}
        {rightTab === "info" && (
          <InfoPanel doc={doc} openVersion={openVersion} unitTotal={unitTotal} unitLabel={unitLabel} />
        )}
        {rightTab === "ai" && surface.assistant && (
          <div className="space-y-4 text-sm" data-testid="document-ai">
            <p className="text-muted-foreground">
              The Assistant reads this document and can add comments, suggest edits and draft changes. It opens with the document attached.
            </p>
            <AssistantAsk doc={doc} current={dragCurrent} />
            <div className="flex flex-col gap-1.5">
              {AI_TASKS.map((t) => (
                <Link
                  key={t.label}
                  to={assistantLink(doc, t.prompt)}
                  data-testid="document-ai-task"
                  className="flex items-center gap-2 rounded-md border border-border px-3 py-2 hover:bg-secondary"
                >
                  <Icon name={t.icon} className="text-wine" style={{ fontSize: 18 }} />
                  {t.label}
                </Link>
              ))}
            </div>
          </div>
        )}
      </div>
    </>
  );

  return (
    <div
      ref={(el) => {
        workspaceRef.current = el;
        frameRef.current = el;
      }}
      tabIndex={-1}
      className="flex h-full min-h-0 flex-col overflow-hidden outline-none"
      data-testid="document-workspace"
    >
      <Toolbar
        doc={doc}
        openVersion={openVersion}
        openVersionId={openVersionId}
        newerAvailable={newerAvailable}
        unitLabel={unitLabel}
        part={part}
        unitTotal={unitTotal}
        sectionLabel={sectionLabel}
        onPrev={() => goToPart(part - 1, { allowClamp: true })}
        onNext={() => goToPart(part + 1, { allowClamp: true })}
        onJump={(n) => goToPart(n)}
        onOpenGo={() => setGoOpen(true)}
        onOpenFind={() => setFindOpen((v) => !v)}
        viewMode={pagesMode ? "pages" : "text"}
        onViewMode={doc.has_original && !pagesOff ? setViewMode : undefined}
        onShowCurrent={() => currentVersionId && setAddress({ versionId: currentVersionId })}
        dragCurrent={dragCurrent}
        canReview={versionRows.length > 1 && !newerAvailable}
        onReview={() => {
          setRightTab("versions");
          if (isLg) setRightOpen(true);
          else setRightSheet(true);
          setReviewNonce((n) => n + 1);
        }}
        onToggleLeft={() => (isMd ? setLeftOpen((v) => !v) : setLeftSheet((v) => !v))}
        onToggleRight={() => (isLg ? setRightOpen((v) => !v) : setRightSheet((v) => !v))}
        leftOpen={isMd ? leftOpen : leftSheet}
        rightOpen={isLg ? rightOpen : rightSheet}
        compact={frameWidth != null && frameWidth < 900}
      />

      {findOpen && (
        <FindInDocument
          documentId={doc.document_id}
          versionId={openVersionId}
          onClose={() => setFindOpen(false)}
          onPick={(m) => {
            const target = Math.min(Math.max(1, usePages ? m.page_number || 1 : Math.floor(m.index / PART_SIZE) + 1), unitTotal);
            setAddress({ part: target, blockId: m.block_id, clearChunk: true });
            if (pagesMode) setJump({ page: target, quote: "", nonce: Date.now() });
          }}
        />
      )}

      <div className="flex min-h-0 flex-1 overflow-hidden">
        {isMd && leftOpen && (
          <aside
            aria-label="Document outline"
            className="flex w-64 shrink-0 flex-col border-r border-border bg-card"
            data-testid="document-left-rail"
          >
            {leftRail}
          </aside>
        )}

        {pagesMode ? (
          <section
            className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-secondary/30"
            data-testid="document-canvas"
            aria-label={`${unitLabel} ${part} of ${unitTotal}`}
          >
            <Suspense fallback={<p className="p-6 text-sm text-muted-foreground">Opening the pages…</p>}>
              <DocumentViewer
                key={openVersionId ?? "current"}
                src={`/api/documents/${encodeURIComponent(doc.document_id)}/render${openVersionId ? `?version_id=${encodeURIComponent(openVersionId)}` : ""}`}
                startPage={address.part}
                hideNav
                target={viewerTarget}
                marks={dc.marks}
                onMarkClick={(cid) => {
                  dc.setActive(cid);
                  setRightTab("comments");
                  setRightOpen(true);
                  document.getElementById(`comment-${cid}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
                }}
                onMarksLocated={dc.setLocated}
                onSelectText={dc.onSelectText}
                onPageChange={(p) => {
                  if (p !== address.part) setAddress({ part: p }, true);
                }}
                onDocument={(n) => setRenderedPages(n)}
                onUnavailable={(reason?: string) => { if (!pageFidelityRequired || reason === NO_ORIGINAL) setPagesOff(true); }}
              />
            </Suspense>
          </section>
        ) : (
          <ReaderCanvas
            documentId={doc.document_id}
            versionId={openVersionId}
            part={part}
            partSize={PART_SIZE}
            usePages={usePages}
            unitLabel={unitLabel}
            unitTotal={unitTotal}
            highlightChunk={highlightChunk}
            highlightBlock={address.blockId}
            hasOriginal={Boolean(doc.has_original)}
            layout={readerLayout(doc.mime_type, doc.title)}
            onDownload={doc.has_original && doc.can_download !== false ? () => void downloadDocument(doc.document_id, openVersionId).catch(() => undefined) : undefined}
          />
        )}

        {isLg && rightOpen && (
          <aside
            aria-label="Details, history and comments"
            className="flex w-80 shrink-0 flex-col border-l border-border bg-card"
            data-testid="document-right-rail"
          >
            {rightRail}
          </aside>
        )}
      </div>

      <Sheet open={!isMd && leftSheet} onOpenChange={setLeftSheet}>
        <SheetContent side="left" className="flex w-[320px] max-w-[90vw] flex-col gap-0 p-0" aria-describedby={undefined}>
          <SheetTitle className="sr-only">Outline</SheetTitle>
          <div className="flex min-h-0 flex-1 flex-col pt-10" data-testid="document-left-sheet">
            {leftRail}
          </div>
        </SheetContent>
      </Sheet>
      <Sheet open={!isLg && rightSheet} onOpenChange={setRightSheet}>
        <SheetContent side="right" className="flex w-[360px] max-w-[92vw] flex-col gap-0 p-0" aria-describedby={undefined}>
          <SheetTitle className="sr-only">Versions and details</SheetTitle>
          <div className="flex min-h-0 flex-1 flex-col pt-10" data-testid="document-right-sheet">
            {rightRail}
          </div>
        </SheetContent>
      </Sheet>

      <SelectionComment dc={dc} onCompare={surface.assistant ? compareWithPrecedent : undefined} />

      <GoToDialog
        open={goOpen}
        onOpenChange={setGoOpen}
        unitLabel={unitLabel}
        unitTotal={unitTotal}
        current={part}
        onGo={(n) => {
          const ok = goToPart(n);
          if (ok) setGoOpen(false);
          return ok;
        }}
      />
    </div>
  );
}

/**
 * Ask the Assistant anything about this document: it opens with the document attached and answers at once. Pages
 * dragged here (from the page list or the grip by the page number) go with the question instead of the whole document,
 * so "this page" means exactly what was on screen.
 */
function AssistantAsk({ doc, current }: { doc: DocumentDetail; current: PageDrag }) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [pages, setPages] = useState<Attachment[]>([]);
  const [over, setOver] = useState(false);
  const add = (p: PageDrag) =>
    setPages((list) => (list.some((a) => attachmentKey(a) === attachmentKey(pageAttachment(p))) ? list : [...list, pageAttachment(p)]));
  const go = () => {
    const q = text.trim();
    if (!q) return;
    navigate(assistantLink(doc, q, true), pages.length ? { state: { handoff: { pages } } } : undefined);
  };
  return (
    <div
      onDragOver={(e) => {
        if (!hasPageDrag(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        setOver(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={(e) => {
        setOver(false);
        const p = readPageDrag(e);
        if (!p) return;
        e.preventDefault();
        add(p);
      }}
      className={cn(
        "rounded-2xl border border-border bg-card p-2 focus-within:border-wine/50 focus-within:ring-2 focus-within:ring-wine/10",
        over && "border-wine ring-2 ring-wine/30",
      )}
      data-testid="document-ai-ask"
    >
      {pages.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 px-1 pb-1.5" data-testid="assistant-pages">
          {pages.map((a) => (
            <li key={attachmentKey(a)} className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary/60 py-0.5 pl-2 pr-0.5 text-xs">
              <span className="max-w-[180px] truncate">{attachmentLabel(a)}</span>
              <button
                type="button"
                aria-label={`Remove ${attachmentLabel(a)}`}
                onClick={() => setPages((list) => list.filter((x) => attachmentKey(x) !== attachmentKey(a)))}
                className="rounded-full p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
              >
                <X className="h-3 w-3" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            go();
          }
        }}
        rows={2}
        placeholder={over ? "Drop the page to ask about it" : "Ask about this document, or drag a page here and say what to change…"}
        aria-label="Ask the Assistant about this document"
        data-testid="document-ai-input"
        className="w-full resize-none bg-transparent px-2 py-1 text-sm focus:outline-none"
      />
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => add(current)}
          data-testid="assistant-add-current"
          className="rounded-full px-2 py-1 text-xs text-muted-foreground hover:bg-secondary hover:text-foreground"
        >
          + {current.unit === "page" ? "Page" : "Part"} {current.number}
        </button>
        <button
          type="button"
          onClick={go}
          disabled={!text.trim()}
          aria-label="Send to the Assistant"
          data-testid="document-ai-send"
          className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-primary-foreground disabled:bg-secondary disabled:text-muted-foreground"
        >
          <Icon name="arrow_upward" style={{ fontSize: 18 }} />
        </button>
      </div>
    </div>
  );
}

const AI_TASKS = [
  { label: "Review and add comments", icon: "add_comment", prompt: "Review this document and add comments on the key risks, ambiguities and anything I should confirm. Quote the exact wording each comment is about." },
  { label: "Suggest edits", icon: "edit_note", prompt: "Suggest edits that improve this document as cards I can accept or reject; accepting writes the change into the document." },
  { label: "Summarise this document", icon: "summarize", prompt: "Summarise this document: the parties, what it does and anything that needs attention." },
  { label: "List obligations and deadlines", icon: "checklist", prompt: "List every obligation, deadline and condition in this document, with the clause that creates each." },
];

/** An Assistant conversation limited to the document's matter, with the document attached and a starting prompt. */
function assistantLink(doc: DocumentDetail, prompt: string, send = false) {
  const q = new URLSearchParams({ doc: doc.document_id, docTitle: doc.title, q: prompt });
  if (send) q.set("send", "1"); // a question typed here is sent at once; a starter prompt only fills the box
  if (doc.matter_id) q.set("matter", doc.matter_id);
  return `/chat?${q.toString()}`;
}

function Toolbar({
  doc,
  openVersion,
  openVersionId,
  newerAvailable,
  unitLabel,
  part,
  unitTotal,
  sectionLabel,
  onPrev,
  onNext,
  onJump,
  onOpenGo,
  onOpenFind,
  viewMode,
  onViewMode,
  onShowCurrent,
  dragCurrent,
  canReview,
  onReview,
  onToggleLeft,
  onToggleRight,
  leftOpen,
  rightOpen,
  compact = false,
}: {
  /** What dragging the page being read to the Assistant carries. */
  dragCurrent: PageDrag;
  canReview: boolean;
  onReview: () => void;
  doc: DocumentDetail;
  openVersion?: DocVersion | DocumentDetail["current_version"];
  openVersionId?: string;
  newerAvailable: boolean;
  unitLabel: string;
  part: number;
  unitTotal: number;
  sectionLabel: string | null;
  onPrev: () => void;
  onNext: () => void;
  onJump: (n: number) => boolean | void;
  onOpenGo: () => void;
  onOpenFind: () => void;
  viewMode: "pages" | "text";
  /** Present when the file can be shown as pages: switches between Pages and Text. */
  onViewMode?: (mode: "pages" | "text") => void;
  onShowCurrent: () => void;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  leftOpen: boolean;
  rightOpen: boolean;
  /** A narrow pane: the title takes its own line. */
  compact?: boolean;
}) {
  const surface = useSurface();
  const { toast } = useApp();
  const host = useWorkbenchHost();
  const [draft, setDraft] = useState(String(part));
  useEffect(() => setDraft(String(part)), [part]);

  const commit = () => {
    const n = Number(draft);
    if (!Number.isFinite(n)) {
      setDraft(String(part));
      return;
    }
    const ok = onJump(Math.floor(n));
    if (ok === false) setDraft(String(part));
  };

  // One way to name a version everywhere (tab, status bar, history): "v3".
  const versionLabel =
    openVersion?.version_number != null
      ? `v${openVersion.version_number}`
      : openVersion?.version_label || (openVersionId ? "Version" : "—");
  const docType = doc.document_type;
  return (
    <header className="shrink-0 border-b border-border bg-card" data-testid="document-toolbar">
      {/* Identity bar: what this is, and what can be done with it. */}
      <div className="flex items-start gap-x-3 px-3 pb-2 pt-3">
      <button
        type="button"
        className="inline-flex shrink-0 self-start rounded-md p-2 text-muted-foreground hover:bg-secondary"
        aria-label={leftOpen ? "Hide outline" : "Show outline"}
        onClick={onToggleLeft}
      >
        <Icon name="view_sidebar" style={{ fontSize: 20 }} />
      </button>

      <div className={cn("min-w-0 flex-1", "basis-0")}>
        <h1 className="truncate font-display text-xl leading-tight text-ink" data-testid="document-title" title={doc.title}>
          {doc.title}
        </h1>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
          {doc.display_number ? <DocNumber value={doc.display_number} /> : <MonoId>{doc.document_id}</MonoId>}
          <span
            className={cn(
              "shrink-0 rounded-md border border-border px-1.5 py-px text-xs",
              newerAvailable && "border-wine/40 bg-wine-soft text-wine",
            )}
            data-testid="document-version-chip"
          >
            {versionLabel}
            {newerAvailable ? " · newer version available" : ""}
          </span>
          {newerAvailable && (
            <button type="button" className="text-xs text-wine hover:underline" onClick={onShowCurrent}>
              Show current
            </button>
          )}
          {doc.matter_id && (
            <Link
              to={`/matters/${doc.matter_id}`}
              className="inline-flex min-w-0 max-w-[22rem] items-center gap-1 text-wine hover:underline"
              title={doc.matter_info?.title ?? doc.matter_code ?? undefined}
            >
              <Icon name="gavel" style={{ fontSize: 14 }} />
              <span className="truncate">{doc.matter_info?.title ?? doc.matter_code}</span>
            </Link>
          )}
          {docType && !/^uploaded$/i.test(docType) && <span className="truncate">{docType}</span>}
        </div>
        {!doc.record?.is_record && <CheckOutControl documentId={doc.document_id} part="notice" />}
        <ReaderNote documentId={doc.document_id} matter={!!doc.matter_id} owner={doc.author_name} />
      </div>

      <button
        type="button"
        className="inline-flex shrink-0 self-start rounded-md p-2 text-muted-foreground hover:bg-secondary"
        aria-label={rightOpen ? "Hide panel" : "Show panel"}
        onClick={onToggleRight}
      >
        <Icon name="right_panel_open" style={{ fontSize: 20 }} />
      </button>
      </div>

      {/* Its own row under the title; it wraps on a phone, so nothing (not even More) is hidden off the edge. */}
      <div className={cn("flex flex-wrap items-center gap-1.5 px-3 pb-2.5",
        // a narrow frame (the Word add-in pane) scrolls the row like a phone does
        compact ? "flex-nowrap overflow-x-auto [&>*]:shrink-0" : "sm:pl-14")} data-testid="document-actions">
        {/* What people come to a document to do. */}
        {doc.has_original && doc.can_download !== false && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              void downloadDocument(doc.document_id, openVersionId).catch((err) =>
                toast(err instanceof Error ? err.message : "The download failed"),
              )
            }
            data-testid="document-download"
          >
            <Icon name="download" style={{ fontSize: 16 }} /> Download
          </Button>
        )}
        {doc.has_original && doc.can_download !== false && (
          <PrepareToSend documentId={doc.document_id} title={doc.title} versionId={openVersionId} />
        )}
        {/* A record is kept exactly as it is: nothing to check out, no new version to add. */}
        {!doc.record?.is_record && (
          <CheckOutControl
            documentId={doc.document_id}
            onDownload={doc.has_original && doc.can_download !== false
              // Checked out to edit: with the Assistant on, a Word file knows which document it is (the Word pane; the server
              // stamps .docx files only).
              ? () => void downloadDocument(doc.document_id, undefined, surface.assistant).catch(() => undefined)
              : undefined}
          />
        )}
        {doc.matter_id && <ShareOutside documentId={doc.document_id} title={doc.title} sharedOutside={doc.shared_outside} />}

        {/* Keeping track of it, and what happens to it later. */}
        <span className="mx-1 hidden h-6 w-px bg-border sm:block" aria-hidden />
        <OversightHides documentId={doc.document_id}><FavouriteStar documentId={doc.document_id} on={!!doc.is_favourite} className="p-1" /></OversightHides>
        {/* Who can see it, and whether it is a record, stay in view; the rest is one step away in More. */}
        {doc.matter_id && <PrivacyControl documentId={doc.document_id} />}
        {doc.matter_id && <DocumentRecordControl documentId={doc.document_id} record={doc.record} />}
        <OversightHides documentId={doc.document_id}><DocumentMoreMenu doc={doc} onCompare={canReview && surface.word_editor ? onReview : undefined} /></OversightHides>
        {/* Edit leads the row (order-first), so it is never the button that wraps out of sight. */}
        {!surface.word_editor ? null : <IfCanEdit documentId={doc.document_id}><span className="order-first inline-flex">{/word|docx/i.test((doc.mime_type ?? "") + doc.title) ? (
          // A Word file has one Edit: the Word editor (tables, footnotes, tracked changes). The text-only editor stays
          // reachable for quick wording changes.
          <span className="inline-flex">
            {host ? (
              <Button size="sm" variant="outline" className="rounded-r-none" data-testid="document-write"
                onClick={() => host.openWordEditor(doc.document_id, doc.title)} title="Edit in Word: tables, headers, footnotes and tracked changes">
                <Icon name="edit_document" style={{ fontSize: 16 }} /> Edit
              </Button>
            ) : (
              <Button asChild size="sm" variant="outline" className="rounded-r-none" data-testid="document-write" title="Edit in Word: tables, headers, footnotes and tracked changes">
                <Link to={`/documents/${encodeURIComponent(doc.document_id)}/write`}>
                  <Icon name="edit_document" style={{ fontSize: 16 }} /> Edit
                </Link>
              </Button>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" className="rounded-l-none border-l-0 px-1.5" aria-label="Other ways to edit">
                  <Icon name="expand_more" style={{ fontSize: 16 }} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                <DropdownMenuItem asChild data-testid="document-edit">
                  <Link to={`/documents/${encodeURIComponent(doc.document_id)}/edit`}>
                    <Icon name="notes" style={{ fontSize: 16 }} /> Quick text edit (paragraphs only)
                  </Link>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </span>
        ) : (
          <Button asChild size="sm" variant="outline" data-testid="document-edit">
            <Link to={`/documents/${encodeURIComponent(doc.document_id)}/edit`}>
              <Icon name="edit_document" style={{ fontSize: 16 }} /> Edit
            </Link>
          </Button>
        )}</span></IfCanEdit>}
      </div>

      {/* Reader bar: moving through the pages shown below. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-border/70 bg-secondary/25 px-3 py-1.5" data-testid="document-reader-bar">
        <div className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={sectionLabel ?? undefined}>
          {sectionLabel ?? ""}
        </div>
      <div className="flex items-center gap-1" data-testid="document-page-nav">
          <span
            draggable
            onDragStart={(e) => startPageDrag(e, dragCurrent)}
            title={`Drag this ${unitLabel.toLowerCase()} to the Assistant`}
            role="img"
            aria-label={`Drag ${unitLabel.toLowerCase()} ${part} to the Assistant`}
            data-testid="page-handle"
            className="inline-flex h-9 cursor-grab items-center rounded-md px-1 text-muted-foreground hover:bg-secondary active:cursor-grabbing"
          >
            <GripVertical className="h-4 w-4" />
          </span>
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label={`Previous ${unitLabel.toLowerCase()}`}
            title={`Previous ${unitLabel.toLowerCase()} (← or Page Up; Home for the first)`}
            aria-keyshortcuts="ArrowLeft PageUp Home"
            disabled={part <= 1}
            onClick={onPrev}
          >
            <Icon name="chevron_left" style={{ fontSize: 20 }} />
          </Button>
          <div className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-sm">
            <span className="sr-only">{unitLabel}</span>
            <Input
              type="text"
              inputMode="numeric"
              aria-label={`${unitLabel} number`}
              value={draft}
              onChange={(e) => setDraft(e.target.value.replace(/[^\d]/g, ""))}
              onBlur={commit}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commit();
                }
              }}
              className="h-7 w-12 border-0 bg-transparent p-0 text-center shadow-none focus-visible:ring-0"
              data-testid="document-page-input"
            />
            <span className="text-muted-foreground">/ {unitTotal.toLocaleString()}</span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label={`Next ${unitLabel.toLowerCase()}`}
            title={`Next ${unitLabel.toLowerCase()} (→ or Page Down; End for the last)`}
            aria-keyshortcuts="ArrowRight PageDown End"
            disabled={part >= unitTotal}
            onClick={onNext}
          >
            <Icon name="chevron_right" style={{ fontSize: 20 }} />
          </Button>
          <Button type="button" variant="ghost" size="icon" aria-label="Find in document" title="Find in document (/)" aria-keyshortcuts="/" onClick={onOpenFind} data-testid="document-find">
            <Icon name="search" style={{ fontSize: 20 }} />
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={onOpenGo} title={`Go to a ${unitLabel.toLowerCase()} (G)`} aria-keyshortcuts="G" data-testid="document-go-to">
            Go to <kbd className="ml-1 hidden rounded border border-border bg-secondary px-1 font-mono-id text-[10px] leading-4 text-muted-foreground [@media(pointer:fine)]:inline">G</kbd>
          </Button>
        </div>

        {onViewMode && (
          <div className="inline-flex overflow-hidden rounded-md border border-border text-xs" role="tablist" aria-label="View" data-testid="document-view-mode">
            {(["pages", "text"] as const).map((m) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={viewMode === m}
                onClick={() => onViewMode(m)}
                data-testid={`document-view-${m}`}
                className={cn("px-2.5 py-1.5 font-medium capitalize", viewMode === m ? "bg-wine-soft text-wine" : "text-muted-foreground hover:bg-secondary")}
              >
                {m}
              </button>
            ))}
          </div>
        )}
      </div>
    </header>
  );
}

function ReaderCanvas({
  documentId,
  versionId,
  part,
  partSize,
  usePages,
  unitLabel,
  unitTotal,
  highlightChunk,
  highlightBlock,
  hasOriginal,
  layout = "text",
  onDownload,
}: {
  documentId: string;
  versionId?: string;
  part: number;
  partSize: number;
  usePages: boolean;
  unitLabel: string;
  unitTotal: number;
  highlightChunk?: string;
  highlightBlock?: string;
  hasOriginal?: boolean;
  layout?: ReaderLayout;
  onDownload?: () => void;
}) {
  const blocksQuery = useDocumentBlocks(documentId, versionId, {
    from: usePages ? 0 : (part - 1) * partSize,
    limit: usePages ? 200 : partSize,
    enabled: Boolean(versionId),
  });
  const chunkOffset = (part - 1) * partSize;
  const blockTotal = blocksQuery.data?.total ?? 0;
  const preferChunks = !versionId || (!blocksQuery.isPending && blockTotal === 0);
  const chunksQuery = useDocumentChunks(documentId, {
    offset: chunkOffset,
    limit: partSize,
    enabled: preferChunks,
  });

  const blocks = blocksQuery.data?.blocks ?? [];
  const pageBlocks = usePages ? blocks.filter((b) => (b.page_number ?? 1) === part) : blocks;
  const useBlockView = Boolean(versionId) && blockTotal > 0;
  // Typeset for reading (plan 29 W5): blocks keep their ids (anchors, comments, highlights); within a block, and across
  // the overlapping retrieval chunks, hard-wrapped lines become paragraphs, items and headings. Display only.
  type Shown =
    | { id: string; anchor: string; kind: "heading" | "para" | "item"; text: string; marker?: string }
    | { id: string; anchor: string; kind: "email"; headers: [string, string][] }
    | { id: string; anchor: string; kind: "sheet"; name?: string; rows: string[][] };
  // One source passage (a block, or the joined chunks) laid out as the file's kind reads: a message with its header,
  // a spreadsheet as tables, anything else as typeset text.
  const lay = (text: string, id: string, anchor: string, first: boolean, heading: boolean): Shown[] => {
    if (heading) return [{ id, anchor, kind: "heading", text: text.replace(/\s+/g, " ").trim() }];
    if (layout === "table") return sheets(text).map((sh, i) => ({ id: `${id}-${i}`, anchor, kind: "sheet" as const, name: sh.name, rows: sh.rows }));
    const mail = layout === "email" && first ? splitEmail(text) : null;
    const body = reflow(mail ? mail.body : text).map((p, i) => ({ ...p, id: `${id}-${i}`, anchor }));
    return mail ? [{ id: `${id}-h`, anchor, kind: "email" as const, headers: mail.headers }, ...body] : body;
  };
  const passages: Shown[] = useBlockView
    ? pageBlocks.flatMap((b, i) => lay(b.text, b.block_id, b.block_id, part === 1 && i === 0, b.block_type === "heading"))
    : (() => {
        const chunks = [...(chunksQuery.data?.chunks ?? [])].sort((a, b) => a.chunk_index - b.chunk_index);
        const first = chunks[0]?.chunk_id ?? "c";
        return lay(joinChunks(chunks.map((c) => c.text)), first, first, part === 1, false);
      })();

  const loading = useBlockView ? blocksQuery.isPending : chunksQuery.isPending;
  const highlightId = highlightBlock ?? highlightChunk;

  return (
    <section
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-secondary/30"
      data-testid="document-canvas"
      aria-label={`${unitLabel} ${part} of ${unitTotal}`}
    >
      <div className="min-h-0 flex-1 overflow-y-auto">
        <article lang="en" className="mx-auto my-6 max-w-[52rem] rounded-sm border border-border bg-card px-6 py-10 shadow-md sm:px-14 sm:py-16">
          {unitTotal > 1 && (
            <p className="mb-6 text-right text-xs text-muted-foreground">
              {unitLabel} {part.toLocaleString()} of {unitTotal.toLocaleString()}
            </p>
          )}

          {loading && <p className="text-sm text-muted-foreground">Loading…</p>}
          {!loading && passages.length === 0 && (
            <p className="text-sm text-muted-foreground">No text for this {unitLabel.toLowerCase()}.</p>
          )}
          {/* A rendering, not the file: say so, with the original one click away (plan 29, Goldfish review). */}
          <p className="-mt-3 mb-6 text-xs text-muted-foreground" data-testid="document-rendering-note">
            {layout === "table" ? "Shown as tables from the file's values." : layout === "email" ? "Shown as the message was filed." : "Shown as text from the record, laid out for reading."}{" "}
            {hasOriginal
              ? onDownload ? <button type="button" className="font-medium text-wine hover:underline" onClick={onDownload}>Open the original file</button> : "The original file is held."
              : "No original file is held for this document."}
          </p>
          <div className="document-page space-y-[0.9em] font-serif text-[15.5px] leading-[1.7] text-foreground/90" data-testid="document-body">
            {passages.map((p, i) => {
              const anchorHere = i === 0 || passages[i - 1].anchor !== p.anchor;
              const hit = p.anchor === highlightId;
              return (
                <div
                  key={p.id}
                  id={anchorHere ? `passage-${p.anchor}` : undefined}
                  ref={(el) => {
                    if (el && anchorHere && hit) el.scrollIntoView({ block: "center" });
                  }}
                  className={cn(hit && "-mx-3 rounded-md bg-wine-soft px-3 py-1")}
                >
                  {p.kind === "email" ? (
                    <dl className="mb-2 grid grid-cols-[4.5rem_1fr] gap-x-3 sm:grid-cols-[5.5rem_1fr] gap-y-1 border-b border-border pb-4 font-sans text-sm" data-testid="email-header">
                      {p.headers.map(([k, v], j) => (
                        <div key={j} className="contents">
                          <dt className="text-muted-foreground">{k}</dt>
                          <dd className={cn("min-w-0 break-words", k === "Subject" && "font-semibold text-ink")}>{v}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : p.kind === "sheet" ? (
                    <figure className="font-sans" data-testid="sheet-table">
                      {p.name && <figcaption className="mb-2 text-sm font-semibold text-ink">{p.name}</figcaption>}
                      <div className="overflow-x-auto rounded-sm border border-border">
                        <table className="w-full border-collapse text-[13px]">
                          <tbody>
                            {p.rows.map((r, ri) => (
                              <tr key={ri} className={cn(ri === 0 ? "bg-secondary font-semibold text-ink" : "border-t border-border")}>
                                {r.map((c, ci) => {
                                  const num = ri > 0 && /^-?[\d,.]+%?$/.test(c.trim());
                                  return (
                                    <td key={ci} className={cn("whitespace-nowrap px-3 py-1.5 align-top", num && "text-right tabular-nums", ci > 0 && "border-l border-border")}>{c}</td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </figure>
                  ) : p.kind === "heading" ? (
                    <h3 className={cn("pt-2 font-sans text-[15px] font-semibold text-ink", p.text === p.text.toUpperCase() && p.text.length < 40 && "text-center tracking-wide")}>{p.text}</h3>
                  ) : p.kind === "item" ? (
                    <p className="flex gap-3 text-justify [hyphens:auto]">
                      <span className="w-10 shrink-0 text-right tabular-nums">{p.marker}</span>
                      <span className="min-w-0 flex-1">{p.text}</span>
                    </p>
                  ) : (
                    <p className="whitespace-pre-line text-justify [hyphens:auto]">{p.text}</p>
                  )}
                </div>
              );
            })}
          </div>
        </article>
      </div>
    </section>
  );
}

function OutlineList({
  items,
  loading,
  currentPart,
  usePages,
  onJump,
}: {
  items: DocumentOutlineItem[];
  loading: boolean;
  currentPart: number;
  usePages: boolean;
  onJump: (item: DocumentOutlineItem) => void;
}) {
  if (loading) return <p className="p-4 text-xs text-muted-foreground">Loading outline…</p>;
  if (!items.length) {
    return (
      <p className="p-4 text-xs text-muted-foreground">
        Structure is not ready yet. Headings appear when this version has been processed.
      </p>
    );
  }
  return (
    <nav className="py-2" aria-label="Document outline" data-testid="document-outline">
      <div className="meta-label px-4 pb-2">Document structure</div>
      <ul className="space-y-0.5 px-2">
        {items.map((item, idx) => {
          // Only the section the reader is in: the last heading that starts on or before this page.
          const activeIdx = items.reduce((acc, it, i) => (unitOf(it, usePages) <= currentPart ? i : acc), -1);
          const active = idx === activeIdx;
          return (
            <li key={item.block_id}>
              <button
                type="button"
                onClick={() => onJump(item)}
                className={cn(
                  "w-full rounded-md px-2 py-1.5 text-left text-sm",
                  active ? "bg-wine-soft text-wine" : "hover:bg-secondary",
                )}
              >
                <div className="truncate font-medium">{outlineLabel(item)}</div>
                <div className="text-xs text-muted-foreground">
                  {usePages ? `Page ${item.page_number}` : `Part ${unitOf(item, false)}`}
                </div>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function ThumbnailList({
  total,
  current,
  unitLabel,
  onJump,
  dragOf,
}: {
  total: number;
  current: number;
  unitLabel: string;
  onJump: (n: number) => void;
  /** What dragging page n to the Assistant carries. */
  dragOf: (n: number) => PageDrag;
}) {
  const windowSize = 40;
  const start = Math.max(1, current - windowSize);
  const end = Math.min(total, current + windowSize);
  const items: number[] = [];
  for (let i = start; i <= end; i++) items.push(i);

  return (
    <div className="space-y-1 p-2" data-testid="document-thumbnails">
      <div className="meta-label px-2 pb-2">
        {unitLabel}s {start}–{end} of {total}
      </div>
      {start > 1 && (
        <button
          type="button"
          className="w-full py-1 text-xs text-wine"
          onClick={() => onJump(Math.max(1, start - windowSize))}
        >
          Earlier…
        </button>
      )}
      {items.map((n) => (
        <button
          key={n}
          type="button"
          draggable
          onDragStart={(e) => startPageDrag(e, dragOf(n))}
          title={`Drag ${unitLabel.toLowerCase()} ${n} to the Assistant`}
          data-testid="page-thumb"
          onClick={() => onJump(n)}
          className={cn(
            "flex w-full cursor-grab items-center gap-2 rounded-md border border-border px-2 py-2 text-left text-xs active:cursor-grabbing",
            n === current ? "border-wine bg-wine-soft text-wine" : "bg-card hover:bg-secondary",
          )}
        >
          <span className="flex h-10 w-8 items-center justify-center rounded border border-dashed border-border bg-secondary text-xs">
            {n}
          </span>
          {unitLabel} {n}
        </button>
      ))}
      {end < total && (
        <button
          type="button"
          className="w-full py-1 text-xs text-wine"
          onClick={() => onJump(Math.min(total, end + 1))}
        >
          Later…
        </button>
      )}
    </div>
  );
}

/** One quiet line for someone who can read the document but not change it, so a missing Edit is a rule, not a bug. */
function ReaderNote({ documentId, matter, owner }: { documentId: string; matter: boolean; owner?: string | null }) {
  const status = useCheckout(documentId);
  if (status.data?.oversight) {
    return (
      <p className="mt-1 flex items-start gap-1.5 text-xs text-muted-foreground" data-testid="document-oversight-line">
        <Icon name="policy" className="mt-px" style={{ fontSize: 14 }} aria-hidden />
        <span>
          {matter ? "This document is private to its owner." : `This is a private file in ${owner ? `${owner}'s` : "someone's"} library.`}{" "}
          You can read it only because you are in Risk &amp; compliance. Each time you open it is recorded in the audit log.
        </span>
      </p>
    );
  }
  if (!status.data || status.data.can_edit) return null;
  // Said once, small: the badge explains itself on hover or focus instead of a sentence on every visit (plan 29 W8).
  const why = matter ? "You can read this document. To change it, ask the matter's team for edit access." : "You can read this document; its owner has not given you edit access.";
  return (
    <span tabIndex={0} title={why} aria-label={`Read only. ${why}`} data-testid="document-access-line"
      className="mt-1 inline-flex w-fit items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
      <Icon name="visibility" style={{ fontSize: 13 }} aria-hidden /> Read only
    </span>
  );
}

/** The less used things you can do with a document: follow it, declare it a record, move it to the trash. */
function DocumentMoreMenu({ doc, onCompare }: { doc: DocumentDetail; onCompare?: () => void }) {
  // Someone else holds the check-out: no trash or record now (the server refuses both until it is checked in).
  const status = useCheckout(doc.document_id);
  const heldByOther = !!status.data?.checkout && !status.data.mine;
  const follow = useFollowToggle("document", doc.document_id, !!doc.following);
  const record = useRecordActions(doc.document_id, doc.matter_id ? doc.record : null);
  const canArchive = useCanArchive(doc.document_id, doc.matter_id);
  const [archiving, setArchiving] = useState(false);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" size="sm" variant="outline" aria-label="More actions for this document" data-testid="document-more">
            <Icon name="more_horiz" style={{ fontSize: 18 }} />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-72">
          {onCompare && (
            <DropdownMenuItem onSelect={onCompare} data-testid="document-review-changes">
              <Icon name="difference" style={{ fontSize: 16 }} />
              <span>Compare versions
                <span className="block text-xs font-normal text-muted-foreground">What changed between this version and the one before</span>
              </span>
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => void follow()} data-testid="follow-document">
            <Icon name={doc.following ? "notifications_active" : "notifications"} style={{ fontSize: 16 }} />
            <span>{doc.following ? "Stop following this document" : "Follow this document"}
              <span className="block text-xs font-normal text-muted-foreground">{doc.following ? "You are told what others do on it" : "Be told what others do on it, under Updates"}</span>
            </span>
          </DropdownMenuItem>
          {record.canDeclare && !heldByOther && (
            <DropdownMenuItem onSelect={() => void record.declare()} data-testid="document-declare-record">
              <Icon name="verified" style={{ fontSize: 16 }} />
              <span>Declare as a record…
                <span className="block text-xs font-normal text-muted-foreground">Keep it exactly as it is: no new versions, no trash</span>
              </span>
            </DropdownMenuItem>
          )}
          {canArchive && !doc.record?.is_record && !heldByOther && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => setArchiving(true)} className="text-destructive" data-testid="document-archive">
                <Icon name="delete" style={{ fontSize: 16 }} /> Move to trash…
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {canArchive && <ArchiveDocument documentId={doc.document_id} matterId={doc.matter_id} title={doc.title} open={archiving} onOpenChange={setArchiving} />}
    </>
  );
}

/** Edit buttons only for people who may change the document: a reader is never offered an edit that ends in "you can't". */
/** Risk reading someone's private file under oversight: no starring or following it into their own lists. */
function OversightHides({ documentId, children }: { documentId: string; children: ReactNode }) {
  return useCheckout(documentId).data?.oversight ? null : <>{children}</>;
}

function IfCanEdit({ documentId, children }: { documentId: string; children: ReactNode }) {
  const status = useCheckout(documentId);
  const held = status.data?.checkout;
  if (status.data?.can_edit && held && !status.data.mine) {
    // Someone else has it checked out: say so where Edit would be, instead of offering a save that will be refused.
    return (
      <span className="order-first inline-flex" title={`${held.name} has it checked out until ${formatDate(held.due_at)}. Edit once they check it in.`}>
        <Button size="sm" variant="outline" disabled data-testid="document-edit-blocked">
          <Icon name="lock" style={{ fontSize: 16 }} /> Edit
        </Button>
      </span>
    );
  }
  return status.data?.can_edit_now ?? status.data?.can_edit ? <>{children}</> : null;
}

/** Share outside the firm: offered to those who can edit the document (the server decides the rest). */
function ShareOutside({ documentId, title, sharedOutside }: { documentId: string; title: string; sharedOutside?: number }) {
  const status = useCheckout(documentId);
  return <ShareDocumentControl documentId={documentId} title={title} canShare={!!status.data?.can_edit} sharedOutside={sharedOutside} />;
}

/** The profile; who may change it follows who may edit the document. */
function ProfileInfo({ doc }: { doc: DocumentDetail }) {
  const status = useCheckout(doc.document_id);
  return <DocumentProfilePanel doc={doc} canEdit={!!status.data?.can_edit} />;
}

/** Related documents; who may change the links follows who may edit the document. */
function RelatedInfo({ documentId }: { documentId: string }) {
  const status = useCheckout(documentId);
  return <RelatedDocuments documentId={documentId} canEdit={!!status.data?.can_edit} />;
}

function InfoPanel({
  doc,
  openVersion,
  unitTotal,
  unitLabel,
}: {
  doc: DocumentDetail;
  openVersion?: DocVersion | DocumentDetail["current_version"];
  unitTotal: number;
  unitLabel: string;
}) {
  return (
    <div className="space-y-4 text-sm" data-testid="document-info">
      <ProfileInfo doc={doc} />
      <RelatedInfo documentId={doc.document_id} />
      {openVersion && (
        <div>
          <SectionLabel>This version</SectionLabel>
          <p className="mt-1">
            {versionText(openVersion).replace(/^v(\d+)$/, "Version $1")}
            {versionStateText(openVersion.version_status) ? `, ${versionStateText(openVersion.version_status)}` : ""}
          </p>
          <p className="text-xs text-muted-foreground">
            {[openVersion.author_name, openVersion.created_at ? formatDateTime(openVersion.created_at) : null,
              `${unitTotal.toLocaleString()} ${unitLabel.toLowerCase()}${unitTotal === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}
          </p>
          {"change_summary" in openVersion && openVersion.change_summary && !/^revision v?[\d.]+$/i.test(openVersion.change_summary) && (
            <p className="mt-2 text-xs text-muted-foreground">What changed: {openVersion.change_summary}</p>
          )}
        </div>
      )}
      <DocumentPlacesPanel documentId={doc.document_id} title={doc.title} />
    </div>
  );
}

function GoToDialog({
  open,
  onOpenChange,
  unitLabel,
  unitTotal,
  current,
  onGo,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  unitLabel: string;
  unitTotal: number;
  current: number;
  onGo: (n: number) => boolean;
}) {
  const [value, setValue] = useState(String(current));
  const [error, setError] = useState(false);
  useEffect(() => {
    if (open) {
      setValue(String(current));
      setError(false);
    }
  }, [open, current]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm" data-testid="document-go-dialog">
        <DialogHeader>
          <DialogTitle>Go to {unitLabel.toLowerCase()}</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            const n = Number(value);
            const ok = Number.isFinite(n) && onGo(Math.floor(n));
            setError(!ok);
          }}
        >
          <Input
            autoFocus
            inputMode="numeric"
            aria-label={`${unitLabel} number`}
            value={value}
            onChange={(e) => {
              setValue(e.target.value.replace(/[^\d]/g, ""));
              setError(false);
            }}
            data-testid="document-go-input"
          />
          <p className="text-xs text-muted-foreground">
            Enter a number from 1 to {unitTotal.toLocaleString()}.
          </p>
          {error && (
            <p className="text-xs text-destructive">That {unitLabel.toLowerCase()} is out of range.</p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit">Go</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Left/Right, Home/End move between a panel's tabs (one Tab stop for the strip). */
function moveBetweenTabs(e: React.KeyboardEvent<HTMLDivElement>) {
  const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=tab]"));
  const i = tabs.indexOf(document.activeElement as HTMLButtonElement);
  if (i < 0) return;
  const to = e.key === "ArrowRight" ? (i + 1) % tabs.length : e.key === "ArrowLeft" ? (i - 1 + tabs.length) % tabs.length
    : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : -1;
  if (to < 0) return;
  e.preventDefault();
  tabs[to].focus();
  tabs[to].click();
}

function RailTab({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      tabIndex={active ? 0 : -1}
      onClick={onClick}
      className={cn(
        "rounded-md px-2.5 py-1 text-xs font-medium",
        active ? "bg-secondary text-ink" : "text-muted-foreground hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

type ReaderLayout = "text" | "email" | "table";

/** How a file reads when shown as text: a message with its header, a spreadsheet as tables, the rest as a page. */
function readerLayout(mime?: string | null, title?: string | null): ReaderLayout {
  const m = (mime ?? "").toLowerCase();
  if (/rfc822|ms-outlook/.test(m) || /\.(eml|msg)$/i.test(title ?? "")) return "email";
  if (/csv|tab-separated|spreadsheetml|ms-excel/.test(m) || /\.(csv|tsv|xlsx?)$/i.test(title ?? "")) return "table";
  return "text";
}
