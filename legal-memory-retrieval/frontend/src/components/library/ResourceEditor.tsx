import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import type { Playbook, PlaybookAsk } from "@/api/playbooks";
import {
  KIND_LABEL, improveResource, tryResource,
  type Proposal, type TryResult, type WorkflowStepDef,
} from "@/api/library";
import { Markdown } from "@/components/chat/Markdown";
import { Field, fieldControl } from "@/components/common/Field";
import { Action, Chip, Icon } from "@/components/common/primitives";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { AsksEditor, DocPicks, InputsForm, StepsEditor, type DocPick } from "./parts";

export type EditableKind = "prompt" | "instructions" | "workflow";
export type Draft = {
  kind: EditableKind; title: string; summary: string; practice_area: string; jurisdiction: string
  when_to_use: string; body_md: string; asks: PlaybookAsk[]; steps: WorkflowStepDef[]; document_ids: DocPick[]
}

export const blankDraft = (kind: EditableKind): Draft => ({
  kind, title: "", summary: "", practice_area: "", jurisdiction: "", when_to_use: "", body_md: "", asks: [],
  steps: kind === "workflow" ? [{ type: "search", title: "Read the documents", instruction: "" },
                               { type: "analyze", title: "Analyze", instruction: "" },
                               { type: "review", title: "Lawyer review" }, { type: "output", title: "Final result" }] : [],
  document_ids: [],
});

export const draftFromProposal = (p: Proposal): Draft => ({
  kind: p.kind, title: p.title ?? "", summary: p.summary ?? "", practice_area: p.practice_area ?? "",
  jurisdiction: p.jurisdiction ?? "", when_to_use: p.when_to_use ?? "", body_md: p.body_md ?? "", asks: p.asks ?? [],
  steps: p.steps ?? [], document_ids: p.sources ?? [],
});

export const draftFromPlaybook = (p: Playbook & { steps?: WorkflowStepDef[]; when_to_use?: string | null }): Draft => ({
  kind: p.kind as EditableKind, title: p.title, summary: p.summary ?? "", practice_area: p.practice_area ?? "",
  jurisdiction: p.jurisdiction ?? "", when_to_use: p.when_to_use ?? "", body_md: p.body_md, asks: p.asks ?? [],
  steps: p.steps ?? [], document_ids: p.files ?? [],
});

const BODY_LABEL: Record<EditableKind, { label: string; hint: string; rows: number }> = {
  prompt: { label: "The prompt", rows: 8,
    hint: "Write the request as you would to a colleague. Put {{field}} where a value changes each time (add the question below)." },
  instructions: { label: "How to do it", rows: 14,
    hint: "The method, the firm's rules and what to avoid, the output you expect and how to check it. Plain English is fine." },
  workflow: { label: "What this workflow is for", rows: 3, hint: "One or two sentences; the steps below do the work." },
};

