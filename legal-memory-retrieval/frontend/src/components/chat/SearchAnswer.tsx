import { useMemo } from "react";
import type { AskResult } from "@/api/types";
import { AIAssembling, AIStreaming } from "@/components/ai/AIAnswer";
import { AskResults } from "@/components/ai/AskResults";
import { DocumentPanelBridge } from "@/components/ai/DocumentPanelDrawer";
import { sourceFromCitation, type PanelSource } from "@/components/chat/CitationDocumentPanel";
import type { UiMessage } from "@/components/chat/chatTypes";
import { searchResultOf } from "@/components/chat/chatTypes";
import { Icon } from "@/components/common/primitives";

/**
 * A Search turn's answer: Ask the Firm's checked answer and the records behind it, in the conversation. While it is
 * found, the steps are shown; a draft is never shown before it is checked.
 */
export function SearchAnswer({
  message,
  question,
  isLast,
  streaming,
  onOpenSource,
  onAsk,
}: {
  message: UiMessage;
  /** What the member typed. */
  question: string;
  isLast: boolean;
  streaming: boolean;
  onOpenSource: (s: Omit<PanelSource, "nonce"> | null) => void;
  /** Ask in Search mode: a suggested follow-up, or the same question again. */
  onAsk: (text: string) => void;
}) {
  const saved = searchResultOf(message);
  const live = message.search;
  const result = saved?.result;
  const standalone = saved?.standalone || live?.standalone || "";
  // Citations and document rows open in the conversation's own document panel.
  const panel = useMemo(
    () => ({
      isOpen: false,
      openCitation: (c: Parameters<typeof sourceFromCitation>[0]) => onOpenSource(sourceFromCitation(c, 0)),
      openDocument: (documentId: string, opts?: { title?: string; snippet?: string; label?: string }) =>
        onOpenSource({ documentId, title: opts?.title, label: opts?.label ?? "Document", quotes: opts?.snippet ? [{ page: null, quote: opts.snippet }] : [] }),
      close: () => {},
    }),
    [onOpenSource],
  );
  const again = isLast && !streaming ? () => onAsk(question) : undefined;
  const scope = (result ?? live?.evidence)?.resolved_scope as { matters?: { title: string; matter_code: string }[] } | null | undefined;
  const matter = scope?.matters?.length === 1 ? scope.matters[0] : null;

  if (!result && !live) {
    const failed = message.status === "error" || (message.events ?? []).some((e) => e.type === "error");
    return (
      <div className="rounded-lg border border-border bg-card p-4 text-sm" data-testid="search-unfinished">
        <p className="text-foreground">
          {failed ? message.error || "The firm's search did not finish." : "The search was stopped before an answer was ready."}
        </p>
        {again && (
          <button type="button" onClick={again} className="mt-2 font-medium text-wine hover:underline" data-testid="search-retry">
            Search again
          </button>
        )}
      </div>
    );
  }

  return (
    <DocumentPanelBridge value={panel}>
      <div className="space-y-3" data-testid="search-answer">
        {(standalone || matter) && (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground" data-testid="search-context">
            <Icon name="manage_search" style={{ fontSize: 15 }} aria-hidden />
            {standalone && <span data-testid="search-standalone">Searched for: {standalone}</span>}
            {standalone && matter && <span aria-hidden>·</span>}
            {matter && <span>{matter.matter_code} · {matter.title}</span>}
          </p>
        )}
        {result?.reason === "source_access_changed" ? (
          <div className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground" data-testid="search-withdrawn">
            {String(result.answer || "This answer is no longer shown because one or more of its sources is no longer available to you.")}
          </div>
        ) : result ? (
          <AskResults result={result} question={question} onRetry={again ?? (() => {})} narrow compact />
        ) : live?.evidence ? (
          <AskResults result={live.evidence as AskResult} question={question} onRetry={() => {}} narrow compact
            pending={<AIStreaming keyFinding="" text={live.phase === "writing" ? "…" : ""} verifying={live.phase === "verifying"} />} />
        ) : (
          <AIAssembling />
        )}
        {isLast && !streaming && (saved?.followups?.length ?? 0) > 0 && (
          <div data-testid="search-followups">
            <div className="meta-label mb-1.5">Follow up</div>
            <div className="flex flex-col items-start gap-1.5">
              {saved!.followups!.map((idea) => (
                <button key={idea} type="button" onClick={() => onAsk(idea)} data-testid="search-followup"
                  className="inline-flex items-start gap-2 rounded-2xl border border-border bg-card px-3.5 py-2 text-left text-[13px] text-foreground transition-colors hover:border-wine/40 hover:bg-wine-soft">
                  <Icon name="subdirectory_arrow_right" className="shrink-0 text-muted-foreground" style={{ fontSize: 16 }} aria-hidden />
                  {idea}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </DocumentPanelBridge>
  );
}
