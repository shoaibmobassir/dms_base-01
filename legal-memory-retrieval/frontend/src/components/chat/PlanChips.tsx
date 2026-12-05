import { Check, ChevronDown, Globe, Landmark, Sparkles } from "lucide-react";
import type { PlanForum, PlanMode, TurnPlan } from "@/api/types";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

// What each work mode changes about the answer (see app/chat/system_prompt.py).
export const MODES: { id: PlanMode; label: string; description: string }[] = [
  { id: "cite", label: "Cite", description: "Every statement quotes the passage it relies on." },
  { id: "reason", label: "Reason", description: "Explains which records it will use before answering." },
  { id: "research", label: "Research memo", description: "Legal position, authorities and analysis under headings." },
  { id: "review", label: "Risk review", description: "Table of issues in the documents, with suggested changes." },
];

const FORUMS: { id: PlanForum; label: string; description: string }[] = [
  { id: "international", label: "International", description: "PCIJ, Security Council and treaty law." },
  { id: "india", label: "India", description: "Indian courts, tribunals and regulators." },
  { id: "us", label: "United States", description: "US federal and state courts, from CourtListener when the firm has set it up." },
  { id: "none", label: "No forum", description: "Do not weigh authorities for a particular forum." },
];

/** How a chip looks: the lawyer's choice, the Assistant's assumption (worth a look), or plain Auto. */
export type ChipState = "chosen" | "assumed" | "auto";

export const chipClass = (state: ChipState) =>
  cn(
    "inline-flex h-9 min-w-0 max-w-[240px] items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors disabled:opacity-50",
    state === "chosen" && "border-wine/40 bg-wine-soft text-wine",
    state === "assumed" && "border-dashed border-wine/60 bg-card text-foreground hover:bg-secondary",
    state === "auto" && "border-border bg-card text-muted-foreground hover:bg-secondary hover:text-foreground",
  );

