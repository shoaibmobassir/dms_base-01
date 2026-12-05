import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useCheckout } from "@/api/checkout";
import { useAskReason } from "@/components/common/Confirm";
import { Fragment, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { lockVersion, setOfficial, unlockVersion } from "@/api/checkout";
import {
  compareDocxUrl,
  compareVersions,
  editErrorMessage,
  getBlame,
  listCommits,
  purgeVersion,
  restoreVersion,
  type BlameParagraph,
  type Commit,
} from "@/api/editor";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { VersionDiff } from "@/components/document-workspace/VersionDiff";
import { useDocumentPlaces } from "@/api/workspaces";
import { useApp } from "@/context/AppContext";
import { formatDate, formatDateTime, versionText } from "@/lib/format";
import { cn } from "@/lib/utils";

const KIND: Record<string, string> = {
  editor: "Edit",
  upload: "Upload",
  import: "Original text",
  restore: "Restore",
  review: "Review",
  assistant: "Assistant",
  copy: "Copy",
};

const sizeChange = (delta: number | null) =>
  delta === null || delta === 0 ? null : `${delta > 0 ? "+" : "−"}${Math.abs(delta).toLocaleString()} chars`;

/** Consecutive versions made by one piece of work (one Assistant turn), newest first, as runs: [[v16, v15, v14], [v13]]. */
function revisionRuns(rows: Commit[]): Commit[][] {
  const runs: Commit[][] = [];
  for (const c of rows) {
    const last = runs[runs.length - 1];
    if (last && c.revision_group && last[0].revision_group === c.revision_group) last.push(c);
    else runs.push([c]);
  }
  return runs;
}

/**
 * The document's versions as a commit log: what each one says it did, who made it, how much it changed. A version's
 * changes are shown against the one before it; any version can be made current again (as a new version, so the log is
 * never rewritten).
 */
export function HistoryPanel({
  documentId,
  openVersionId,
  onOpen,
  reviewNonce = 0,
}: {
  /** Changes each time "Review changes" is pressed: open what the current version changed. */
  reviewNonce?: number;
  documentId: string;
  openVersionId?: string;
  onOpen: (versionId: string) => void;
}) {
  const { identityKey } = useApp();
  const commits = useQuery({
    queryKey: [identityKey, "doc-commits", documentId],
    queryFn: () => listCommits(documentId),
    enabled: Boolean(identityKey),
    refetchOnWindowFocus: "always",
  });
  const [changes, setChanges] = useState<Commit | null>(null);
  const [restoring, setRestoring] = useState<Commit | null>(null);
  const [purging, setPurging] = useState<Commit | null>(null);
  const places = useDocumentPlaces(documentId);
  const canManage = places.data?.my_level === "manage";
  // Changing history needs edit rights and nobody else holding the check-out (the server refuses otherwise).
  const status = useCheckout(documentId);
  const canEdit = (canManage || places.data?.my_level === "edit") && (status.data?.can_edit_now ?? true);
  const { toast } = useApp();
  const askReason = useAskReason();
  const queryClient = useQueryClient();
  const mark = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "doc-commits", documentId] });
      toast(done);
    } catch (err) {
      toast(editErrorMessage(err));
    }
  };
  const lock = async (c: Commit) => {
    if (c.locked_at) {
      const why = await askReason({ title: `Unlock version ${c.version_number}?`, description: "It can then be deleted again. The reason is recorded in the audit trail.", confirmLabel: "Unlock", destructive: false });
      if (why) void mark(() => unlockVersion(documentId, c.version_id, why), `Version ${c.version_number} unlocked`);
    } else {
      void mark(() => lockVersion(documentId, c.version_id, ""), `Version ${c.version_number} locked: it cannot be deleted`);
    }
  };
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const rows = commits.data ?? [];
  const head = rows.find((c) => c.is_current);
  useEffect(() => {
    if (reviewNonce > 0 && head?.parent_version_id) setChanges(head);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reviewNonce, head?.version_id]);

  if (commits.isPending) return <p className="text-xs text-muted-foreground">Loading history…</p>;
  if (commits.isError) return <p className="text-xs text-destructive">The history could not be loaded.</p>;
  if (!rows.length) {
    return <p className="text-xs text-muted-foreground">Single unversioned text — upload a file to start a version history.</p>;
  }

  return (
    <div data-testid="document-versions">
      <SectionLabel>History</SectionLabel>
      <ol className="mt-3 space-y-2" data-testid="commit-log">
        {revisionRuns(rows).map(([top, ...earlier]) => {
          // A version is never rewritten, so one Assistant turn can make several; they read as one entry until opened.
          const open = expanded.has(top.version_id) || earlier.some((c) => c.version_id === openVersionId);
          const toggle = earlier.length > 0 && (
            <button type="button" className="mt-1.5 text-xs text-muted-foreground hover:underline" data-testid="commit-group-toggle"
              aria-expanded={open}
              onClick={() => setExpanded((s) => {
                const next = new Set(s);
                if (next.has(top.version_id)) next.delete(top.version_id); else next.add(top.version_id);
                return next;
              })}>
              {open ? "Hide" : "Show"} {earlier.length} earlier step{earlier.length === 1 ? "" : "s"} from this turn
              {` (versions ${earlier[earlier.length - 1].version_number}–${top.version_number})`}
            </button>
          );
          return (
            <Fragment key={top.version_id}>
              {renderCommit(top, toggle)}
              {open && earlier.map((c) => renderCommit(c, null, true))}
            </Fragment>
          );
        })}
      </ol>

      {changes && <ChangesDialog documentId={documentId} commit={changes} onClose={() => setChanges(null)} />}
      {purging && <PurgeDialog documentId={documentId} target={purging} onClose={() => setPurging(null)} />}
      {restoring && head && (
        <RestoreDialog documentId={documentId} target={restoring} head={head} onClose={() => setRestoring(null)}
          onDone={(versionId) => { setRestoring(null); onOpen(versionId); }} />
      )}
    </div>
  );

  function renderCommit(c: Commit, extra: ReactNode, nested = false) {
    return c.deleted ? (
          <li key={c.version_id} data-testid="commit-deleted" data-version={c.version_number}
            className={cn("rounded-md border border-dashed border-border px-3 py-2 text-sm text-muted-foreground", nested && "ml-4")}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium line-through">{versionText(c)}</span>
              <span className="rounded bg-secondary px-1.5 py-0.5 text-xs">Deleted</span>
            </div>
            <p className="mt-1 text-xs">
              Content deleted{c.deleted_by_name ? ` by ${c.deleted_by_name}` : ""}{c.delete_reason ? ` — ${c.delete_reason}` : ""}. It cannot be
              opened, compared or restored.
            </p>
            {extra}
          </li>
        ) : (
          <li key={c.version_id} data-testid="commit" data-version={c.version_number}
            className={cn("rounded-md border px-3 py-2 text-sm", nested && "ml-4", c.version_id === openVersionId ? "border-border bg-wine-soft" : "border-transparent hover:bg-secondary")}>
            <div className="flex items-center justify-between gap-2">
              <button type="button" className="font-medium hover:underline" onClick={() => onOpen(c.version_id)}>
                {versionText(c)}
              </button>
              <span className="flex items-center gap-1.5">
                <span className="rounded bg-secondary px-1.5 py-0.5 text-xs text-muted-foreground">
                  {/* Versions the system made (text recognised from a scan) read differently from people's saves. */}
                  {/recovered from scanned|text recognition|ocr/i.test(c.message ?? "") ? "Automatic" : KIND[c.kind] ?? c.kind}
                </span>
                {c.is_official && <span className="rounded bg-wine-soft px-1.5 py-0.5 text-xs font-semibold text-wine" data-testid="commit-official">Official</span>}
                {c.locked_at && (
                  <Icon name="lock" className="text-muted-foreground" style={{ fontSize: 13 }} data-testid="commit-locked"
                    aria-label={`Locked${c.locked_by_name ? ` by ${c.locked_by_name}` : ""}`} />
                )}
                {c.is_current && <span className="text-xs font-semibold text-wine" data-testid="commit-current">Current</span>}
              </span>
            </div>
            {c.message && <p className="mt-1 line-clamp-3 text-xs" data-testid="commit-message">{c.message}</p>}
            {c.copied_from && (
              <p className="mt-1 text-xs text-muted-foreground" data-testid="commit-copied-from">
                {"hidden" in c.copied_from ? "Copied from a document you cannot open" : (
                  <>Copied from{" "}
                    <Link to={`/documents/${encodeURIComponent(c.copied_from.document_id)}`} className="underline">
                      {[c.copied_from.matter, c.copied_from.title].filter(Boolean).join(" · ") || c.copied_from.document_id}
                      {c.copied_from.version_number ? ` v${c.copied_from.version_number}` : ""}
                    </Link>
                  </>
                )}
              </p>
            )}
            <div className="mt-1 text-xs text-muted-foreground">
              {[c.author_name, formatDate(c.created_at), sizeChange(c.chars_delta)].filter(Boolean).join(" · ")}
            </div>
            <div className="mt-1.5 flex items-center gap-1.5">
              {c.parent_version_id && (
                <Button size="sm" variant="outline" className="h-8 px-2.5 text-xs" onClick={() => setChanges(c)} data-testid="commit-changes">
                  What changed
                </Button>
              )}
              {/* The rarer actions, one step away: restore, official, lock, delete. */}
              {(canEdit || canManage) && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button size="sm" variant="ghost" className="h-8 w-8 p-0" aria-label={`More for ${versionText(c)}`} data-testid="commit-more">
                      <Icon name="more_horiz" style={{ fontSize: 18 }} />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start" className="w-64">
                    {!c.is_current && head && canEdit && (
                      <DropdownMenuItem onSelect={() => setRestoring(c)} data-testid="commit-restore">
                        <Icon name="history" style={{ fontSize: 16 }} /> Restore this version…
                      </DropdownMenuItem>
                    )}
                    {canEdit && (
                      <DropdownMenuItem data-testid="commit-official-toggle"
                        onSelect={() => void mark(() => setOfficial(documentId, c.is_official ? null : c.version_id),
                          c.is_official ? "No official version now" : `Version ${c.version_number} is the official version`)}>
                        <Icon name="verified" style={{ fontSize: 16 }} />
                        <span>{c.is_official ? "No longer the official version" : "Mark as the official version"}
                          <span className="block text-xs font-normal text-muted-foreground">The version the matter relies on</span></span>
                      </DropdownMenuItem>
                    )}
                    {canManage && (
                      <DropdownMenuItem onSelect={() => void lock(c)} data-testid="commit-lock-toggle">
                        <Icon name={c.locked_at ? "lock_open" : "lock"} style={{ fontSize: 16 }} />
                        <span>{c.locked_at ? "Unlock" : "Lock this version"}
                          <span className="block text-xs font-normal text-muted-foreground">{c.locked_at ? "It may be deleted again" : "Keep it exactly as it is"}</span></span>
                      </DropdownMenuItem>
                    )}
                    {!c.is_current && canManage && !c.locked_at && (
                      <DropdownMenuItem onSelect={() => setPurging(c)} className="text-destructive" data-testid="commit-purge">
                        <Icon name="delete" style={{ fontSize: 16 }} /> Delete this version…
                      </DropdownMenuItem>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
            {extra}
          </li>
        );
  }
}

function ChangesDialog({ documentId, commit, onClose }: { documentId: string; commit: Commit; onClose: () => void }) {
  const { identityKey } = useApp();
  const [tab, setTab] = useState<"changes" | "blame">("changes");
  const parent = commit.parent_version_id as string;
  const diff = useQuery({
    queryKey: [identityKey, "doc-diff", documentId, parent, commit.version_id],
    queryFn: () => compareVersions(documentId, parent, commit.version_id),
    enabled: Boolean(identityKey),
  });
  const blame = useQuery({
    queryKey: [identityKey, "doc-blame", documentId, commit.version_id],
    queryFn: () => getBlame(documentId, commit.version_id),
    enabled: Boolean(identityKey) && tab === "blame",
  });
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] max-w-3xl overflow-hidden" data-testid="changes-dialog">
        <DialogHeader>
          <DialogTitle>
            Version {commit.version_number} · {KIND[commit.kind] ?? commit.kind}
          </DialogTitle>
          <DialogDescription>
            {[commit.author_name, formatDateTime(commit.created_at)].filter(Boolean).join(" · ")}
            {diff.data ? ` · compared with version ${diff.data.from.version_number}` : ""}
          </DialogDescription>
        </DialogHeader>
        {commit.message && <p className="text-sm">{commit.message}</p>}
        <div className="flex items-center gap-1 border-b border-border text-xs" role="tablist">
          {([["changes", "Changes"], ["blame", "Who wrote what"]] as const).map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)} data-testid={`changes-tab-${k}`}
              className={cn("rounded-t px-3 py-1.5", tab === k ? "border-b-2 border-wine font-medium" : "text-muted-foreground hover:bg-secondary")}>
              {label}
            </button>
          ))}
          <a className="ml-auto pb-1 text-muted-foreground hover:text-foreground hover:underline" data-testid="changes-redline"
            href={compareDocxUrl(documentId, parent, commit.version_id)}>
            <Icon name="download" style={{ fontSize: 14, verticalAlign: "-2px" }} /> Redline (.docx)
          </a>
        </div>
        <div className="min-h-0 overflow-y-auto pr-1" style={{ maxHeight: "55vh" }}>
          {tab === "changes" ? (
            diff.isPending ? <p className="text-sm text-muted-foreground">Comparing…</p>
              : diff.isError ? <p className="text-sm text-destructive">{editErrorMessage(diff.error)}</p>
              : <VersionDiff result={diff.data} />
          ) : blame.isPending ? <p className="text-sm text-muted-foreground">Working out who wrote what…</p>
            : blame.isError ? <p className="text-sm text-destructive">{editErrorMessage(blame.error)}</p>
            : <Blame paragraphs={blame.data.paragraphs} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Paragraphs with the version and person that last changed each; the label is shown where the owner changes. */
function Blame({ paragraphs }: { paragraphs: BlameParagraph[] }) {
  return (
    <div className="space-y-1" data-testid="blame">
      {paragraphs.map((p, i) => {
        const first = i === 0 || paragraphs[i - 1].version_id !== p.version_id;
        return (
          <div key={p.pid} className="grid grid-cols-[150px_minmax(0,1fr)] gap-3 text-sm" data-testid="blame-row" data-version={p.version_number}>
            <div className="pt-0.5 text-xs text-muted-foreground">
              {first && (
                <>
                  <span className="font-medium text-foreground">{p.before_window ? `before v${p.version_number}` : `v${p.version_number}`}</span>
                  <br />{p.author}<br />{p.at ? formatDate(p.at) : ""}
                </>
              )}
            </div>
            <p className={cn("border-l-2 pl-3 leading-relaxed", first ? "border-wine/50" : "border-border")}>{p.text}</p>
          </div>
        );
      })}
    </div>
  );
}

function RestoreDialog({ documentId, target, head, onClose, onDone }: {
  documentId: string;
  target: Commit;
  head: Commit;
  onClose: () => void;
  onDone: (versionId: string) => void;
}) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const restore = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await restoreVersion(documentId, { version_id: target.version_id, base_version_id: head.version_id, note: note.trim() || undefined });
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(documentId) });
      toast(`Restored version ${out.restored_version_number} as version ${out.version_number}`);
      onDone(out.version_id);
    } catch (err) {
      setError(editErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="restore-dialog">
        <DialogHeader>
          <DialogTitle>Restore version {target.version_number}?</DialogTitle>
          <DialogDescription>
            It becomes the current version as a new version {head.version_number + 1}. Version {head.version_number} and everything
            before it stay in the history.
          </DialogDescription>
        </DialogHeader>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} placeholder="Why? (optional)"
          className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-ring"
          data-testid="restore-note" />
        {error && <p className="text-sm text-destructive" data-testid="restore-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button size="sm" onClick={() => void restore()} disabled={busy} data-testid="restore-confirm">
            {busy ? "Restoring…" : "Restore"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Delete an earlier version's content for good (a client's instruction, a file that should never have been filed). */
function PurgeDialog({ documentId, target, onClose }: { documentId: string; target: Commit; onClose: () => void }) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const purge = async () => {
    setBusy(true);
    setError(null);
    try {
      await purgeVersion(documentId, target.version_id, reason.trim());
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(documentId) });
      toast(`Version ${target.version_number} deleted`);
      onClose();
    } catch (err) {
      setError(editErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="purge-dialog">
        <DialogHeader>
          <DialogTitle>Delete version {target.version_number} for good?</DialogTitle>
          <DialogDescription>
            Its text, file, comments and search index are removed and cannot be brought back. The history keeps an entry saying
            who deleted it and why. Other versions are not affected.
          </DialogDescription>
        </DialogHeader>
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={500} placeholder="Why is it being deleted?"
          className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-sm outline-none focus:ring-2 focus:ring-ring"
          data-testid="purge-reason" />
        {error && <p className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="destructive" size="sm" onClick={() => void purge()} disabled={busy || reason.trim().length < 3} data-testid="purge-confirm">
            {busy ? "Deleting…" : "Delete version"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
