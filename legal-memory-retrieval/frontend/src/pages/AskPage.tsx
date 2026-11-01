import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteAskHistory, listAskHistory, useAskStream, useQuestionIdeas } from "@/api/ask";
import { ApiError } from "@/api/client";
import type { AskScopeType } from "@/api/resources";
import type { AskHistoryItem, AskResult } from "@/api/types";
import { AIAnswer, AIAssembling, AIStreaming, AnswerActions, AnswerContext, useOpenCitedDocument } from "@/components/ai/AIAnswer";
import { AskComposer } from "@/components/ai/AskComposer";
import { DocumentPanelProvider, useDocumentPanel } from "@/components/ai/DocumentPanelDrawer";
import { KmPanel } from "@/components/ai/KmPanel";
import { MatterBrief } from "@/components/ai/MatterBrief";
import { ErrorState, Icon, SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

export function AskPage() {
  return (
    <DocumentPanelProvider>
      <AskView />
    </DocumentPanelProvider>
  );
}

function askedWhen(iso: string) {
  const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay
    ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** The member's saved answers (id is the reopen key, like a chat session). */
function RecentQuestions({
  currentId,
  onPick,
  limit,
}: {
  currentId?: string | null;
  onPick: (item: AskHistoryItem) => void;
  limit?: number;
}) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const key = [identityKey, "ask-history"];
  const [confirmClear, setConfirmClear] = useState(false);
  const history = useQuery({ queryKey: key, queryFn: () => listAskHistory(), enabled: !!identityKey });
  const items = (history.data?.items ?? []).slice(0, limit);
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });
  const removeOne = (id: string) => {
    void deleteAskHistory(id)
      .catch((err: unknown) => {
        // Already gone: the list is simply out of date.
        if (!(err instanceof ApiError) || err.status !== 404) throw err;
      })
      .then(refresh)
      .then(() => toast("Removed from recent questions"))
      .catch((err: unknown) => toast(err instanceof Error ? err.message : "Could not remove that question"));
  };

  if (!history.data?.items.length) return null;
  return (
    <div data-testid="ask-history">
      <div className="flex items-baseline justify-between gap-2">
        <SectionLabel>Recent questions</SectionLabel>
        {confirmClear ? (
          <span className="flex items-center gap-2 text-xs">
            <span className="text-muted-foreground">Delete all {history.data?.items.length} saved answers? This cannot be undone.</span>
            <button
              type="button"
              onClick={() => {
                setConfirmClear(false);
                void deleteAskHistory().then(refresh).then(() => toast("All saved answers deleted"));
              }}
              className="font-semibold text-destructive hover:underline"
              data-testid="ask-history-clear-confirm"
            >
              Delete
            </button>
            <button type="button" onClick={() => setConfirmClear(false)} className="text-muted-foreground hover:text-foreground">
              Keep
            </button>
          </span>
        ) : (
          <button
            type="button"
            onClick={() => setConfirmClear(true)}
            className="text-xs text-muted-foreground hover:text-destructive"
            data-testid="ask-history-clear"
          >
            Clear all
          </button>
        )}
      </div>
      <ul className="space-y-0.5">
        {items.map((h) => {
          const active = !!currentId && h.id === currentId;
          return (
            <li
              key={h.id}
              className={cn("group flex items-start gap-1 rounded-md", active ? "bg-wine-soft" : "hover:bg-secondary")}
              data-testid="ask-history-item"
            >
              <button
                type="button"
                onClick={() => onPick(h)}
                aria-current={active ? "page" : undefined}
                className="min-w-0 flex-1 px-3 py-2 text-left"
              >
                <span className={cn("line-clamp-2 text-sm", active ? "font-medium text-wine" : "text-foreground/85")}>{h.query}</span>
                <span className="mt-0.5 block truncate font-mono text-xs text-muted-foreground">
                  {[askedWhen(h.asked_at), h.scope].filter(Boolean).join(" · ")}
                </span>
              </button>
              <button
                type="button"
                aria-label={`Remove “${h.query}” from recent questions`}
                title="Remove"
                onClick={() => removeOne(h.id)}
                className="mr-1 mt-0.5 inline-flex h-8 w-8 items-center justify-center rounded text-muted-foreground hover:bg-background hover:text-foreground"
              >
                <Icon name="close" style={{ fontSize: 16 }} />
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function AskView() {
  const navigate = useNavigate();
  const { answerId } = useParams<{ answerId?: string }>();
  const [params] = useSearchParams();
  const q = params.get("q");
  const scope = params.get("scope");
  const follow = params.get("follow");
  const rawType = params.get("scopeType");
  const scopeType: AskScopeType = rawType === "matter" || rawType === "client" ? rawType : "auto";
  const ideas = useQuestionIdeas();
  // "Ask again" must rerun only the question on screen. This page stays mounted
  // across /ask and /ask/:id, so a leftover retry would search again for every
  // saved answer opened afterwards and trip the per-minute limit.
  const askedKey = `${answerId ?? ""}\0${q ?? ""}\0${scope ?? ""}\0${rawType ?? ""}\0${follow ?? ""}`;
  const [runKey, setRunKey] = useState(0);
  const [runFor, setRunFor] = useState(askedKey);
  if (runFor !== askedKey) {
    setRunFor(askedKey);
    setRunKey(0);
  }
  const refreshKey = runFor === askedKey ? runKey : 0;
  const panel = useDocumentPanel();
  const { identityKey } = useApp();
  const queryClient = useQueryClient();

  // After a fresh ask, replace ``?q=`` with ``/ask/{saved_id}`` so reloads open the store.
  const onSaved = useCallback(
    (savedId: string) => {
      if (answerId === savedId) return;
      navigate(`/ask/${savedId}`, { replace: true });
    },
    [answerId, navigate],
  );

  const ask = useAskStream({
    answerId: answerId ?? null,
    // Only stream from ``?q=`` when there is no answer id yet.
    query: answerId ? null : q,
    scope: scope ? { type: scopeType, value: scope } : null,
    followUpOf: answerId ? null : follow,
    runKey: refreshKey,
    onSaved,
  });

  const questionText = String(ask.result?.query ?? q ?? "");
  const context: AskResult | null =
    ask.result ??
    (ask.evidence
      ? {
          sources: ask.evidence.sources,
          resolved_scope: ask.evidence.resolved_scope,
          people: ask.evidence.people,
          matter_cards: ask.evidence.matter_cards,
          panel: ask.evidence.panel,
        }
      : null);

  const gathered = !!ask.evidence || ask.phase === "done";
  useEffect(() => {
    if ((answerId || q) && gathered) void queryClient.invalidateQueries({ queryKey: [identityKey, "ask-history"] });
  }, [answerId, q, gathered, identityKey, queryClient]);

  // A document in the panel opens with the passages the answer cites from it, or with nothing marked.
  const openDocument = useOpenCitedDocument(ask.result ?? undefined);
  const closePanel = panel?.close;
  useEffect(() => closePanel?.(), [answerId, q, closePanel]);

  const pick = (h: AskHistoryItem) => navigate(`/ask/${h.id}`);

  if (!answerId && !q) {
    return (
      <div className="mx-auto flex min-h-[70vh] w-full max-w-3xl flex-col justify-center px-6 py-8">
        <div className="mb-8 text-center">
          <h1 className="font-display text-5xl text-ink">What would you like to know?</h1>
          <p className="mt-4 text-muted-foreground">
            Ask the Firm answers only from the matters and documents you can open, and every statement links to its source.
          </p>
        </div>
        <AskComposer large examples={ideas} scopeLabel={scope ?? undefined} scopeType={scopeType} />
        <div className="mt-10">
          <RecentQuestions onPick={pick} limit={5} />
        </div>
      </div>
    );
  }

  const split = !!panel?.isOpen;
  const cards = context?.matter_cards ?? [];
  const km = context?.panel;
  const abstainedOnRecords = !!ask.result?.abstained && ask.result.status !== "not_found";
  // A no-match answer already says the records do not contain what was asked.
  // The passages retrieved along the way are not evidence, so they are not listed or highlighted.
  const nothingMatched =
    ask.result?.status === "not_found" ||
    ask.result?.reason === "no_matching_matter" ||
    ask.result?.reason === "scope_not_found";
  const scopeLabel = scope ?? (typeof ask.result?.scope === "string" ? ask.result.scope : null);
  const rateLimited = /HTTP 429|Rate limit exceeded/i.test(ask.error ?? "");
  const missingAnswer = ask.error === "That Ask answer is not available.";

  return (
    <div className={cn("mx-auto w-full px-6 py-8 lg:px-10 lg:py-10", split ? "max-w-3xl" : "max-w-[1180px]")}>
      <div className={cn("grid gap-8", !split && "lg:grid-cols-[200px_minmax(0,1fr)_260px]")}>
        {!split && (
          <aside className="order-2 lg:order-1">
            <RecentQuestions currentId={answerId} onPick={pick} />
          </aside>
        )}

        <div className="order-1 min-w-0 lg:order-2">
          {scopeLabel && (
            <div className="mb-4 inline-flex items-center gap-1.5 rounded-md bg-wine-soft px-2.5 py-1 text-xs font-semibold text-wine">
              <Icon name="target" style={{ fontSize: 15 }} /> Scope: {scopeLabel}
            </div>
          )}
          <header className="mb-8 animate-rise">
            {ask.result?.follow_up_of && ask.result.follow_up_query ? (
              <Link
                to={`/ask/${ask.result.follow_up_of}`}
                className="mb-3 inline-flex max-w-full items-center gap-1.5 text-xs text-muted-foreground hover:text-wine"
                data-testid="ask-follows"
              >
                <Icon name="subdirectory_arrow_right" style={{ fontSize: 15 }} />
                <span className="truncate">In reply to: {ask.result.follow_up_query}</span>
              </Link>
            ) : null}
            <h1 className="max-w-2xl text-balance font-display text-2xl leading-tight text-ink sm:text-[32px]" data-testid="ask-question">
              {questionText || "…"}
            </h1>
          </header>
          {ask.phase === "gathering" && <AIAssembling />}
          {(ask.phase === "writing" || ask.phase === "verifying") && (
            <AIStreaming keyFinding={ask.keyFinding} text={ask.text} verifying={ask.phase === "verifying"} />
          )}
          {ask.phase === "error" && (
            <ErrorState
              title={rateLimited ? "Ask the Firm needs a minute" : "The answer could not be produced"}
              description={
                rateLimited
                  ? "Too many questions were sent in the last minute. Wait a minute, then try again. Your question is kept above."
                  : missingAnswer
                    ? "That saved answer is no longer available. Ask the question again from the box below."
                    : "The firm's search did not finish. Your question is kept above: try again now, or in a few minutes."
              }
              details={ask.error && ask.error !== "Unknown error" && !rateLimited && !missingAnswer ? ask.error : undefined}
              onRetry={() => setRunKey((k) => k + 1)}
            />
          )}
          {ask.phase === "done" && ask.result && (
            <div>
              {ask.fromCache && (
                <div className="mb-3 flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span data-testid="ask-from-cache">This is a saved answer: the firm's records were not searched again.</span>
                  <button
                    type="button"
                    className="font-medium text-wine hover:underline"
                    data-testid="ask-refresh"
                    onClick={() => setRunKey((k) => k + 1)}
                  >
                    Ask again
                  </button>
                </div>
              )}
              <AIAnswer result={ask.result} onRetry={() => setRunKey((k) => k + 1)} />
              {!ask.result.abstained && (
                <div className="mt-6">
                  <AnswerActions result={ask.result} question={questionText} />
                </div>
              )}
            </div>
          )}
          {km && !nothingMatched && (km.matters.length > 0 || km.people.length > 0) && ask.phase !== "error" && (
            <div className="mt-10">
              {abstainedOnRecords && <p className="mb-2 text-xs text-muted-foreground">Closest records found:</p>}
              <KmPanel
                panel={km}
                question={questionText}
                onOpenDocument={(id, title) => openDocument(id, title)}
              />
            </div>
          )}
          {cards.length === 1 && !abstainedOnRecords && !nothingMatched && (
            <div className="mt-10">
              <MatterBrief cards={cards} />
            </div>
          )}
          <div className="mt-10">
            <SectionLabel>Ask a follow-up</SectionLabel>
            <AskComposer
              scopeLabel={scopeLabel ?? undefined}
              scopeType={scopeType}
              followUpOf={ask.phase === "done" ? (ask.result?.saved_id as string | undefined) ?? answerId ?? null : null}
              placeholder="Ask a follow-up question. The earlier question and scope carry over."
            />
          </div>
        </div>

        {!split && (
          <aside className="order-3 hidden lg:block">
            {context && <AnswerContext result={context} withPanel={!!km || nothingMatched} />}
          </aside>
        )}
      </div>
    </div>
  );
}
