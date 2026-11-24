import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { can, useMyAccess } from "@/api/access";
import { firmError } from "@/api/firm";
import {
  archivePlaybook, duplicatePlaybook, pinPlaybook, playbookVersions, publishPlaybook, reviewPlaybook, sharePlaybook,
  usePlaybook, type Playbook,
} from "@/api/playbooks";
import {
  KIND_ICON, KIND_LABEL, STEP_LABEL, compareVersions, recordUse, restoreVersion,
  type LibraryItem, type WorkflowStepDef,
} from "@/api/library";
import { Markdown } from "@/components/chat/Markdown";
import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { fieldControl } from "@/components/common/Field";
import { PersonPicker } from "@/components/common/PersonPicker";
import { Action, Chip, Icon } from "@/components/common/primitives";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

type Full = Playbook & { steps?: WorkflowStepDef[]; when_to_use?: string | null };

export const SCOPE_LABEL = (i: Pick<LibraryItem, "source" | "shared_with_me">) =>
  i.source === "shipped" ? "Built in" : i.source === "firm" ? "Firm" : i.shared_with_me ? "Shared with me" : "Private";

export function ReviewChip({ review }: { review: LibraryItem["review"] }) {
  if (review.status === "approved") return <Chip tone="accent"><Icon name="verified" style={{ fontSize: 13 }} />&nbsp;Lawyer approved</Chip>;
  if (review.status === "changes_requested") return <Chip tone="wine">Changes requested</Chip>;
  if (review.status === "changed_since_review") return <Chip>Changed since approval</Chip>;
  return <Chip>Not reviewed</Chip>;
}

