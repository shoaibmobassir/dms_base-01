import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

export type Step = {
  /** Short name, shown in the progress line ("Who", "Level", "Review"). */
  name: string;
  /** What this step asks, one sentence. */
  question: string;
  body: ReactNode;
  /** Next stays disabled until this step has what it needs. */
  ready: boolean;
};

/**
 * A change to who may see or do something, made in steps: choose, review what it will mean, confirm. Nothing is
 * changed until the last step's button is pressed, and Back never loses what was chosen (plan 29: a lawyer's
 * software does not change access on a stray click). The last step should be a plain-words review.
 */
export function StepDialog({ open, onClose, title, steps, confirmLabel, onConfirm, destructive, testId }: {
  open: boolean;
  onClose: () => void;
  title: string;
  steps: Step[];
  confirmLabel: string;
  onConfirm: () => Promise<void>;
  destructive?: boolean;
  testId?: string;
}) {
  const [at, setAt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) { setAt(0); setError(null); setBusy(false); } }, [open]);
  const step = steps[Math.min(at, steps.length - 1)];
  const last = at >= steps.length - 1;
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The change was not saved");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-xl" data-testid={testId ?? "step-dialog"}>
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{title}</DialogTitle>
          <DialogDescription>
            <span className="font-medium text-foreground" data-testid="step-progress">Step {at + 1} of {steps.length}</span>
            {" · "}{step.question}
          </DialogDescription>
        </DialogHeader>
        <ol className="flex gap-1.5" aria-label="Steps">
          {steps.map((s, i) => (
            <li key={s.name} aria-current={i === at ? "step" : undefined}
              className={`h-1 flex-1 rounded-full ${i <= at ? "bg-wine" : "bg-border"}`} title={s.name} />
          ))}
        </ol>
        <div className="min-h-[9rem] space-y-3">{step.body}</div>
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex items-center justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy} className="mr-auto">Cancel</Button>
          {at > 0 && <Button variant="outline" onClick={() => setAt(at - 1)} disabled={busy} data-testid="step-back">Back</Button>}
          {last ? (
            <Button variant={destructive ? "destructive" : "default"} disabled={busy || !step.ready} onClick={() => void confirm()} data-testid="step-confirm">
              {busy ? "Saving…" : confirmLabel}
            </Button>
          ) : (
            <Button disabled={!step.ready} onClick={() => setAt(at + 1)} data-testid="step-next">Next</Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
