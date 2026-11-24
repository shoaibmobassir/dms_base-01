import { useEffect, useState } from "react";
import { firmError } from "@/api/firm";
import { draftResource, type Proposal } from "@/api/library";
import { fieldControl } from "@/components/common/Field";
import { Action, Icon } from "@/components/common/primitives";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { DocPicks, type DocPick } from "./parts";
import type { EditableKind } from "./ResourceEditor";

type Method = "describe" | "documents" | "conversation" | "manual";

const KINDS: { kind: EditableKind; title: string; text: string; icon: string; example: string }[] = [
  { kind: "prompt", title: "Prompt", icon: "chat", text: "A request you make often, with blanks to fill in each time.",
    example: "Review a commercial lease and identify unfavourable termination clauses, rent escalation and unusual landlord rights." },
  { kind: "instructions", title: "Skill", icon: "school", text: "How the firm does a kind of task: method, standards, what to avoid.",
    example: "Draft arbitration pleadings following our litigation team's drafting standards: structure, defined terms, citation style." },
  { kind: "workflow", title: "Workflow", icon: "account_tree", text: "Several steps run in order, with a lawyer's review before the result.",
    example: "Review a share purchase agreement, extract warranties and indemnities, compare them with our positions and prepare a risk summary." },
];

/** Choose what to make and how: describe it (AI drafts it), from approved documents, from a conversation, or by hand. */
export function CreateResource({ open, onOpenChange, onDraft, initialKind, sessionId }: {
  open: boolean; onOpenChange: (o: boolean) => void;
  onDraft: (kind: EditableKind, proposal: Proposal | null) => void;
  initialKind?: EditableKind;
  /** Started from a conversation ("Save as prompt"). */
  sessionId?: string;
}) {
  const { toast } = useApp();
  const [kind, setKind] = useState<EditableKind>(initialKind ?? "prompt");
  const [method, setMethod] = useState<Method>(sessionId ? "conversation" : "describe");
  const [text, setText] = useState("");
  const [docs, setDocs] = useState<DocPick[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setKind(initialKind ?? "prompt");
    setMethod(sessionId ? "conversation" : "describe");
    setText("");
    setDocs([]);
  }, [open, initialKind, sessionId]);

  const methods: { id: Method; label: string; icon: string; show: boolean }[] = [
    { id: "describe", label: "Describe it", icon: "auto_awesome", show: true },
    { id: "documents", label: "From approved documents", icon: "description", show: kind !== "prompt" },
    { id: "conversation", label: "From this conversation", icon: "forum", show: Boolean(sessionId) },
    { id: "manual", label: "Write it myself", icon: "edit", show: true },
  ];
  const go = async () => {
    if (method === "manual") {
      onDraft(kind, null);
      return;
    }
    setBusy(true);
    try {
      const p = await draftResource({ kind, description: text, document_ids: method === "documents" ? docs.map((d) => d.document_id) : [],
        session_id: method === "conversation" ? sessionId : undefined });
      p.warnings.forEach((w) => toast(w));
      onDraft(kind, p);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const ready = method === "manual" || (method === "describe" && text.trim().length > 10)
    || (method === "documents" && docs.length > 0) || method === "conversation";
  const example = KINDS.find((k) => k.kind === kind)?.example ?? "";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto" data-testid="create-resource">
        <DialogHeader>
          <DialogTitle className="font-display text-ink">Create</DialogTitle>
          <DialogDescription>Precentis drafts it from your description; you review and change it before anything is saved.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="What to create">
          {KINDS.map((k) => (
            <button key={k.kind} type="button" role="radio" aria-checked={kind === k.kind} onClick={() => setKind(k.kind)}
              data-testid={`create-kind-${k.kind}`}
              className={cn("rounded-lg border p-3 text-left transition-colors",
                kind === k.kind ? "border-wine bg-wine-soft/40" : "border-border bg-card hover:border-wine/40")}>
              <Icon name={k.icon} className="text-wine" />
              <div className="mt-1 text-sm font-semibold text-ink">{k.title}</div>
              <div className="text-xs text-muted-foreground">{k.text}</div>
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="How to start">
          {methods.filter((m) => m.show).map((m) => (
            <button key={m.id} type="button" role="tab" aria-selected={method === m.id} onClick={() => setMethod(m.id)}
              data-testid={`create-method-${m.id}`}
              className={cn("inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs",
                method === m.id ? "border-wine bg-wine text-white" : "border-border hover:bg-secondary")}>
              <Icon name={m.icon} style={{ fontSize: 15 }} /> {m.label}
            </button>
          ))}
        </div>
        {method !== "manual" && (
          <div className="space-y-2">
            <textarea className={cn(fieldControl, "min-h-[96px]")} value={text} onChange={(e) => setText(e.target.value)}
              data-testid="create-description" aria-label="Describe what it should do"
              placeholder={method === "conversation" ? "Anything to change or generalise (optional)"
                : method === "documents" ? "What should it learn from these documents? e.g. our drafting conventions for written statements"
                  : `e.g. ${example}`} />
            {method === "documents" && (
              <>
                <DocPicks value={docs} onChange={setDocs} label="Choose approved examples" testId="create-docs" />
                <p className="text-xs text-muted-foreground">
                  Precentis lists the patterns the examples share, each with the words it rests on. You decide which become rules.
                </p>
              </>
            )}
          </div>
        )}
        <div className="flex justify-end">
          <Action primary icon={method === "manual" ? "edit" : "auto_awesome"} disabled={!ready || busy} onClick={() => void go()} testId="create-go">
            {busy ? "Drafting…" : method === "manual" ? "Open the editor" : "Draft it"}
          </Action>
        </div>
      </DialogContent>
    </Dialog>
  );
}