function ChipMenu<T extends string>({
  testId,
  icon,
  title,
  label,
  state,
  options,
  selected,
  autoNote,
  disabled,
  onSelect,
}: {
  testId: string;
  icon: React.ReactNode;
  title: string;
  label: string;
  state: ChipState;
  options: { id: T; label: string; description: string }[];
  selected: T | null;
  autoNote: string;
  disabled?: boolean;
  onSelect: (id: T | "auto") => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" data-testid={testId} data-state-kind={state} title={title} disabled={disabled} className={chipClass(state)}>
          {icon}
          <span className="truncate text-xs font-medium">{label}</span>
          <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-70" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-72">
        <DropdownMenuItem onSelect={() => onSelect("auto")} data-testid={`${testId}-auto`} className="flex items-start gap-2 py-2">
          <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", selected === null ? "text-wine" : "invisible")} />
          <span>
            <span className="block text-[13px] font-semibold text-foreground">Auto</span>
            <span className="block text-xs text-muted-foreground">{autoNote}</span>
          </span>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {options.map((o) => (
          <DropdownMenuItem key={o.id} onSelect={() => onSelect(o.id)} data-testid={`${testId}-${o.id}`} className="flex items-start gap-2 py-2">
            <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", o.id === selected ? "text-wine" : "invisible")} />
            <span>
              <span className="block text-[13px] font-semibold text-foreground">{o.label}</span>
              <span className="block text-xs text-muted-foreground">{o.description}</span>
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The chip's text and look: the lawyer's choice wins; otherwise what the Assistant planned, if anything. */
function shown(chosenLabel: string | null, planned: { label: string; confidence: string } | null): { label: string; state: ChipState } {
  if (chosenLabel) return { label: chosenLabel, state: "chosen" };
  if (planned) return { label: `Auto · ${planned.label}`, state: planned.confidence === "high" ? "auto" : "assumed" };
  return { label: "Auto", state: "auto" };
}

export function ModeChip({ chosen, plan, disabled, onChange }: {
  chosen: PlanMode | null;
  plan: TurnPlan | null;
  disabled?: boolean;
  onChange: (mode: PlanMode | "auto") => void;
}) {
  const planned = plan && plan.mode.source !== "lawyer"
    ? {
        label: MODES.find((m) => m.id === plan.mode.value)?.label ?? plan.mode.value,
        // Cite is the default for a plain question: nothing was assumed, so the chip is not highlighted.
        confidence: plan.mode.source === "default" ? "high" : plan.mode.confidence,
      }
    : null;
  const { label, state } = shown(chosen ? MODES.find((m) => m.id === chosen)?.label ?? chosen : null, planned);
  return (
    <ChipMenu
      testId="chat-mode"
      icon={<Sparkles className="h-3.5 w-3.5 shrink-0" />}
      title={chosen ? "How the answer is written: your choice" : plan ? `How the answer is written: ${plan.mode.why}` : "How the answer is written: chosen from your question"}
      label={label}
      state={state}
      options={MODES}
      selected={chosen}
      autoNote="Chosen from each question."
      disabled={disabled}
      onSelect={onChange}
    />
  );
}

export function ForumChip({ chosen, plan, disabled, onChange }: {
  chosen: PlanForum | null;
  plan: TurnPlan | null;
  disabled?: boolean;
  onChange: (forum: PlanForum | "auto") => void;
}) {
  const planned = plan && plan.forum.source !== "lawyer" && plan.forum.legal_system
    ? { label: plan.forum.label, confidence: plan.forum.confidence }
    : null;
  const { label, state } = shown(chosen ? FORUMS.find((f) => f.id === chosen)?.label ?? chosen : null, planned);
  return (
    <ChipMenu
      testId="chat-forum"
      icon={<Landmark className="h-3.5 w-3.5 shrink-0" />}
      title={chosen ? "Forum: your choice" : plan?.forum.legal_system ? `Forum: ${plan.forum.why}` : "Forum: from the matter or your question"}
      label={label === "Auto" ? "Forum" : label}
      state={state}
      options={FORUMS}
      selected={chosen}
      autoNote="From the matter, or the law named in the question."
      disabled={disabled}
      onSelect={onChange}
    />
  );
}

const WEB_CHOICES: { id: "on" | "off"; label: string; description: string }[] = [
  { id: "on", label: "On", description: "Search the web when it helps (if the firm allows it). Names never leave the firm." },
  { id: "off", label: "Off", description: "Never search the web in this conversation." },
];

export function WebChip({ chosen, plan, disabled, onChange }: {
  chosen: "on" | "off" | null;
  plan: TurnPlan | null;
  disabled?: boolean;
  onChange: (web: "on" | "off" | "auto") => void;
}) {
  const planned = plan?.sources?.web;
  const label = chosen ? `Web · ${chosen}` : planned === "on" ? "Auto · Web on" : planned === "suggest" ? "Auto · Web offered" : "Web";
  const state: ChipState = chosen ? "chosen" : planned === "on" ? "assumed" : "auto";
  return (
    <ChipMenu
      testId="chat-web"
      icon={<Globe className="h-3.5 w-3.5 shrink-0" />}
      title={plan?.sources?.web_why ? `Web search: ${plan.sources.web_why}` : "Web search: used only when the firm allows it"}
      label={label}
      state={state}
      options={WEB_CHOICES}
      selected={chosen}
      autoNote="On when a question needs current outside facts and the firm allows it."
      disabled={disabled}
      onSelect={onChange}
    />
  );
}

/** One line in the answer's steps: what the turn was limited to and how it was written. */
export function planStepLabel(plan: Partial<TurnPlan>): string {
  if (plan.ask) return "Several matters fit the question, so the Assistant asked which one";
  const scope = plan.scope;
  const where = !scope ? "" : scope.kind === "firm" ? "all matters you can access"
    : scope.kind === "attachments" ? "the attached files" : scope.label;
  const mode = MODES.find((m) => m.id === plan.mode?.value)?.label;
  const forum = plan.forum?.legal_system ? plan.forum.label : "";
  const webNote = plan.sources?.web === "on" ? "web search on" : plan.sources?.web === "suggest" ? "web search offered" : "";
  return [where && `Working in ${where}`, mode, forum, webNote].filter(Boolean).join(" · ") || "Planned the answer";
}

/** Several matters fit the question: the lawyer picks one, and the question is answered from it. */
export function ScopeQuestion({ ask, answered, onChoose }: {
  ask: NonNullable<TurnPlan["ask"]>;
  answered: boolean;
  onChoose: (option: NonNullable<TurnPlan["ask"]>["options"][number]) => void;
}) {
  return (
    <div className="mb-3 mt-2 rounded-lg border border-wine/25 bg-wine-soft/30 p-3" data-testid="plan-scope-question">
      <p className="mb-2 text-[13px] text-muted-foreground">Several matters fit your question. Choose one and the question is answered from it.</p>
      <div className="flex flex-col gap-1.5">
        {ask.options.map((o) => (
          <button
            key={`${o.kind}-${o.value}`}
            type="button"
            disabled={answered}
            onClick={() => onChoose(o)}
            data-testid="plan-scope-option"
            className="flex w-full items-start justify-between gap-3 rounded-md border border-border bg-card px-3 py-2 text-left text-[13px] transition-colors hover:border-wine/50 hover:bg-secondary disabled:cursor-default disabled:opacity-60"
          >
            <span className="min-w-0">
              <span className="block truncate font-medium text-foreground">{o.label}</span>
              {o.detail && <span className="block truncate font-mono text-xs text-muted-foreground">{o.detail}</span>}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
