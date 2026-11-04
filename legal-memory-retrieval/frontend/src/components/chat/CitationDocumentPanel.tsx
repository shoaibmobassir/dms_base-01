import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Download, ExternalLink, FileText, X } from "lucide-react";
import { apiFetch, authHeaders } from "@/api/client";
import type { Citation } from "@/api/types";
import type { LocateResult, ViewerTarget } from "@/components/viewer/DocumentViewer";
import { findQuoteInText, firstPage } from "@/components/viewer/findQuote";
import { cn } from "@/lib/utils";

// pdf.js is large: load the viewer the first time a document is opened.
const DocumentViewer = lazy(() => import("@/components/viewer/DocumentViewer").then((m) => ({ default: m.DocumentViewer })));

// ── what the panel shows ──────────────────────────────────────────────────────

export type SourceQuote = { page: number | null; quote: string; verified?: boolean | null };

/** A document to show beside the chat, optionally with passages to highlight. */
export type PanelSource = {
  documentId: string;
  title?: string;
  label: string;
  quotes: SourceQuote[];
  startAt?: number;
  /** Generated files are not firm documents: no workspace link. */
  generated?: boolean;
  /** Changes on every open so repeat clicks re-run the jump. */
  nonce: number;
  /** The version the quotes come from. Without it the current version is shown. */
  versionId?: string;
  versionNumber?: number;
};

function quotesOf(c: Citation): SourceQuote[] {
  const raw = Array.isArray(c.quotes) ? (c.quotes as Record<string, unknown>[]) : [];
  const list = raw
    .filter((q) => typeof q?.quote === "string" && (q.quote as string).trim())
    .map((q) => ({
      page: firstPage(q.page),
      quote: String(q.quote),
      verified: (q.verification as { verified?: boolean } | undefined)?.verified ?? null,
    }));
  if (list.length) return list;
  const single = typeof c.quote === "string" ? c.quote : typeof c.snippet === "string" ? c.snippet : "";
  return single ? [{ page: firstPage(c.page), quote: single, verified: typeof c.verified === "boolean" ? c.verified : null }] : [];
}

export function sourceFromCitation(c: Citation, nonce: number): PanelSource | null {
  const documentId = String(c.document_id ?? "");
  if (!documentId) return null;
  return {
    documentId,
    title: typeof c.title === "string" ? c.title : undefined,
    label: c.ref != null ? `Source [${String(c.ref)}]` : "Cited passage",
    quotes: quotesOf(c),
    nonce,
    versionId: typeof c.version_id === "string" && c.version_id ? c.version_id : undefined,
    versionNumber: typeof c.version_number === "number" ? c.version_number : undefined,
  };
}

/** Quote text for display: page-break markers become ellipses, stray wrapping quote marks go. */
export function displayQuote(text: string): string {
  return text
    .replace(/\[\[PAGE_BREAK\]\]/g, " … ")
    .trim()
    .replace(/^["“”]+(?=["“])/, "")
    .replace(/(?<=["”])["“”]+$/, "");
}

type DocText = {
  document_id: string;
  title: string;
  text: string;
  pages?: { page: number; text: string }[];
};

// ── panel ─────────────────────────────────────────────────────────────────────

type Status = { tone: "ok" | "warn" | "muted"; text: string } | null;

