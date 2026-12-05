/** Ask about the practice: answers are server-rendered record cards drawn with OpenUI (paid tier). */
import { lazy, Suspense, useState } from "react";
import { Loading, Panel } from "@/components/ops/kit";
import { fieldControl } from "@/components/common/Field";
import { Button } from "@/components/ui/button";

const OpsCanvas = lazy(() => import("@/ops/openui/OpsCanvas").then((m) => ({ default: m.OpsCanvas })));
const EXAMPLES = ["Which invoices are overdue?", "Where do we have unbilled work?", "What deadlines are coming up?"];

export function PracticeAsk() {
  const [draft, setDraft] = useState("");
  const [asked, setAsked] = useState<{ q: string; n: number } | null>(null);
  const ask = (q: string) => { if (q.trim()) setAsked((p) => ({ q: q.trim(), n: (p?.n ?? 0) + 1 })); };
  return (
    <Panel title="Ask about your practice" hint="Figures come from your firm’s records, limited to what you may see" testId="practice-ask">
      <div className="space-y-3 p-3.5">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(draft); }}>
          <input aria-label="Question about your practice" className={fieldControl} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Which clients owe us more than 30 days?" />
          <Button disabled={!draft.trim()}>Ask</Button>
        </form>
        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((q) => <button key={q} type="button" onClick={() => { setDraft(q); ask(q); }} className="rounded-full border border-border px-2.5 py-1 text-xs font-medium hover:border-wine/40 hover:bg-wine-soft hover:text-wine">{q}</button>)}
        </div>
        {asked && <Suspense fallback={<Loading rows={3} />}><OpsCanvas key={asked.n} question={asked.q} testId="practice-answer" /></Suspense>}
      </div>
    </Panel>
  );
}
