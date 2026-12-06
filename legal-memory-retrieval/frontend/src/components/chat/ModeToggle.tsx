import { PenLine, Search } from "lucide-react";
import { cn } from "@/lib/utils";

/** How the next message is handled: searched in the firm's records, or worked on by the Assistant. */
export type ChatMode = "search" | "assistant";

const MODES = [
  { id: "search", label: "Search", icon: Search, hint: "Answers from the firm's records, with sources" },
  { id: "assistant", label: "Assistant", icon: PenLine, hint: "Draft, review and compare documents" },
] as const;

export function ModeToggle({ mode, onChange, disabled }: { mode: ChatMode; onChange: (mode: ChatMode) => void; disabled?: boolean }) {
  return (
    <div role="radiogroup" aria-label="Mode" data-testid="composer-mode" className="inline-flex h-9 items-center gap-0.5 rounded-full border border-border bg-secondary/50 p-0.5">
      {MODES.map((m) => {
        const on = m.id === mode;
        return (
          <button
            key={m.id}
            type="button"
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            disabled={disabled}
            title={m.hint}
            data-testid={`mode-${m.id}`}
            onClick={() => onChange(m.id)}
            onKeyDown={(e) => {
              if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
              e.preventDefault();
              const other = m.id === "search" ? "assistant" : "search";
              onChange(other);
              e.currentTarget.parentElement?.querySelector<HTMLElement>(`[data-testid="mode-${other}"]`)?.focus();
            }}
            className={cn(
              "inline-flex h-full items-center gap-1.5 rounded-full px-3 text-xs font-medium transition-colors disabled:opacity-60",
              on ? "bg-card text-wine shadow-sm" : "text-muted-foreground hover:text-foreground",
            )}
          >
            <m.icon className="h-3.5 w-3.5" />
            {m.label}
          </button>
        );
      })}
    </div>
  );
}