/** `onClose` adds a close button; leave it out when the host provides its own. */
export function CitationDocumentPanel({ source, onClose }: { source: PanelSource; onClose?: () => void }) {
  const { documentId, quotes, versionId } = source;
  // Every request names the cited version, so a citation keeps opening the words it quoted after newer versions.
  const pinned = versionId ? `?version_id=${encodeURIComponent(versionId)}` : "";
  const newer = useNewerVersion(documentId, versionId);
  // A spreadsheet rendered as PDF pages clips and runs cells together ("consideratconsiderat3886000"); its extracted
  // text has every cell whole. Spreadsheets open as a table built from that text, with the cited row marked.
  const tabular = isTabular(source.title);
  // A web page the Assistant read (plan 38): its saved snapshot, as text, with the live address beside it.
  const web = documentId.startsWith("WEB-");
  // A US opinion the Assistant read from CourtListener (plan 38): kept as read, with whose opinion it is.
  const opinion = documentId.startsWith("AS-");
  const [active, setActive] = useState(source.startAt ?? 0);
  const [view, setView] = useState<"pages" | "text">(tabular || web || opinion ? "text" : "pages");
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>(null);
  // Where the quote was actually found: a passage that starts on page 1 can hold the cited words on page 2.
  const [foundPage, setFoundPage] = useState<number | null>(null);
  const [jump, setJump] = useState(0);
  const [quoteOpen, setQuoteOpen] = useState(false);

  useEffect(() => {
    setActive(source.startAt ?? 0);
    setUnavailable(null);
    setView(tabular || web || opinion ? "text" : "pages");
    setStatus(null);
    setFoundPage(null);
    setJump((n) => n + 1);
    setQuoteOpen(false);
  }, [source.nonce, source.startAt, documentId, tabular, web]);

  useEffect(() => setFoundPage(null), [active]);

  const quote = quotes[active] ?? null;
  const target: ViewerTarget | null = useMemo(
    () => (quote ? { page: quote.page, quote: quote.quote, nonce: source.nonce * 1000 + active * 10 + jump } : null),
    [quote, source.nonce, active, jump],
  );

  const onLocate = (r: LocateResult) => {
    setFoundPage(r.found ? r.page : null);
    // "Closest match": the page text differs a little from the extracted text (line breaks, clipped cells), and only
    // the words that line up with the quote are marked.
    if (r.found && tabular) setStatus({ tone: "ok", text: "The cited row is highlighted." });
    else if (r.found) setStatus({ tone: "ok", text: `Highlighted on page ${r.page}${r.exact ? "" : " (closest match)"}.` });
    else setStatus({ tone: "warn", text: r.page ? `These words were not found in the page text. Showing page ${r.page}.` : "These words were not found in the page text." });
  };

  const download = async () => {
    const res = await fetch(`/api/documents/${encodeURIComponent(documentId)}/download${pinned}`, { headers: authHeaders() });
    if (!res.ok) return;
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = source.title ?? documentId;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  };

  return (
    <aside className="flex h-full min-h-0 flex-col bg-card" data-testid="citation-document-panel">
      <header className="flex items-start justify-between gap-3 border-b border-border px-3 py-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            <FileText className="h-3.5 w-3.5 text-muted-foreground" />
            {source.label}
            {!tabular && (foundPage ?? quote?.page) && (
              <span className="font-mono normal-case">· page {foundPage ?? quote?.page}</span>
            )}
          </div>
          <h2 className="mt-0.5 truncate font-display text-sm font-normal text-ink" title={source.title ?? documentId}>
            {source.title ?? documentId}
          </h2>
        </div>
        <div className="flex shrink-0 items-center gap-0.5">
          {!web && (
            <IconButton label="Download original" onClick={() => void download()}>
              <Download className="h-4 w-4" />
            </IconButton>
          )}
          {!source.generated && !web && (
            <Link
              to={`/documents/${encodeURIComponent(documentId)}${versionId ? `?version=${encodeURIComponent(versionId)}` : ""}`}
              title="Open in document workspace"
              className="mr-1 inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-xs font-medium text-foreground hover:bg-secondary"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              Open in workspace
            </Link>
          )}
          {onClose && (
            <IconButton label="Close document" onClick={onClose}>
              <X className="h-4 w-4" />
            </IconButton>
          )}
        </div>
      </header>

      {web && <WebSnapshotBanner snapshotId={documentId} />}
      {opinion && <WebSnapshotBanner snapshotId={documentId} url={`/api/caselaw/us/snapshots/${encodeURIComponent(documentId)}`} />}

      {newer && (
        <p className="flex items-center gap-1 border-b border-border bg-secondary px-3 py-1.5 text-xs text-muted-foreground" data-testid="panel-older-version">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            Quoted from version {source.versionNumber ?? "an earlier version"}. A newer version (v{newer}) exists;{" "}
            <Link to={`/documents/${encodeURIComponent(documentId)}`} className="underline">open the current version</Link>.
          </span>
        </p>
      )}

      {quote && (
        <div className="space-y-1.5 border-b border-border px-3 py-2">
          <div className="flex items-center gap-2">
            <blockquote
              className={cn(
                "flex-1 cursor-pointer border-l-2 border-warning/60 pl-2 text-[12px] italic text-muted-foreground",
                !quoteOpen && "line-clamp-2",
              )}
              title={quoteOpen ? "Show less" : "Show the whole quote"}
              onClick={() => setQuoteOpen((v) => !v)}
              data-testid="panel-quote"
            >
              {displayQuote(quote.quote)}
            </blockquote>
            {quotes.length > 1 && (
              <div className="flex shrink-0 items-center gap-0.5 text-xs text-muted-foreground" data-testid="panel-quote-switcher">
                <IconButton label="Previous quote" disabled={active === 0} onClick={() => setActive((i) => i - 1)}>
                  <ChevronLeft className="h-3.5 w-3.5" />
                </IconButton>
                <span className="font-mono">
                  {active + 1}/{quotes.length}
                </span>
                <IconButton label="Next quote" disabled={active >= quotes.length - 1} onClick={() => setActive((i) => i + 1)}>
                  <ChevronRight className="h-3.5 w-3.5" />
                </IconButton>
              </div>
            )}
          </div>
          {quote.verified === false && (
            <p className="flex items-center gap-1 text-xs font-medium text-warning-ink" data-testid="panel-unverified">
              <AlertTriangle className="h-3.5 w-3.5" />
              Not confirmed: this quote was not found word-for-word in the document text.
            </p>
          )}
          {status && (
            <p
              className={cn(
                "flex items-center gap-1 text-xs",
                status.tone === "ok" ? "text-success-ink" : "text-muted-foreground",
              )}
              data-testid="panel-locate-status"
            >
              {status.tone === "ok" ? <CheckCircle2 className="h-3.5 w-3.5" /> : <AlertTriangle className="h-3.5 w-3.5" />}
              {status.text}
            </p>
          )}
        </div>
      )}

      {web || opinion ? null : unavailable ? (
        <p className="border-b border-border px-3 py-1.5 text-xs text-muted-foreground" data-testid="panel-text-only">
          Page view isn't available for this file. Showing its text.
        </p>
      ) : (
      <div className="flex items-center gap-1 border-b border-border px-3 py-1.5">
        {(["pages", "text"] as const).map((v) => (
          <button
            key={v}
            type="button"
            onClick={() => setView(v)}
            data-testid={`panel-view-${v}`}
            className={cn(
              "rounded-md px-2 py-0.5 text-xs disabled:opacity-40",
              view === v ? "bg-secondary font-medium text-ink" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {v === "pages" ? "Pages" : tabular ? "Table" : "Text"}
          </button>
        ))}
      </div>
      )}

      <div className="min-h-0 flex-1">
        {view === "pages" && !unavailable ? (
          <Suspense fallback={<p className="p-6 text-sm text-muted-foreground">Loading the viewer…</p>}>
          <DocumentViewer
            src={`/api/documents/${encodeURIComponent(documentId)}/render${pinned}`}
            wordsUrl={(page) => `/api/documents/${encodeURIComponent(documentId)}/pages/${page}/words${pinned}`}
            target={target}
            onLocate={onLocate}
            onUnavailable={(reason) => {
              setUnavailable(reason);
              setView("text");
            }}
          />
          </Suspense>
        ) : (
          <TextView
            documentId={documentId}
            versionId={versionId}
            quote={quote}
            table={tabular}
            onLocate={onLocate}
            url={web ? `/api/web/snapshots/${encodeURIComponent(documentId)}`
              : opinion ? `/api/caselaw/us/snapshots/${encodeURIComponent(documentId)}` : undefined}
          />
        )}
      </div>
    </aside>
  );
}

function IconButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
      className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-30"
    >
      {children}
    </button>
  );
}