/** One prompt, skill or workflow: what it does, what it asks, how it runs, who can use it, and its versions. */
export function ResourceSheet({ item, open, onOpenChange, onUse, onEdit }: {
  item: LibraryItem | null; open: boolean; onOpenChange: (o: boolean) => void;
  onUse: (item: LibraryItem, full: Full | null) => void;
  onEdit: (full: Full) => void;
}) {
  const { toast } = useApp();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const askReason = useAskReason();
  const access = useMyAccess();
  const pb = usePlaybook(item && !item.builtin_workflow ? item.playbook_id : null);
  const p = (pb.data as Full | undefined) ?? null;
  const [versions, setVersions] = useState<{ version: number; title: string; saved_at: string }[] | null>(null);
  const [cmp, setCmp] = useState<{ a: number; b: number; lines: string[]; changed: string[] } | null>(null);
  const [sharing, setSharing] = useState(false);
  const [person, setPerson] = useState<string | null>(null);
  const [level, setLevel] = useState<"view" | "edit">("view");
  if (!item) return null;
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("playbooks") || q.queryKey.includes("playbook") });
  const act = async (fn: () => Promise<unknown>, done: string) => {
    try { await fn(); toast(done); await refresh(); } catch (err) { toast(firmError(err)); }
  };
  const level_ = p?.my_level ?? item.my_level;
  const canEdit = !item.builtin_workflow && item.source !== "shipped" && (level_ === "edit" || level_ === "manage");
  const steps = (p?.steps ?? item.steps ?? []) as WorkflowStepDef[];
  const kindLabel = KIND_LABEL[item.kind];
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-2xl" data-testid="resource-sheet">
        <SheetHeader className="space-y-1 border-b border-border px-5 py-4 text-left">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Icon name={KIND_ICON[item.kind]} style={{ fontSize: 16 }} className="text-wine" /> {kindLabel}
            <span>·</span>{SCOPE_LABEL(item)}{!item.builtin_workflow && <><span>·</span>version {p?.version ?? item.version}</>}
          </div>
          <SheetTitle className="font-display text-xl text-ink">{item.title}</SheetTitle>
          {item.summary && <p className="text-sm text-muted-foreground">{item.summary}</p>}
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            {!item.builtin_workflow && <ReviewChip review={p?.review ?? item.review} />}
            {item.practice_area && <Chip>{item.practice_area}</Chip>}
            {item.jurisdiction && <Chip>{item.jurisdiction}</Chip>}
            {item.owner_name && <Chip>By {item.owner_name}</Chip>}
            {item.use_count > 0 && <Chip>Used {item.use_count}×</Chip>}
          </div>
          <div className="flex flex-wrap gap-2 pt-2">
            <Action primary icon={item.kind === "workflow" ? "play_arrow" : "send"} onClick={() => onUse(item, p)} testId="sheet-use">
              {item.kind === "workflow" ? "Run workflow" : item.kind === "prompt" ? "Use prompt" : item.kind === "columns" ? "Start a review" : "Use in Assistant"}
            </Action>
            {canEdit && p && <Action icon="edit" onClick={() => onEdit(p)} testId="sheet-edit">Edit</Action>}
            {!item.builtin_workflow && (
              <Action icon="content_copy" testId="sheet-duplicate"
                onClick={() => void act(() => duplicatePlaybook(item.playbook_id), "A copy is in your library; changes to the original will be offered to it")}>
                Duplicate
              </Action>
            )}
            {!item.builtin_workflow && (
              <Action icon={item.pinned ? "star" : "star_outline"} testId="sheet-pin"
                onClick={() => void act(() => pinPlaybook(item.playbook_id, !item.pinned), item.pinned ? "Removed from favourites" : "Added to favourites")}>
                {item.pinned ? "Favourite" : "Add to favourites"}
              </Action>
            )}
          </div>
        </SheetHeader>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4 text-sm">
          {p?.update_available && (
            <div className="rounded-md border border-wine/40 bg-wine-soft/30 p-3 text-sm">
              “{p.update_available.origin_title}” has a newer version ({p.update_available.to_version}). Your copy keeps working as it is
              until you choose to take the update (from the original's history).
            </div>
          )}
          {(p?.when_to_use ?? item.when_to_use) && (
            <section><h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">When to use it</h3><p>{p?.when_to_use ?? item.when_to_use}</p></section>
          )}
          {(p?.asks ?? item.asks).length > 0 && (
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">It asks for</h3>
              <ul className="list-disc space-y-0.5 pl-5">{(p?.asks ?? item.asks).map((a) => <li key={a.id}>{a.question}{a.kind === "documents" && <span className="text-muted-foreground"> (documents)</span>}</li>)}</ul>
            </section>
          )}
          {item.kind === "workflow" && (
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Steps</h3>
              <ol className="space-y-1.5">
                {steps.map((s, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-wine-soft text-[11px] font-semibold text-wine">{i + 1}</span>
                    <span><span className="font-medium">{s.title}</span> <span className="text-xs text-muted-foreground">· {STEP_LABEL[s.type]?.label ?? s.type}</span>
                      {s.instruction && <span className="block text-xs text-muted-foreground">{s.instruction}</span>}</span>
                  </li>
                ))}
              </ol>
            </section>
          )}
          {p && p.body_md && item.kind !== "workflow" && (
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{item.kind === "prompt" ? "The prompt" : "Instructions"}</h3>
              <div className="max-h-80 overflow-y-auto rounded-md border border-border bg-card px-3"><Markdown text={p.body_md} /></div>
            </section>
          )}
          {p && p.positions.length > 0 && (
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Firm positions</h3>
              <ul className="space-y-1">{p.positions.map((x) => <li key={x.topic}><span className="font-medium">{x.topic}:</span> {x.standard}</li>)}</ul>
            </section>
          )}
          {p && p.files.length > 0 && (
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Supporting documents</h3>
              <ul>{p.files.map((f) => <li key={f.document_id}><button type="button" className="text-wine hover:underline" onClick={() => navigate(`/documents/${f.document_id}`)}>{f.title}</button></li>)}</ul>
              <p className="mt-1 text-xs text-muted-foreground">Only documents you can open are listed.</p>
            </section>
          )}

          {p && (
            <section className="space-y-2 border-t border-border pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Sharing and approval</h3>
              <p className="text-muted-foreground">
                {p.source === "firm" ? "Everyone in the firm can use it; people who publish for the firm maintain it."
                  : p.source === "shipped" ? "Built into Precentis. Duplicate it to make your own version."
                    : p.shares.length ? `Shared with ${p.shares.map((s) => `${s.name ?? s.principal_id} (${s.level})`).join(", ")}.` : "Private to you."}
              </p>
              <div className="flex flex-wrap gap-2">
                {p.source === "personal" && p.my_level === "manage" && (
                  <Action icon="share" onClick={() => setSharing((s) => !s)} testId="sheet-share">Share</Action>
                )}
                {p.source === "personal" && p.my_level === "manage" && can(access.data, "km.publish") && (
                  <Action icon="public" testId="sheet-publish" onClick={() => void (async () => {
                    if (await confirm({ title: "Publish for the whole firm?", description: "Everyone in the firm will be able to use it. People who publish for the firm can change it.", confirmLabel: "Publish" }))
                      await act(() => publishPlaybook(p.playbook_id), "Published to the firm library");
                  })()}>Publish to the firm</Action>
                )}
                {p.source !== "shipped" && <Action icon="fact_check" testId="sheet-approve" onClick={() => void act(() => reviewPlaybook(p.playbook_id, "approved", ""), `Version ${p.version} approved`)}>Approve this version</Action>}
                {p.source !== "shipped" && <Action icon="rate_review" onClick={() => void (async () => {
                  const note = await askReason({ title: "Request changes", label: "What should change", confirmLabel: "Send" });
                  if (note) await act(() => reviewPlaybook(p.playbook_id, "changes_requested", note), "Changes requested");
                })()}>Request changes</Action>}
              </div>
              {sharing && (
                <div className="flex flex-wrap items-end gap-2 rounded-md border border-border p-2.5">
                  <div className="min-w-[220px] flex-1"><PersonPicker value={person} onChange={(id) => setPerson(id)} label="Person" /></div>
                  <select className={cn(fieldControl, "w-32")} value={level} onChange={(e) => setLevel(e.target.value as "view" | "edit")} aria-label="Access">
                    <option value="view">Can use</option><option value="edit">Can edit</option>
                  </select>
                  <Action primary disabled={!person} onClick={() => person && void act(() => sharePlaybook(p.playbook_id, { principal_type: "member", principal_id: person, level }), "Shared")}>Share</Action>
                </div>
              )}
            </section>
          )}

          {p && (
            <section className="space-y-2 border-t border-border pt-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Versions</h3>
                {!versions && <button type="button" className="text-xs text-wine hover:underline" data-testid="sheet-versions"
                  onClick={() => void playbookVersions(p.playbook_id).then((r) => setVersions(r.items)).catch((e) => toast(firmError(e)))}>Show history</button>}
              </div>
              {versions && (
                <ul className="space-y-1" data-testid="sheet-version-list">
                  {versions.map((v) => (
                    <li key={v.version} className="flex flex-wrap items-center gap-x-2 text-xs">
                      <span className="font-medium">Version {v.version}</span>
                      <span className="text-muted-foreground">{new Date(v.saved_at).toLocaleString()}</span>
                      {v.version !== p.version && (
                        <>
                          <button type="button" className="text-wine hover:underline" onClick={() => void compareVersions(p.playbook_id, v.version, p.version)
                            .then((r) => setCmp({ a: v.version, b: p.version, lines: r.instructions, changed: Object.keys(r.changed) }))
                            .catch((e) => toast(firmError(e)))}>Compare with current</button>
                          {canEdit && <button type="button" className="text-wine hover:underline" onClick={() => void (async () => {
                            if (await confirm({ title: `Restore version ${v.version}?`, description: "It becomes the current version; nothing is lost.", confirmLabel: "Restore" }))
                              await act(() => restoreVersion(p.playbook_id, v.version), `Version ${v.version} restored as a new version`);
                          })()}>Restore</button>}
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {cmp && (
                <div className="rounded-md border border-border bg-card p-2" data-testid="sheet-compare">
                  <p className="mb-1 text-xs text-muted-foreground">Version {cmp.a} → {cmp.b}{cmp.changed.length ? ` · also changed: ${cmp.changed.join(", ")}` : ""}</p>
                  <pre className="max-h-64 overflow-auto whitespace-pre-wrap text-xs">
                    {cmp.lines.length ? cmp.lines.map((l, i) => (
                      <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "bg-emerald-50 text-emerald-900" : l.startsWith("-") && !l.startsWith("---") ? "bg-rose-50 text-rose-900" : "text-muted-foreground"}>{l}</div>
                    )) : "The instructions are the same."}
                  </pre>
                </div>
              )}
            </section>
          )}

          {p && p.my_level === "manage" && p.source !== "shipped" && (
            <div className="border-t border-border pt-4">
              <button type="button" className="text-xs text-destructive hover:underline" onClick={() => void (async () => {
                if (await confirm({ title: `Archive “${p.title}”?`, description: "It leaves the library. Runs and answers that used it keep their record.", confirmLabel: "Archive", destructive: true })) {
                  await act(() => archivePlaybook(p.playbook_id), "Archived");
                  onOpenChange(false);
                }
              })()}>Archive</button>
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

export { recordUse };
