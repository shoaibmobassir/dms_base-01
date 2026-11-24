import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { firmError } from "@/api/firm";
import type { PlaybookAsk } from "@/api/playbooks";
import {
  STEP_LABEL, continueWorkflow, fillPrompt, getWorkflowRun, recordUse, runWorkflow,
  type WorkflowRun, type WorkflowStepDef,
} from "@/api/library";
import { Markdown } from "@/components/chat/Markdown";
import { fieldControl } from "@/components/common/Field";
import { Action, Chip, Icon } from "@/components/common/primitives";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { InputsForm, type DocPick } from "./parts";

export type RunnablePrompt = { playbook_id: string; title: string; summary?: string | null; body_md: string; asks: PlaybookAsk[] };

/** Fill in a prompt's questions, check the request it makes, then send it to the Assistant (or hand it back). */
export function RunPromptDialog({ prompt, open, onOpenChange, onFilled, surface = "library" }: {
  prompt: RunnablePrompt | null; open: boolean; onOpenChange: (o: boolean) => void;
  /** Instead of opening the Assistant: put the request (and documents) into the caller's composer. */
  onFilled?: (text: string, docs: DocPick[]) => void;
  surface?: "library" | "slash";
}) {
  const navigate = useNavigate();
  const [values, setValues] = useState<Record<string, string>>({});
  const [docs, setDocs] = useState<Record<string, DocPick[]>>({});
  const [edited, setEdited] = useState<string | null>(null);
  useEffect(() => { setValues({}); setDocs({}); setEdited(null); }, [prompt?.playbook_id]);
  const filled = useMemo(() => {
    if (!prompt) return "";
    const v = { ...values };
    for (const [k, d] of Object.entries(docs)) v[k] = d.map((x) => x.title).join(", ");
    return fillPrompt(prompt.body_md, v);
  }, [prompt, values, docs]);
  const text = edited ?? filled;
  const allDocs = Object.values(docs).flat();
  const missing = (prompt?.asks ?? []).filter((a) => !(a.kind === "documents" ? (docs[a.id] ?? []).length : (values[a.id] ?? "").trim()));
  const go = () => {
    if (!prompt) return;
    void recordUse(prompt.playbook_id, surface);
    if (onFilled) {
      onFilled(text, allDocs);
    } else {
      const p = new URLSearchParams({ q: text });
      allDocs.forEach((d) => { p.append("doc", d.document_id); p.append("docTitle", d.title); });
      navigate(`/chat?${p.toString()}`);
    }
    onOpenChange(false);
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] max-w-2xl overflow-y-auto" data-testid="run-prompt">
        <DialogHeader>
          <DialogTitle className="font-display text-ink">{prompt?.title}</DialogTitle>
          {prompt?.summary && <DialogDescription>{prompt.summary}</DialogDescription>}
        </DialogHeader>
        {prompt && (
          <div className="space-y-4">
            <InputsForm asks={prompt.asks} values={values} docs={docs}
              onValue={(id, v) => { setEdited(null); setValues((x) => ({ ...x, [id]: v })); }}
              onDocs={(id, d) => { setEdited(null); setDocs((x) => ({ ...x, [id]: d })); }} />
            <div>
              <div className="mb-1 flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">What will be sent (you can change it)</span>
                {edited !== null && <button type="button" className="text-xs text-wine hover:underline" onClick={() => setEdited(null)}>Undo my changes</button>}
              </div>
              <textarea className={cn(fieldControl, "min-h-[120px]")} value={text} onChange={(e) => setEdited(e.target.value)}
                aria-label="The request that will be sent" data-testid="run-prompt-preview" />
              {allDocs.length > 0 && <p className="mt-1 text-xs text-muted-foreground">Attached: {allDocs.map((d) => d.title).join("; ")}</p>}
            </div>
            <div className="flex items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">
                {missing.length ? `Still to fill in: ${missing.map((a) => a.question).join("; ")}` : "Everything is filled in."}
              </p>
              <Action primary icon="send" onClick={go} testId="run-prompt-go">{onFilled ? "Put in the message box" : "Open in Assistant"}</Action>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

export type RunnableWorkflow = { playbook_id: string; title: string; summary?: string | null; asks: PlaybookAsk[]; steps: WorkflowStepDef[] };

const STATUS_TONE: Record<string, { label: string; tone: "muted" | "wine" | "accent" }> = {
  completed: { label: "Done", tone: "accent" }, waiting: { label: "Waiting for review", tone: "wine" },
  error: { label: "Stopped", tone: "wine" }, running: { label: "Running", tone: "muted" },
};

/** Preview what a workflow will do, collect its inputs, run it, show each step, and continue past reviews. */
export function RunWorkflowDialog({ workflow, open, onOpenChange }: {
  workflow: RunnableWorkflow | null; open: boolean; onOpenChange: (o: boolean) => void;
}) {
  const { toast } = useApp();
  const [values, setValues] = useState<Record<string, string>>({});
  const [docs, setDocs] = useState<Record<string, DocPick[]>>({});
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => { setValues({}); setDocs({}); setRun(null); setNote(""); }, [workflow?.playbook_id]);
  if (!workflow) return null;
  const inputs = () => {
    const v: Record<string, string> = {};
    for (const a of workflow.asks) {
      if (a.kind === "documents") { const d = docs[a.id] ?? []; if (d.length) v[a.id] = d[0].document_id; }
      else if ((values[a.id] ?? "").trim()) v[a.id] = values[a.id].trim();
    }
    return v;
  };
  const act = async (fn: () => Promise<WorkflowRun>) => {
    setBusy(true);
    try {
      setRun(await fn());
    } catch (err) {
      toast(firmError(err));
      const id = (() => { try { return JSON.parse((err as { body?: string }).body ?? "{}").detail?.run_id as string | undefined; } catch { return undefined; } })();
      if (id) setRun(await getWorkflowRun(id).catch(() => null));
    } finally {
      setBusy(false);
    }
  };
  const byId = run?.step_outputs ?? {};
  const docAccess = workflow.steps.filter((s) => s.type === "search");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto" data-testid="run-workflow">
        <DialogHeader>
          <DialogTitle className="font-display text-ink">{workflow.title}</DialogTitle>
          {workflow.summary && <DialogDescription>{workflow.summary}</DialogDescription>}
        </DialogHeader>
        <div className="grid gap-5 md:grid-cols-[1fr_1.1fr]">
          <section>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">What it will do</h3>
            <ol className="space-y-1.5">
              {workflow.steps.map((s, i) => {
                const out = Object.entries(byId).find(([k]) => k === s.id)?.[1];
                const status = out ? (out.status ?? "completed") : run?.status === "error" && !out ? "pending" : "pending";
                return (
                  <li key={s.id ?? i} className="flex items-start gap-2 text-sm">
                    <span className={cn("mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold",
                      status === "completed" ? "bg-accent text-accent-foreground" : status === "waiting" ? "bg-wine text-white" : "bg-secondary text-muted-foreground")}>
                      {status === "completed" ? <Icon name="check" style={{ fontSize: 13 }} /> : i + 1}
                    </span>
                    <span>
                      <span className="inline-flex items-center gap-1 font-medium"><Icon name={STEP_LABEL[s.type]?.icon ?? "circle"} style={{ fontSize: 15 }} />{s.title}</span>
                      {s.type === "review" && <span className="block text-xs text-muted-foreground">Stops here until a lawyer approves.</span>}
                    </span>
                  </li>
                );
              })}
            </ol>
            <p className="mt-3 text-xs text-muted-foreground">
              {docAccess.length ? "It reads only documents you can open" : "It reads no firm documents"}; the result is a draft for you to review.
            </p>
          </section>
          <section className="space-y-3">
            {!run && (
              <>
                <InputsForm asks={workflow.asks} values={values} docs={docs}
                  onValue={(id, v) => setValues((x) => ({ ...x, [id]: v }))} onDocs={(id, d) => setDocs((x) => ({ ...x, [id]: d.slice(-1) }))} />
                <Action primary icon="play_arrow" disabled={busy} testId="run-workflow-go"
                  onClick={() => void act(() => runWorkflow(workflow.playbook_id, inputs()))}>
                  {busy ? "Running… (this can take a minute)" : "Run workflow"}
                </Action>
              </>
            )}
            {run && (
              <div className="space-y-3" data-testid="workflow-run">
                <div className="flex items-center gap-2">
                  <Chip tone={STATUS_TONE[run.status]?.tone}>{STATUS_TONE[run.status]?.label ?? run.status}</Chip>
                  {run.error_code && <span className="text-xs text-muted-foreground">({run.error_code.replace(/_/g, " ")})</span>}
                </div>
                {Object.entries(byId).sort((a, b) => a[1].order - b[1].order).map(([k, o]) => (
                  <details key={k} className="rounded-md border border-border bg-card p-2.5 text-sm" open={o.status === "waiting"}>
                    <summary className="cursor-pointer font-medium">{o.title ?? k}
                      {o.hit_count !== undefined && <span className="ml-2 text-xs text-muted-foreground">{o.hit_count} records read</span>}
                      {o.approved_by && <span className="ml-2 text-xs text-muted-foreground">approved{o.note ? `: ${o.note}` : ""}</span>}
                    </summary>
                    {(o.answer || o.output) && <div className="mt-2 max-h-72 overflow-y-auto"><Markdown text={o.answer ?? o.output ?? ""} /></div>}
                  </details>
                ))}
                {run.status === "waiting" && (
                  <div className="rounded-md border border-wine/40 bg-wine-soft/40 p-3">
                    <p className="text-sm font-medium text-ink">Your review is needed before it continues.</p>
                    <textarea className={cn(fieldControl, "mt-2")} rows={2} placeholder="A note for the record (optional)" value={note}
                      onChange={(e) => setNote(e.target.value)} aria-label="Review note" />
                    <div className="mt-2 flex gap-2">
                      <Action primary icon="check" disabled={busy} testId="workflow-approve"
                        onClick={() => void act(() => continueWorkflow(run.run_id, "approve", note))}>{busy ? "Continuing…" : "Approve and continue"}</Action>
                      <Action icon="close" onClick={() => onOpenChange(false)}>Stop here</Action>
                    </div>
                  </div>
                )}
                {run.status === "error" && (
                  <Action icon="replay" disabled={busy} testId="workflow-retry"
                    onClick={() => void act(() => continueWorkflow(run.run_id, "retry"))}>{busy ? "Retrying…" : "Retry from the step that stopped"}</Action>
                )}
                {run.status === "completed" && run.final_output && (
                  <div className="rounded-md border border-border bg-background p-3" data-testid="workflow-final">
                    <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Result (a draft for your review)</h4>
                    <Markdown text={run.final_output} />
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      </DialogContent>
    </Dialog>
  );
}
