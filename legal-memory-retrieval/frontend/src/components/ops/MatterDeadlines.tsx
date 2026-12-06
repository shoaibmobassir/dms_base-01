import { useState } from "react";
import { addDeadline, deadlineDone, useMatterDeadlines } from "@/api/ops";
import { Field, fieldControl } from "@/components/common/Field";
import { OpsMessage, QuietState, Section, Status, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

export function MatterDeadlines({ id, canEdit }: { id: string; canEdit: boolean }) {
  const query = useMatterDeadlines(id);
  const [adding, setAdding] = useState(false);
  const [label, setLabel] = useState("");
  const [due, setDue] = useState("");
  const write = useOpsMutation(() => addDeadline(id, { label: label.trim(), due_on: due }));
  const change = useOpsMutation(({ deadline, done }: { deadline: string; done: boolean }) => deadlineDone(deadline, done));
  return (
    <Section title="Limitation and order dates" action={canEdit && <Button size="sm" variant="outline" onClick={() => setAdding((value) => !value)}>{adding ? "Cancel" : "Add deadline"}</Button>}>
      <OpsMessage error={query.error || change.error} onRetry={query.error ? () => void query.refetch() : undefined} />
      {adding && <form className="grid items-end gap-3 border-b border-border p-4 sm:grid-cols-[minmax(0,1fr)_auto_auto]" onSubmit={async (e) => {
        e.preventDefault();
        if (!label.trim() || write.isPending) return;
        if (await write.mutateAsync().catch(() => null)) { setAdding(false); setLabel(""); setDue(""); }
      }}>
        <Field label="What falls due">{(f) => <input {...f} required maxLength={300} className={fieldControl} value={label} onChange={(e) => setLabel(e.target.value)} />}</Field>
        <Field label="Due date">{(f) => <input {...f} required type="date" className={fieldControl} value={due} onChange={(e) => setDue(e.target.value)} />}</Field>
        <Button disabled={!label.trim() || write.isPending}>{write.isPending ? "Saving…" : "Save deadline"}</Button>
        <div className="sm:col-span-3"><OpsMessage error={write.error} /></div>
      </form>}
      {query.isPending ? <QuietState loading>Loading deadlines…</QuietState> : query.data?.length && !query.isError ? (
        <ul className="divide-y divide-border">{query.data.map((row) => <li key={row.deadline_id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
          <div className="min-w-0 flex-1 break-words">
            <strong>{row.label}</strong>
            <p className="text-xs text-muted-foreground">{[formatDate(row.due_on), row.kind === "limitation" ? "Limitation" : "", row.basis].filter(Boolean).join(" · ")}</p>
          </div>
          {row.done_at ? <Status tone="success">Complete</Status> : row.days_left < 0 && <Status tone="warning">Overdue</Status>}
          {canEdit && <Button size="sm" variant="ghost" disabled={change.isPending} onClick={() => change.mutate({ deadline: row.deadline_id, done: !row.done_at })}>
            {row.done_at ? "Reopen" : "Mark complete"}
          </Button>}
        </li>)}</ul>
      ) : !query.isError && <QuietState>None yet. Add one when an order or a limitation period sets a date; it also appears on the calendar.</QuietState>}
    </Section>
  );
}