// ── text view: extracted text by page, with the quote marked ──────────────────

/** Spreadsheets and delimited files: shown as a table from their extracted text. */
export function isTabular(title?: string): boolean {
  return /\.(xlsx|xlsm|xls|csv|tsv|ods)$/i.test(title ?? "");
}

/** Cells of one line of extracted table text: tab-separated, "a | b", or a CSV record (quoted cells kept whole). */
export function cellsOf(line: string): string[] | null {
  if (line.includes("\t")) return line.split("\t");
  if (line.includes(" | ")) return line.split(" | ");
  if ((line.match(/,/g) ?? []).length >= 2) {
    const cells: string[] = [];
    let cell = "";
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        if (quoted && line[i + 1] === '"') {
          cell += '"';
          i++;
        } else quoted = !quoted;
      } else if (ch === "," && !quoted) {
        cells.push(cell);
        cell = "";
      } else cell += ch;
    }
    cells.push(cell);
    return cells;
  }
  return null;
}

type Located = { found: boolean; page: number | null; exact: boolean };

/** The current version's number when it is not ``versionId`` (a newer version exists), else null. */
type WebSnapshot = { final_url: string; publisher: string; fetched_at: string; official: boolean; label: string };

/** What a web citation rests on: the page as the Assistant read it, who published it, when, and the live page. */
function WebSnapshotBanner({ snapshotId, url }: { snapshotId: string; url?: string }) {
  const [snap, setSnap] = useState<WebSnapshot | null>(null);
  useEffect(() => {
    let cancelled = false;
    apiFetch<WebSnapshot>(url ?? `/api/web/snapshots/${encodeURIComponent(snapshotId)}`)
      .then((d) => !cancelled && setSnap(d))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [snapshotId, url]);
  if (!snap) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border bg-secondary/60 px-3 py-1.5 text-xs" data-testid="panel-web-snapshot">
      <span className={cn("font-semibold", snap.official ? "text-success-ink" : "text-warning-ink")}>{snap.label}</span>
      <span className="text-muted-foreground">
        {snap.publisher} · read {new Date(snap.fetched_at).toLocaleString()} · showing the page as read
      </span>
      <a href={snap.final_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 underline">
        <ExternalLink className="h-3 w-3" /> Open live page
      </a>
    </div>
  );
}

function useNewerVersion(documentId: string, versionId?: string): number | null {
  const [newer, setNewer] = useState<number | null>(null);
  useEffect(() => {
    setNewer(null);
    if (!versionId) return;
    let cancelled = false;
    apiFetch<{ current_version_id?: string | null; current_version?: { version_number?: number | null } | null }>(
      `/api/documents/${encodeURIComponent(documentId)}?lean=true&track=false`,
    )
      .then((d) => {
        if (!cancelled && d.current_version_id && d.current_version_id !== versionId) {
          setNewer(d.current_version?.version_number ?? null);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [documentId, versionId]);
  return newer;
}

function TextView({
  documentId,
  versionId,
  quote,
  table = false,
  onLocate,
  url,
}: {
  documentId: string;
  versionId?: string;
  quote: SourceQuote | null;
  table?: boolean;
  onLocate?: (r: Located) => void;
  /** Where the text comes from, when it is not a firm document (a web snapshot). */
  url?: string;
}) {
  const [doc, setDoc] = useState<DocText | null>(null);
  const [error, setError] = useState<string | null>(null);
  const markRef = useRef<HTMLElement>(null);

  useEffect(() => {
    let cancelled = false;
    setDoc(null);
    setError(null);
    apiFetch<DocText>(url ?? `/api/documents/${encodeURIComponent(documentId)}/text${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ""}`)
      .then((d) => !cancelled && setDoc(d))
      .catch((err: unknown) => !cancelled && setError(err instanceof Error ? err.message : "Could not open this document."));
    return () => {
      cancelled = true;
    };
  }, [documentId, versionId, url]);

  const pages = useMemo(() => {
    if (!doc) return [];
    return doc.pages?.length ? doc.pages : [{ page: 1, text: doc.text }];
  }, [doc]);

  // Mark the first page whose text contains the quote, preferring the cited page.
  const hit = useMemo(() => {
    if (!quote?.quote) return null;
    const ordered = [...pages].sort((a, b) => (a.page === quote.page ? -1 : b.page === quote.page ? 1 : a.page - b.page));
    for (const p of ordered) {
      const found = findQuoteInText(p.text, quote.quote);
      if (found) return { page: p.page, ...found };
    }
    return null;
  }, [pages, quote]);

  const report = useRef(onLocate);
  report.current = onLocate;
  useEffect(() => {
    if (!doc || !quote?.quote) return;
    report.current?.(hit ? { found: true, page: hit.page, exact: hit.exact } : { found: false, page: quote.page, exact: false });
    markRef.current?.scrollIntoView({ block: "center" });
  }, [doc, hit, quote]);

  if (error) return <p className="p-4 text-sm text-destructive">{error}</p>;
  if (!doc) return <p className="p-4 text-sm text-muted-foreground">Loading the document text…</p>;
  if (pages.every((p) => !p.text?.trim())) {
    return (
      <p className="p-4 text-sm text-muted-foreground" data-testid="panel-no-text">
        No text has been extracted from this document yet. Download the original to read it.
      </p>
    );
  }

  return (
    <div className="h-full overflow-y-auto bg-muted/40 px-4 py-4" data-testid="panel-text-view">
      {quote?.quote && !hit && (
        <p className="mb-3 text-xs text-muted-foreground">The quoted words were not found as a continuous passage.</p>
      )}
      <div className={cn("mx-auto space-y-3", table ? "max-w-none" : "max-w-[70ch]")}>
        {pages.map((p) => (
          <article key={p.page} className="rounded-md border border-border bg-background px-4 py-3 text-[13.5px] leading-[1.7] text-foreground/90">
            {pages.length > 1 && (
              <div className="mb-1.5 font-mono text-xs uppercase tracking-wider text-muted-foreground">
                {table ? "Sheet" : "Page"} {p.page}
              </div>
            )}
            {table ? (
              <TableText text={p.text} hit={hit?.page === p.page ? hit : null} markRef={markRef} />
            ) : hit?.page === p.page ? (
              <p className="whitespace-pre-wrap">
                {p.text.slice(0, hit.start)}
                <mark ref={markRef} data-testid="citation-highlight" className="rounded-sm bg-highlight px-0.5 text-ink">
                  {p.text.slice(hit.start, hit.end)}
                </mark>
                {p.text.slice(hit.end)}
              </p>
            ) : (
              <p className="whitespace-pre-wrap">{p.text}</p>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}

/**
 * Extracted spreadsheet text as a table. Rows are the text's lines; a line that is not a row (a sheet title) is shown
 * as a caption. The rows the cited quote falls in are marked.
 */
function TableText({
  text,
  hit,
  markRef,
}: {
  text: string;
  hit: { start: number; end: number } | null;
  markRef: React.RefObject<HTMLElement | null>;
}) {
  const lines: { text: string; start: number; end: number; cells: string[] | null }[] = [];
  let pos = 0;
  for (const line of text.split("\n")) {
    lines.push({ text: line, start: pos, end: pos + line.length, cells: line.trim() ? cellsOf(line) : null });
    pos += line.length + 1;
  }
  const width = Math.max(1, ...lines.map((l) => l.cells?.length ?? 0));
  let marked = false;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[12.5px]">
        <tbody>
          {lines.map((l, i) => {
            if (!l.text.trim()) return null;
            const inHit = !!hit && l.start < hit.end && l.end > hit.start;
            const ref = inHit && !marked ? ((marked = true), markRef as React.RefObject<HTMLTableRowElement>) : undefined;
            if (!l.cells) {
              return (
                <tr key={i} ref={ref} className={cn(inHit && "bg-highlight")} data-testid={inHit ? "citation-highlight" : undefined}>
                  <td colSpan={width} className="px-2 pb-1 pt-2 font-medium text-ink">{l.text.trim()}</td>
                </tr>
              );
            }
            return (
              <tr
                key={i}
                ref={ref}
                className={cn("border-t border-border/70", inHit && "bg-highlight text-ink")}
                data-testid={inHit ? "citation-highlight" : undefined}
              >
                {Array.from({ length: width }, (_, c) => (
                  <td key={c} className="px-2 py-1 align-top">{l.cells![c] ?? ""}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
