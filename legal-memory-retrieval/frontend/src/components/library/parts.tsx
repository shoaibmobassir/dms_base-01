import { useState } from "react";
import type { PlaybookAsk } from "@/api/playbooks";
import { usePlaybooks } from "@/api/playbooks";
import { STEP_LABEL, type StepKind, type WorkflowStepDef } from "@/api/library";
import { DocumentPicker } from "@/components/chat/DocumentPicker";
import { fieldControl } from "@/components/common/Field";
import { Icon } from "@/components/common/primitives";
import { cn } from "@/lib/utils";

export type DocPick = { document_id: string; title: string };

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);

/** Chosen firm documents, with a button that opens the document picker. */
export function DocPicks({ value, onChange, label = "Choose documents", max = 6, testId }: {
  value: DocPick[]; onChange: (docs: DocPick[]) => void; label?: string; max?: number; testId?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid={testId}>
      {value.map((d) => (
        <span key={d.document_id} className="inline-flex items-center gap-1 rounded-full bg-secondary px-2.5 py-0.5 text-xs">
          <Icon name="description" style={{ fontSize: 14 }} />
          <span className="max-w-[220px] truncate">{d.title}</span>
          <button type="button" aria-label={`Remove ${d.title}`} className="text-muted-foreground hover:text-foreground"
            onClick={() => onChange(value.filter((x) => x.document_id !== d.document_id))}>
            <Icon name="close" style={{ fontSize: 14 }} />
          </button>
        </span>
      ))}
      {value.length < max && (
        <button type="button" onClick={() => setOpen(true)}
          className="inline-flex items-center gap-1 rounded-full border border-dashed border-border px-2.5 py-0.5 text-xs text-muted-foreground hover:border-wine/50 hover:text-foreground">
          <Icon name="add" style={{ fontSize: 14 }} /> {label}
        </button>
      )}
      <DocumentPicker open={open} onOpenChange={setOpen} selected={value.map((d) => d.document_id)}
        onPick={(doc) => {
          if (value.some((d) => d.document_id === doc.document_id)) {
            onChange(value.filter((d) => d.document_id !== doc.document_id));
          } else if (value.length < max) {
            onChange([...value, { document_id: doc.document_id, title: doc.title }]);
          }
        }} />
    </div>
  );
}

/** The questions a prompt, skill or workflow asks before it runs (its input fields). */
export function AsksEditor({ value, onChange, body }: {
  value: PlaybookAsk[]; onChange: (asks: PlaybookAsk[]) => void; body?: string;
}) {
  const used = new Set([...(body ?? "").matchAll(/\{\{\s*([a-z][a-z0-9_]{0,39})\s*\}\}/g)].map((m) => m[1]));
  const set = (i: number, patch: Partial<PlaybookAsk>) => onChange(value.map((a, k) => (k === i ? { ...a, ...patch } : a)));
  return (
    <div className="space-y-2" data-testid="asks-editor">
      {value.length === 0 && (
        <p className="text-xs text-muted-foreground">No questions. Add one for anything that changes from matter to matter.</p>
      )}
      {value.map((a, i) => (
        <div key={i} className="rounded-md border border-border bg-card p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <input className={cn(fieldControl, "min-w-[200px] flex-1")} value={a.question} placeholder="The question, e.g. Which jurisdiction?"
              aria-label={`Question ${i + 1}`}
              onChange={(e) => set(i, { question: e.target.value, id: a.id && a.id !== slug(a.question) ? a.id : slug(e.target.value) })} />
            <select className={cn(fieldControl, "w-36")} value={a.kind} aria-label={`Answer type for question ${i + 1}`}
              onChange={(e) => set(i, { kind: e.target.value as PlaybookAsk["kind"] })}>
              <option value="text">Text</option>
              <option value="choice">A choice</option>
              <option value="documents">Documents</option>
            </select>
            <button type="button" aria-label={`Remove question ${i + 1}`} className="text-muted-foreground hover:text-destructive"
              onClick={() => onChange(value.filter((_, k) => k !== i))}>
              <Icon name="delete" style={{ fontSize: 18 }} />
            </button>
          </div>
          {a.kind === "choice" && (
            <input className={cn(fieldControl, "mt-2")} placeholder="Options, separated by commas" aria-label={`Options for question ${i + 1}`}
              value={(a.options ?? []).join(", ")}
              onChange={(e) => set(i, { options: e.target.value.split(",").map((o) => o.trim()).filter(Boolean) })} />
          )}
          <p className="mt-1.5 text-[11px] text-muted-foreground">
            Use it in the text as <code className="rounded bg-secondary px-1">{`{{${a.id || slug(a.question) || "field"}}}`}</code>
            {body !== undefined && a.id && !used.has(a.id) && <span className="ml-2 text-amber-700">not used in the text yet</span>}
          </p>
        </div>
      ))}
      <button type="button" className="inline-flex items-center gap-1 text-xs font-medium text-wine hover:underline"
        onClick={() => onChange([...value, { id: "", question: "", kind: "text" }])}>
        <Icon name="add" style={{ fontSize: 16 }} /> Add a question
      </button>
    </div>
  );
}

