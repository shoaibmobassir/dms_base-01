import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Crosshair, Search, Sparkles } from "lucide-react";
import { useMatter, useMatters } from "@/api/resources";
import type { TurnPlan } from "@/api/types";
import { chipClass } from "@/components/chat/PlanChips";
import { cn } from "@/lib/utils";

export type MatterChoice = { matter_id: string; matter_code: string; matter_number?: string | null; title: string };

/**
 * Chooses where a conversation searches. Auto (the default) lets the Assistant work it out from each question and
 * shows what it chose; "All matters" searches every record the member may see; a matter limits search to its
 * documents. A choice stays for the conversation until set back to Auto.
 */
export function MatterScopePicker({
  matterId,
  pending,
  allMatters = false,
  plan,
  onChange,
  disabled,
}: {
  /** The saved conversation's matter. */
  matterId?: string | null;
  /** A choice made before the conversation exists. */
  pending?: MatterChoice | null;
  /** The lawyer chose to search every matter. */
  allMatters?: boolean;
  /** The Assistant's plan for the question being typed, or for the last answer. */
  plan?: TurnPlan | null;
  onChange: (choice: MatterChoice | null | "auto") => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);
  const saved = useMatter(matterId ?? "");
  const matters = useMatters({ q: debounced || undefined, limit: 20 });

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 200);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !boxRef.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const current: MatterChoice | null = matterId
    ? saved.data
      ? { matter_id: matterId, matter_code: saved.data.matter.matter_code, matter_number: saved.data.matter.matter_number, title: saved.data.matter.title }
      : { matter_id: matterId, matter_code: matterId, title: "" }
    : pending ?? null;

  const planned = plan && plan.scope.source !== "lawyer" && plan.scope.source !== "conversation" && !plan.ask
    ? {
        label: plan.scope.kind === "firm" ? "All matters" : plan.scope.kind === "attachments" ? "Attached files"
          : plan.scope.label,
        assumed: plan.scope.confidence !== "high",
      }
    : null;

  // Opens upward when there is room above (the composer is usually low on the page), downward when it is not.
  const [down, setDown] = useState(false);
  const toggle = () => {
    if (!open) setDown((boxRef.current?.getBoundingClientRect().top ?? 600) < 460);
    setOpen((v) => !v);
  };

  const choose = (choice: MatterChoice | null | "auto") => {
    setOpen(false);
    setQuery("");
    onChange(choice);
  };

  return (
    <div ref={boxRef} className="relative">
      <button
        type="button"
        onClick={toggle}
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="listbox"
        data-testid="chat-scope"
        data-state-kind={current || allMatters ? "chosen" : planned ? (planned.assumed ? "assumed" : "auto") : "auto"}
        title={current ? `Searching only ${current.title || current.matter_code}` : allMatters ? "Searching every matter you can access"
          : plan ? `Auto: ${plan.scope.why}` : "Auto: the Assistant works out where to search from your question"}
        className={chipClass(current || allMatters ? "chosen" : planned?.assumed ? "assumed" : "auto")}
      >
        {current || allMatters ? <Crosshair className="h-3.5 w-3.5 shrink-0" /> : <Sparkles className="h-3.5 w-3.5 shrink-0" />}
        <span className="truncate">
          {current ? (current.matter_number || current.matter_code) : allMatters ? "All matters" : planned ? `Auto · ${planned.label}` : "Auto"}
        </span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-70" />
      </button>

      {open && (
        <div
          className={cn("absolute left-0 z-50 w-[340px] max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-popover p-1.5 text-popover-foreground shadow-xl", down ? "top-full mt-1" : "bottom-full mb-1")}
          data-testid="chat-scope-menu"
        >
          <p className="px-2 pb-1.5 pt-1 text-[12px] text-muted-foreground">Search in</p>
          <div className="relative mb-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find a matter by name, code or client"
              aria-label="Find a matter"
              data-testid="chat-scope-search"
              className="w-full rounded-md border border-border bg-card py-1.5 pl-8 pr-2 text-[13px] placeholder:text-muted-foreground focus:outline-none"
            />
          </div>
          <ul role="listbox" className="max-h-[min(18rem,40vh)] overflow-y-auto">
            <li>
              <button
                type="button"
                role="option"
                aria-selected={!current && !allMatters}
                onClick={() => choose("auto")}
                data-testid="chat-scope-auto"
                className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-secondary"
              >
                <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", current || allMatters ? "invisible" : "text-wine")} />
                <span>
                  <span className="block text-[13px] font-medium">Auto</span>
                  <span className="block text-[12px] text-muted-foreground">Worked out from each question: a matter, a client, or everything</span>
                </span>
              </button>
            </li>
            <li>
              <button
                type="button"
                role="option"
                aria-selected={allMatters && !current}
                onClick={() => choose(null)}
                data-testid="chat-scope-all"
                className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-secondary"
              >
                <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", allMatters && !current ? "text-wine" : "invisible")} />
                <span>
                  <span className="block text-[13px] font-medium">All matters</span>
                  <span className="block text-[12px] text-muted-foreground">Everything you have access to</span>
                </span>
              </button>
            </li>
            {matters.isPending && <li className="px-2 py-1.5 text-[12px] text-muted-foreground">Loading matters…</li>}
            {matters.data?.items.length === 0 && <li className="px-2 py-1.5 text-[12px] text-muted-foreground">No matters match.</li>}
            {matters.data?.items.map((m) => (
              <li key={m.matter_id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={current?.matter_id === m.matter_id}
                  onClick={() => choose({ matter_id: m.matter_id, matter_code: m.matter_code, matter_number: m.matter_number, title: m.title })}
                  data-testid="chat-scope-option"
                  className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-secondary"
                >
                  <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", current?.matter_id === m.matter_id ? "text-wine" : "invisible")} />
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium">{m.title}</span>
                    <span className="block truncate font-mono text-xs text-muted-foreground">
                      {[m.matter_number || m.matter_code, m.client_name].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
