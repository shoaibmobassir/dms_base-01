import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";

type Field = {
  name: string;
  label: string;
  type: string;
  required?: boolean;
  default?: string | number;
};

type Workflow = { id: string; title: string; description: string; inputs: Field[] };
type RunSummary = { run_id: string; workflow_id: string; created_at: string; status: "running" | "completed" | "error"; error_code?: string };
type Run = RunSummary & { title: string; final_output: string; step_outputs: Record<string, { order?: number; elapsed_ms?: number }> };

export function WorkflowRuns({ open, onOpenChange, documents }: {
  open: boolean;
  onOpenChange: (value: boolean) => void;
  documents: { documentId: string; title: string }[];
}) {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const catalog = useQuery({
    queryKey: [identityKey, "workflow-catalog"],
    queryFn: () => apiFetch<Workflow[]>("/api/workflows/"),
    enabled: open && Boolean(identityKey),
  });
  const historyKey = [identityKey, "workflow-runs"];
  const [workflowId, setWorkflowId] = useState("");
  const [openedRun, setOpenedRun] = useState("");
  const [fields, setFields] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const history = useQuery({
    queryKey: historyKey,
    queryFn: () => apiFetch<RunSummary[]>("/api/workflows/runs/recent"),
    enabled: open && Boolean(identityKey),
    refetchInterval: pending ? 1500 : false,
  });
  const run = useQuery({
    queryKey: [identityKey, "workflow-run", openedRun],
    queryFn: () => apiFetch<Run>(`/api/workflows/runs/${encodeURIComponent(openedRun)}`),
    enabled: open && Boolean(openedRun),
    refetchInterval: (query) => query.state.data?.status === "running" ? 1500 : false,
  });
  const workflow = catalog.data?.find((item) => item.id === workflowId);

  async function start(event: FormEvent) {
    event.preventDefault();
    if (!workflow || pending) return;
    const inputs: Record<string, string | number> = {};
    for (const field of workflow.inputs) {
      const value = (fields[field.name] ?? String(field.default ?? "")).trim();
      if (value) inputs[field.name] = field.type === "number" ? Number(value) : value;
    }
    setError("");
    setOpenedRun("");
    setPending(true);
    try {
      const result = await apiFetch<Run>("/api/workflows/run", {
        method: "POST",
        body: JSON.stringify({ workflow_id: workflow.id, inputs }),
      });
      queryClient.setQueryData([identityKey, "workflow-run", result.run_id], result);
      setOpenedRun(result.run_id);
    } catch (err) {
      setError(firmError(err));
    } finally {
      setPending(false);
      void queryClient.invalidateQueries({ queryKey: historyKey });
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto" data-testid="workflow-runs">
        <DialogHeader>
          <DialogTitle>Workflows</DialogTitle>
          <DialogDescription>Run a review or draft and reopen results for counsel review.</DialogDescription>
        </DialogHeader>
        {catalog.isError && <p role="alert" className="text-sm text-destructive">{firmError(catalog.error)}</p>}
        <form className="space-y-3" onSubmit={(event) => void start(event)}>
          <label className="block text-sm">
            Workflow
            <select aria-label="Workflow" className="mt-1 block w-full rounded border border-border bg-background p-2" value={workflowId}
              disabled={pending} onChange={(event) => { setWorkflowId(event.target.value); setFields({}); setError(""); }}>
              <option value="">{catalog.isPending ? "Loading workflows…" : "Choose a workflow"}</option>
              {catalog.data?.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
          </label>
          {workflow && <p className="text-sm text-muted-foreground">{workflow.description}</p>}
          {workflow?.inputs.map((field) => {
            const isDocument = field.name === "msa_document_id" || field.name === "contract_title";
            return (
              <label key={field.name} className="block text-sm">
                {field.label}
                <Input className="mt-1" type={field.type === "number" ? "number" : "text"}
                  required={field.required} disabled={pending} list={isDocument ? "workflow-open-documents" : undefined}
                  value={fields[field.name] ?? field.default ?? ""}
                  onChange={(event) => setFields((prior) => ({ ...prior, [field.name]: event.target.value }))} />
              </label>
            );
          })}
          <datalist id="workflow-open-documents">
            {documents.map((document) => <option key={document.documentId} value={document.documentId}>{document.title}</option>)}
          </datalist>
          <Button disabled={!workflow || pending} type="submit">{pending ? "Running…" : "Run workflow"}</Button>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        </form>
        <label className="block border-t border-border pt-3 text-sm">
          Recent runs
          <select aria-label="Recent runs" className="mt-1 block w-full rounded border border-border bg-background p-2"
            value={openedRun} onChange={(event) => setOpenedRun(event.target.value)}>
            <option value="">Open a run</option>
            {history.data?.map((item) => (
              <option key={item.run_id} value={item.run_id}>
                {catalog.data?.find((entry) => entry.id === item.workflow_id)?.title ?? item.workflow_id} · {item.status} · {new Date(item.created_at).toLocaleString()}
              </option>
            ))}
          </select>
        </label>
        {run.isError && <p role="alert" className="text-sm text-destructive">{firmError(run.error)}</p>}
        {run.data && (
          <section className="space-y-2 border-t border-border pt-3" aria-live="polite">
            <h3 className="font-semibold">{run.data.title}</h3>
            <p className="text-sm text-muted-foreground">
              {run.data.status === "error" ? "The run stopped. Completed steps are shown below." : run.data.status}
            </p>
            <ul className="text-sm">
              {Object.entries(run.data.step_outputs).sort(([, a], [, b]) => (a.order ?? 0) - (b.order ?? 0)).map(([id, step]) => (
                <li key={id}>{id.replaceAll("_", " ")}{step.elapsed_ms !== undefined ? ` · ${Math.round(step.elapsed_ms)} ms` : ""}</li>
              ))}
            </ul>
            {run.data.final_output && <div className="whitespace-pre-wrap rounded border border-border p-3 text-sm">{run.data.final_output}</div>}
          </section>
        )}
      </DialogContent>
    </Dialog>
  );
}