/** A workflow's steps, in order: kind, title, instruction (and the skill or input document it uses). */
export function StepsEditor({ value, onChange, asks }: {
  value: WorkflowStepDef[]; onChange: (steps: WorkflowStepDef[]) => void; asks: PlaybookAsk[];
}) {
  const skills = usePlaybooks({ kind: "instructions" });
  const docAsks = asks.filter((a) => a.kind === "documents");
  const set = (i: number, patch: Partial<WorkflowStepDef>) => onChange(value.map((s, k) => (k === i ? { ...s, ...patch } : s)));
  const move = (i: number, d: -1 | 1) => {
    const j = i + d;
    if (j < 0 || j >= value.length) return;
    const next = [...value];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };
  return (
    <ol className="space-y-2" data-testid="steps-editor">
      {value.map((s, i) => (
        <li key={i} className="rounded-md border border-border bg-card p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-wine-soft text-xs font-semibold text-wine">{i + 1}</span>
            <select className={cn(fieldControl, "w-40")} value={s.type} aria-label={`Step ${i + 1} kind`}
              onChange={(e) => set(i, { type: e.target.value as StepKind })}>
              {(Object.keys(STEP_LABEL) as StepKind[]).map((k) => <option key={k} value={k}>{STEP_LABEL[k].label}</option>)}
            </select>
            <input className={cn(fieldControl, "min-w-[160px] flex-1")} value={s.title} placeholder="Step title"
              aria-label={`Step ${i + 1} title`} onChange={(e) => set(i, { title: e.target.value })} />
            <div className="flex items-center">
              <button type="button" aria-label="Move up" onClick={() => move(i, -1)} className="p-1 text-muted-foreground hover:text-foreground"><Icon name="arrow_upward" style={{ fontSize: 16 }} /></button>
              <button type="button" aria-label="Move down" onClick={() => move(i, 1)} className="p-1 text-muted-foreground hover:text-foreground"><Icon name="arrow_downward" style={{ fontSize: 16 }} /></button>
              <button type="button" aria-label={`Remove step ${i + 1}`} onClick={() => onChange(value.filter((_, k) => k !== i))}
                className="p-1 text-muted-foreground hover:text-destructive"><Icon name="delete" style={{ fontSize: 16 }} /></button>
            </div>
          </div>
          <p className="ml-8 mt-1 text-[11px] text-muted-foreground">{STEP_LABEL[s.type].hint}</p>
          {s.type !== "review" && (
            <textarea className={cn(fieldControl, "ml-8 mt-1.5 w-[calc(100%-2rem)]")} rows={2} value={s.instruction ?? ""}
              aria-label={`Step ${i + 1} instruction`}
              placeholder={s.type === "output" ? "Leave empty to put the steps' results together, or say how to write the final result"
                : s.type === "search" ? "What to look for (or choose an input document below)" : "What this step should do"}
              onChange={(e) => set(i, { instruction: e.target.value })} />
          )}
          {s.type === "skill" && (
            <select className={cn(fieldControl, "ml-8 mt-1.5 w-[calc(100%-2rem)]")} value={s.playbook_id ?? ""} aria-label={`Step ${i + 1} skill`}
              onChange={(e) => set(i, { playbook_id: e.target.value })}>
              <option value="">Choose the skill to apply…</option>
              {(skills.data ?? []).map((p) => <option key={p.playbook_id} value={p.playbook_id}>{p.title}</option>)}
            </select>
          )}
          {s.type === "search" && docAsks.length > 0 && (
            <select className={cn(fieldControl, "ml-8 mt-1.5 w-[calc(100%-2rem)]")} value={s.document_input ?? ""} aria-label={`Step ${i + 1} document`}
              onChange={(e) => set(i, { document_input: e.target.value || undefined })}>
              <option value="">Search the firm's records</option>
              {docAsks.map((a) => <option key={a.id} value={a.id}>Read the document given for "{a.question}"</option>)}
            </select>
          )}
        </li>
      ))}
      <li className="flex flex-wrap gap-1.5">
        {(Object.keys(STEP_LABEL) as StepKind[]).map((k) => (
          <button key={k} type="button" onClick={() => onChange([...value, { type: k, title: STEP_LABEL[k].label, instruction: "" }])}
            className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs hover:border-wine/50 hover:bg-secondary">
            <Icon name={STEP_LABEL[k].icon} style={{ fontSize: 14 }} /> {STEP_LABEL[k].label}
          </button>
        ))}
      </li>
    </ol>
  );
}

/** The form a lawyer fills in when running a prompt or workflow: one field per question. */
export function InputsForm({ asks, values, docs, onValue, onDocs }: {
  asks: PlaybookAsk[]; values: Record<string, string>; docs: Record<string, DocPick[]>;
  onValue: (id: string, v: string) => void; onDocs: (id: string, d: DocPick[]) => void;
}) {
  if (asks.length === 0) return <p className="text-sm text-muted-foreground">Nothing to fill in.</p>;
  return (
    <div className="space-y-3" data-testid="inputs-form">
      {asks.map((a) => (
        <div key={a.id}>
          <label className="mb-1 block text-xs font-medium text-muted-foreground" htmlFor={`in-${a.id}`}>{a.question}</label>
          {a.kind === "documents" ? (
            <DocPicks value={docs[a.id] ?? []} max={a.kind === "documents" ? 6 : 1} onChange={(d) => onDocs(a.id, d)} label="Choose a document" />
          ) : a.kind === "choice" && (a.options ?? []).length > 0 ? (
            <select id={`in-${a.id}`} className={fieldControl} value={values[a.id] ?? ""} onChange={(e) => onValue(a.id, e.target.value)}>
              <option value="">Choose…</option>
              {(a.options ?? []).map((o) => <option key={o}>{o}</option>)}
            </select>
          ) : (
            <textarea id={`in-${a.id}`} rows={2} className={fieldControl} value={values[a.id] ?? ""} onChange={(e) => onValue(a.id, e.target.value)} />
          )}
        </div>
      ))}
    </div>
  );
}
