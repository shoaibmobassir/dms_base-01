import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, PanelLeftClose } from "lucide-react";
import { deleteAskHistory, listAskHistory, useAskStream, useQuestionIdeas } from "@/api/ask";
import { ApiError } from "@/api/client";
import type { AskScopeType } from "@/api/resources";
import type { AskHistoryItem, AskResult } from "@/api/types";
import { AIAssembling, AIStreaming } from "@/components/ai/AIAnswer";
import { AskResults } from "@/components/ai/AskResults";
import { AskComposer } from "@/components/ai/AskComposer";
import { DocumentPanelProvider, useDocumentPanel } from "@/components/ai/DocumentPanelDrawer";
import { ErrorState, Icon, SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { keys } from "@/lib/keys";
import { useMediaQuery } from "@/lib/use-media-query";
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
  onHide,
}: {
  currentId?: string | null;
  onPick: (item: AskHistoryItem) => void;
  limit?: number;
  onHide?: () => void;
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
      <div className="mb-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          {onHide && (
            <button
              type="button"
              onClick={onHide}
              title={`Hide recent questions (${keys("⌥H")})`}
              aria-label="Hide recent questions"
              className="-ml-1.5 rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
              data-testid="ask-history-hide"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
          )}
          <SectionLabel className="mb-0">Recent questions</SectionLabel>
        </div>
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
                <span dir="auto" className={cn("line-clamp-2 text-sm", active ? "font-medium text-wine" : "text-foreground/85")}>{h.query}</span>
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
  const [editKey, setEditKey] = useState<string | null>(null);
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

  const closePanel = panel?.close;
  useEffect(() => closePanel?.(), [answerId, q, closePanel]);

  const pick = (h: AskHistoryItem) => navigate(`/ask/${h.id}`);
  const wide = useMediaQuery("(min-width: 1200px)");
  // Like the Assistant's history: shown until hidden, and the choice is remembered.
  const [historyShown, setHistoryShown] = useState(() => {
    try {
      return window.localStorage.getItem("ask.historyOpen") !== "0";
    } catch {
      return true;
    }
  });
  const showHistory = useCallback((open: boolean) => {
    setHistoryShown(open);
    try {
      window.localStorage.setItem("ask.historyOpen", open ? "1" : "0");
    } catch {
      // storage unavailable
    }
  }, []);
  // Alt+H (Option+H) shows or hides the recent questions, as in the Assistant.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || e.metaKey || e.ctrlKey || e.code !== "KeyH") return;
      e.preventDefault();
      showHistory(!historyShown);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [historyShown, showHistory]);

  if (!answerId && !q) {
    return (
      <div className="mx-auto flex min-h-[70vh] w-full max-w-3xl flex-col justify-center px-6 py-8">
        <div className="mb-8 text-center">
          <h1 className="text-[26px] font-semibold tracking-[-0.015em] text-ink">What would you like to know?</h1>
          <p className="mt-2 text-sm text-muted-foreground">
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
  const railRoom = wide && !split;
  const rail = railRoom && historyShown;
  const scopeLabel = scope ?? (typeof ask.result?.scope === "string" ? ask.result.scope : null);
  const resultScopeType = ask.result?.scope_type;
  const composerScopeType = scope ? scopeType
    : resultScopeType === "matter" || resultScopeType === "client" ? resultScopeType : "auto";
  const editing = editKey === askedKey && !!questionText;
  const rateLimited = /HTTP 429|Rate limit exceeded/i.test(ask.error ?? "");
  const missingAnswer = ask.error === "That Ask answer is not available.";
  const retry = () => setRunKey((k) => k + 1);
  // Where the question landed: client › matter, each a link (the matter the answer settled on).
  const card = context?.matter_cards?.length === 1 ? context.matter_cards[0] : null;
  const pending =
    ask.phase === "gathering" ? (
      <AIAssembling />
    ) : ask.phase === "writing" || ask.phase === "verifying" ? (
      <AIStreaming keyFinding={ask.keyFinding} text={ask.text} verifying={ask.phase === "verifying"} />
    ) : null;

  return (
    // Recent questions stay in view beside the answer, as the Assistant keeps its conversations. With a document
    // open beside the answer the room goes to the document, and the list follows the composer instead.
    <div className={cn("mx-auto w-full px-6 py-8 lg:px-10", split ? "max-w-3xl" : "max-w-[1600px]")}>
      <div className={cn(rail && "grid grid-cols-[232px_minmax(0,1fr)] gap-8")}>
        {rail && (
          <aside data-testid="ask-history-rail">
            <div className="sticky top-6 max-h-[calc(100vh-6rem)] overflow-y-auto pr-1">
              <RecentQuestions currentId={answerId} onPick={pick} limit={30} onHide={() => showHistory(false)} />
            </div>
          </aside>
        )}
        <div className="min-w-0">
          <nav className="mb-3 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground" aria-label="Where this answer comes from" data-testid="ask-breadcrumb">
            {railRoom && !historyShown && (
              <button
                type="button"
                onClick={() => showHistory(true)}
                title={`Show recent questions (${keys("⌥H")})`}
                className="mr-2 inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md border border-border bg-card px-2.5 text-xs font-medium text-foreground hover:bg-secondary"
                data-testid="ask-history-toggle"
              >
                <History className="h-3.5 w-3.5 text-muted-foreground" />
                Recent questions
              </button>
            )}
            <Link to="/ask" className="hover:text-wine">Ask the Firm</Link>
            {card?.client_name && (
              <>
                <Icon name="chevron_right" style={{ fontSize: 14 }} aria-hidden />
                <span>{card.client_name}</span>
              </>
            )}
            {card && (
              <>
                <Icon name="chevron_right" style={{ fontSize: 14 }} aria-hidden />
                <Link to={`/matters/${card.matter_id}`} className="font-medium text-foreground hover:text-wine">
                  {card.matter_code} · {card.title}
                </Link>
              </>
            )}
            {!card && scopeLabel && (
              <>
                <Icon name="chevron_right" style={{ fontSize: 14 }} aria-hidden />
                <span className="font-medium text-foreground">Scope: {scopeLabel}</span>
              </>
            )}
          </nav>
          <header className="mb-6 flex items-start justify-between gap-4 animate-rise">
            <div className="min-w-0 flex-1">
              {ask.result?.follow_up_of && ask.result.follow_up_query ? (
                <Link
                  to={`/ask/${ask.result.follow_up_of}`}
                  className="mb-2 inline-flex max-w-full items-center gap-1.5 text-xs text-muted-foreground hover:text-wine"
                  data-testid="ask-follows"
                >
                  <Icon name="subdirectory_arrow_right" style={{ fontSize: 15 }} />
                  <span className="truncate">In reply to: {ask.result.follow_up_query}</span>
                </Link>
              ) : null}
              <h1 dir="auto" className="max-w-3xl text-balance font-display text-2xl leading-tight text-ink sm:text-[32px]" data-testid="ask-question">
                {questionText || "…"}
              </h1>
            </div>
            <Link
              to="/ask"
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-secondary"
              data-testid="ask-new"
            >
              <Icon name="add" style={{ fontSize: 16 }} /> New question
            </Link>
          </header>

          {questionText && (ask.phase === "done" || ask.phase === "error") && (
            <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
              <button
                type="button"
                className="font-medium text-wine hover:underline"
                onClick={() => setEditKey(editing ? null : askedKey)}
                aria-expanded={editing}
                aria-controls="ask-edit-question"
              >
                {editing ? "Cancel edit" : "Edit question"}
              </button>
              <Link to="/search?kind=document" className="text-muted-foreground hover:text-wine hover:underline">
                Search documents
              </Link>
            </div>
          )}
          <div id="ask-edit-question">
            {editing && (
              <div className="mb-5 max-w-3xl">
                <AskComposer
                  key={askedKey}
                  initialQuestion={questionText}
                  autoFocus
                  scopeLabel={scopeLabel ?? undefined}
                  scopeType={composerScopeType}
                  followUpOf={ask.result?.follow_up_of ?? follow}
                />
              </div>
            )}
          </div>

          {ask.phase === "done" && ask.fromCache && (
            <div className="mb-3 flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span data-testid="ask-from-cache">This is a saved answer: the firm's records were not searched again.</span>
              <button type="button" className="font-medium text-wine hover:underline" data-testid="ask-refresh" onClick={retry}>
                Ask again
              </button>
            </div>
          )}

          {ask.phase === "error" ? (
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
              onRetry={retry}
            />
          ) : ask.phase === "done" && ask.result ? (
            <AskResults result={ask.result} question={questionText} onRetry={retry} narrow={split} rail={rail} />
          ) : context && pending ? (
            <AskResults result={context} question={questionText} onRetry={retry} narrow={split} rail={rail} pending={pending} />
          ) : (
            pending
          )}

          {/* One question, one answer: a new question starts afresh rather than following on from this one. */}
          <div className="mt-8 max-w-3xl">
            <SectionLabel>Ask another question</SectionLabel>
            <AskComposer scopeLabel={scopeLabel ?? undefined} scopeType={composerScopeType} placeholder="Ask the firm a new question." />
          </div>
          {!railRoom && (
            <div className="mt-8">
              <RecentQuestions currentId={answerId} onPick={pick} limit={6} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