/** Write or change a prompt, skill or workflow. Improve with AI proposes; nothing changes until the person saves. */
export function ResourceEditor({ open, onOpenChange, initial, existing, rules, onSaved }: {
  open: boolean; onOpenChange: (o: boolean) => void; initial: Draft;
  existing?: { playbook_id: string; row_version: number } | null;
  rules?: Proposal["rules"];
  onSaved: (id: string) => void;
}) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [d, setD] = useState<Draft>(initial);
  const [saving, setSaving] = useState(false);
  const [improving, setImproving] = useState(false);
  const [improved, setImproved] = useState<Proposal | null>(null);
  const [kept, setKept] = useState<Set<number>>(() => new Set((rules ?? []).map((r, i) => (r.supported ? i : -1)).filter((i) => i >= 0)));
  const set = (patch: Partial<Draft>) => setD((x) => ({ ...x, ...patch }));

  const save = async () => {
    setSaving(true);
    try {
      const body = {
        kind: d.kind, title: d.title.trim(), summary: d.summary.trim() || null, practice_area: d.practice_area.trim() || null,
        jurisdiction: d.jurisdiction.trim() || null, when_to_use: d.when_to_use.trim() || null,
        body_md: d.body_md.trim() || (d.kind === "workflow" ? d.summary.trim() || d.title.trim() : ""),
        asks: d.asks.filter((a) => a.question.trim()), steps: d.kind === "workflow" ? d.steps : [],
        document_ids: d.document_ids.map((x) => x.document_id),
      };
      const saved = existing
        ? await apiFetch<Playbook>(`/api/playbooks/${encodeURIComponent(existing.playbook_id)}`,
          { method: "PATCH", body: JSON.stringify({ ...body, kind: undefined, row_version: existing.row_version }) })
        : await apiFetch<Playbook>("/api/playbooks", { method: "POST", body: JSON.stringify(body) });
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("playbooks") || q.queryKey.includes("playbook") });
      toast(existing ? `Saved as version ${saved.version}` : `${KIND_LABEL[d.kind]} saved to your library`);
      onSaved(saved.playbook_id);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setSaving(false);
    }
  };

  const improve = async () => {
    setImproving(true);
    try {
      setImproved(await improveResource({ kind: d.kind, title: d.title, summary: d.summary, when_to_use: d.when_to_use,
        body_md: d.body_md, asks: d.asks, steps: d.steps }));
    } catch (err) {
      toast(firmError(err));
    } finally {
      setImproving(false);
    }
  };

  const addRules = () => {
    const chosen = (rules ?? []).filter((_, i) => kept.has(i)).map((r) => `- ${r.rule}`);
    if (!chosen.length) return;
    set({ body_md: `${d.body_md.trim()}\n\n## Rules drawn from the approved examples\n${chosen.join("\n")}`.trim() });
    toast(`${chosen.length} rule${chosen.length === 1 ? "" : "s"} added to the instructions`);
  };

  const canSave = d.title.trim() && (d.kind === "workflow" ? d.steps.length > 0 : d.body_md.trim());
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-3xl" data-testid="resource-editor">
        <SheetHeader className="space-y-0 border-b border-border px-5 py-3 text-left">
          <SheetTitle className="font-display text-lg text-ink">
            {existing ? `Edit ${KIND_LABEL[d.kind].toLowerCase()}` : `New ${KIND_LABEL[d.kind].toLowerCase()}`}
          </SheetTitle>
          <p className="text-xs text-muted-foreground">
            Saved to your library, private to you until you share it. Every save keeps a version.
          </p>
        </SheetHeader>
        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name" className="sm:col-span-2">{(p) => <input {...p} className={fieldControl} value={d.title} onChange={(e) => set({ title: e.target.value })} data-testid="editor-title" />}</Field>
            <Field label="One-line description" className="sm:col-span-2">{(p) => <input {...p} className={fieldControl} value={d.summary} onChange={(e) => set({ summary: e.target.value })} />}</Field>
            <Field label="Practice area">{(p) => <input {...p} className={fieldControl} value={d.practice_area} placeholder="e.g. Commercial" onChange={(e) => set({ practice_area: e.target.value })} />}</Field>
            <Field label="Jurisdiction">{(p) => <input {...p} className={fieldControl} value={d.jurisdiction} placeholder="Any" onChange={(e) => set({ jurisdiction: e.target.value })} />}</Field>
            {d.kind === "instructions" && (
              <Field label="When to use it" hint="Which requests this skill is for. It helps the Assistant suggest it." className="sm:col-span-2">
                {(p) => <textarea {...p} rows={2} className={fieldControl} value={d.when_to_use} onChange={(e) => set({ when_to_use: e.target.value })} />}
              </Field>
            )}
          </div>

          <section>
            <div className="mb-1 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-ink">{BODY_LABEL[d.kind].label}</h3>
              <button type="button" disabled={improving || (!d.body_md.trim() && !d.steps.length)} onClick={() => void improve()}
                className="inline-flex items-center gap-1 text-xs font-medium text-wine hover:underline disabled:opacity-50" data-testid="editor-improve">
                <Icon name="auto_fix_high" style={{ fontSize: 16 }} /> {improving ? "Improving…" : "Improve with AI"}
              </button>
            </div>
            <p className="mb-1.5 text-xs text-muted-foreground">{BODY_LABEL[d.kind].hint}</p>
            <textarea className={cn(fieldControl, "font-[inherit]")} rows={BODY_LABEL[d.kind].rows} value={d.body_md}
              onChange={(e) => set({ body_md: e.target.value })} aria-label={BODY_LABEL[d.kind].label} data-testid="editor-body" />
            {improved && (
              <div className="mt-2 rounded-md border border-wine/40 bg-wine-soft/30 p-3" data-testid="editor-improved">
                <p className="text-sm font-medium text-ink">Suggested improvements</p>
                <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                  {(improved.changes ?? []).map((c) => <li key={c}>{c}</li>)}
                </ul>
                <details className="mt-2 text-xs"><summary className="cursor-pointer">See the improved text</summary>
                  <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded bg-card p-2 font-sans">{improved.body_md}</pre>
                </details>
                <div className="mt-2 flex gap-2">
                  <Action primary icon="check" testId="editor-improved-use" onClick={() => {
                    set({ body_md: improved.body_md ?? d.body_md, asks: improved.asks?.length ? improved.asks : d.asks,
                      steps: improved.steps?.length ? improved.steps : d.steps,
                      when_to_use: improved.when_to_use ?? d.when_to_use, summary: improved.summary ?? d.summary });
                    setImproved(null);
                  }}>Use the improved version</Action>
                  <Action onClick={() => setImproved(null)}>Keep mine</Action>
                </div>
              </div>
            )}
          </section>

          {rules && rules.length > 0 && (
            <section data-testid="editor-rules">
              <h3 className="text-sm font-semibold text-ink">Patterns found in the examples</h3>
              <p className="mb-2 text-xs text-muted-foreground">
                A pattern in past documents is not automatically the firm's standard. Tick the ones that are; each shows the
                words it rests on, checked against the documents.
              </p>
              <ul className="space-y-2">
                {rules.map((r, i) => (
                  <li key={i} className="rounded-md border border-border bg-card p-2.5 text-sm">
                    <label className="flex items-start gap-2">
                      <input type="checkbox" className="mt-1" checked={kept.has(i)}
                        onChange={(e) => setKept((s) => { const n = new Set(s); if (e.target.checked) n.add(i); else n.delete(i); return n; })} />
                      <span>
                        {r.rule}
                        {!r.supported && <Chip tone="wine" className="ml-2">No exact quotation found</Chip>}
                      </span>
                    </label>
                    {r.evidence.map((e, k) => (
                      <p key={k} className="ml-6 mt-1 text-xs text-muted-foreground">
                        <Icon name={e.verified ? "verified" : "help"} style={{ fontSize: 13 }} className={e.verified ? "text-accent-foreground" : ""} />{" "}
                        “{e.quote}” — {e.document}
                      </p>
                    ))}
                  </li>
                ))}
              </ul>
              <Action icon="playlist_add" className="mt-2" onClick={addRules} testId="editor-add-rules">Add ticked rules to the instructions</Action>
            </section>
          )}

          <section>
            <h3 className="mb-1 text-sm font-semibold text-ink">{d.kind === "workflow" ? "Inputs it collects when it starts" : "Questions to ask when it runs"}</h3>
            <AsksEditor value={d.asks} onChange={(asks) => set({ asks })} body={d.kind === "prompt" ? d.body_md : undefined} />
          </section>

          {d.kind === "workflow" && (
            <section>
              <h3 className="mb-1 text-sm font-semibold text-ink">Steps</h3>
              <StepsEditor value={d.steps} onChange={(steps) => set({ steps })} asks={d.asks} />
            </section>
          )}

          {d.kind === "instructions" && (
            <section>
              <h3 className="mb-1 text-sm font-semibold text-ink">Supporting documents</h3>
              <p className="mb-1.5 text-xs text-muted-foreground">Playbooks, guides or approved templates it should follow. People who cannot open a document will not see it.</p>
              <DocPicks value={d.document_ids} onChange={(document_ids) => set({ document_ids })} />
            </section>
          )}

          {d.kind !== "workflow" && <TryPanel draft={d} />}
        </div>
        <div className="flex items-center justify-between border-t border-border px-5 py-3">
          <span className="text-xs text-muted-foreground">{existing ? "Saving makes a new version; earlier ones stay in its history." : ""}</span>
          <div className="flex gap-2">
            <Action onClick={() => onOpenChange(false)}>Cancel</Action>
            <Action primary icon="save" disabled={!canSave || saving} onClick={() => void save()} testId="editor-save">{saving ? "Saving…" : "Save"}</Action>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}

