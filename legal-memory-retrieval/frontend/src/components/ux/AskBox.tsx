/**
 * One box to ask: the Assistant (drafts, answers about the practice with live record cards) or Ask the Firm
 * (finds what the firm already wrote, with citations). Enter sends; Shift+Enter starts a new line.
 */
import { useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowUp } from "lucide-react";
import { IconButton } from "@astryxdesign/core/IconButton";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { useSurface } from "@/api/surface";

type Mode = "assistant" | "ask";

const HINT: Record<Mode, string> = {
  assistant: "Draft, summarise, or ask about your matters, time and bills",
  ask: "Find what the firm has already written, with sources",
};

export function AskBox({ suggestions = [], placeholder, testId = "ask-box" }: {
  suggestions?: string[];
  placeholder?: string;
  testId?: string;
}) {
  const surface = useSurface();
  const navigate = useNavigate();
  const modes: Mode[] = [...(surface.assistant ? (["assistant"] as const) : []), ...(surface.ask ? (["ask"] as const) : [])];
  const [mode, setMode] = useState<Mode>(modes[0] ?? "ask");
  const [text, setText] = useState("");
  if (!modes.length) return null;

  const send = (q = text) => {
    const question = q.trim();
    if (!question) return;
    if (mode === "assistant") navigate(`/chat?${new URLSearchParams({ q: question, send: "1" })}`);
    else navigate(`/ask?${new URLSearchParams({ q: question })}`);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };

  return (
    <section aria-label="Ask" data-testid={testId}>
      <div className="rounded-[var(--radius-container)] border border-[var(--color-border-emphasized)] bg-[var(--color-background-card)] shadow-[0_1px_2px_rgb(0_0_0/0.04)] transition-colors focus-within:border-[var(--color-accent)]">
        <label className="sr-only" htmlFor={`${testId}-input`}>{mode === "assistant" ? "Ask the Assistant" : "Ask the Firm"}</label>
        <textarea
          id={`${testId}-input`}
          data-testid={`${testId}-input`}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          rows={2}
          placeholder={placeholder ?? (mode === "assistant" ? "What do you need? e.g. Which invoices are overdue?" : "What has the firm said about…")}
          className="block w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[15px] leading-6 text-[var(--color-text-primary)] outline-none placeholder:text-[var(--color-text-placeholder,var(--color-text-secondary))]"
        />
        <div className="flex items-center justify-between gap-3 px-3 pb-3 pt-1">
          <div className="flex min-w-0 items-center gap-3">
            {modes.length > 1 && (
              <SegmentedControl label="Ask whom" size="sm" value={mode} onChange={(v) => setMode(v as Mode)}>
                <SegmentedControlItem value="assistant" label="Assistant" />
                <SegmentedControlItem value="ask" label="Ask the Firm" />
              </SegmentedControl>
            )}
            <span className="hidden truncate text-[12px] text-[var(--color-text-secondary)] md:inline">{HINT[mode]}</span>
          </div>
          <IconButton label="Send" variant="primary" size="sm" icon={<ArrowUp size={16} />} isDisabled={!text.trim()} onClick={() => send()} />
        </div>
      </div>
      {suggestions.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-1.5" data-testid={`${testId}-suggestions`}>
          {suggestions.slice(0, 4).map((s) => (
            <button key={s} type="button" onClick={() => send(s)}
              className="max-w-full truncate rounded-full border border-[var(--color-border)] px-3 py-1 text-[12.5px] text-[var(--color-text-secondary)] transition-colors hover:border-[var(--color-border-emphasized)] hover:text-[var(--color-text-primary)]">
              {s}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