/** Try a prompt or skill on an example with the Assistant's writer and checks, before saving or sharing it. */
function TryPanel({ draft }: { draft: Draft }) {
  const { toast } = useApp();
  const [open, setOpen] = useState(false);
  const [request, setRequest] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [docs, setDocs] = useState<Record<string, DocPick[]>>({});
  const [extra, setExtra] = useState<DocPick[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TryResult | null>(null);
  const go = async () => {
    setBusy(true);
    try {
      const v: Record<string, string> = { ...values };
      for (const [k, d] of Object.entries(docs)) v[k] = d.map((x) => x.title).join(", ");
      const ids = [...Object.values(docs).flat(), ...extra].map((x) => x.document_id);
      setResult(await tryResource({ kind: draft.kind as "prompt" | "instructions", body_md: draft.body_md, request, values: v,
        document_ids: [...new Set(ids)] }));
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="rounded-md border border-border" data-testid="editor-try">
      <button type="button" onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between px-3 py-2 text-left">
        <span className="text-sm font-semibold text-ink"><Icon name="science" style={{ fontSize: 16 }} /> Try it on an example</span>
        <Icon name={open ? "expand_less" : "expand_more"} />
      </button>
      {open && (
        <div className="space-y-3 border-t border-border p-3">
          {draft.kind === "prompt" ? (
            <InputsForm asks={draft.asks} values={values} docs={docs} onValue={(id, v) => setValues((x) => ({ ...x, [id]: v }))}
              onDocs={(id, d) => setDocs((x) => ({ ...x, [id]: d }))} />
          ) : (
            <textarea className={fieldControl} rows={2} value={request} placeholder="An example request, e.g. Review the liability clause in this agreement"
              onChange={(e) => setRequest(e.target.value)} aria-label="Example request" />
          )}
          <div>
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Documents to try it on</span>
            <DocPicks value={extra} onChange={setExtra} />
          </div>
          <Action primary icon="play_arrow" disabled={busy || !draft.body_md.trim()} onClick={() => void go()} testId="editor-try-go">
            {busy ? "Running…" : "Try it"}
          </Action>
          {result && (
            <div className="space-y-2 text-sm" data-testid="editor-try-result">
              <p className="text-xs text-muted-foreground">Sent: “{result.request.slice(0, 300)}{result.request.length > 300 ? "…" : ""}”</p>
              {result.missing_values.length > 0 && <p className="text-xs text-amber-700">Not filled in: {result.missing_values.join(", ")}</p>}
              <div className="rounded-md bg-background p-3"><Markdown text={result.text} /></div>
              <p className="text-xs text-muted-foreground">
                Read: {result.sources.length ? result.sources.map((s) => s.title).join("; ") : "no documents"}.{" "}
                {result.problems_left.length ? `Checks still flag: ${result.problems_left.join(" ")}`
                  : result.repaired ? "The checks found problems and the answer was corrected once." : "The checks found no problems."}
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
