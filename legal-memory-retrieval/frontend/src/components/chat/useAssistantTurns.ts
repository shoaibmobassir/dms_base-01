import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { answerInputs, searchFollowups, streamMessage, streamSearch, type OpenDocument, type PlaybookChoice, type StreamHandlers } from "@/api/chat";
import type { AskResult, Attachment, PlanChoices } from "@/api/types";
import type { SearchLive, UiMessage } from "@/components/chat/chatTypes";

/** The answer's last question step has not been answered yet. */
function pausedOnQuestions(m: UiMessage): boolean {
  const events = m.events ?? [];
  const asked = events.map((e) => e.type).lastIndexOf("ask_inputs");
  return asked >= 0 && events.map((e) => e.type).lastIndexOf("inputs_answered") < asked;
}

/**
 * The turns of one Assistant conversation, shared by the Assistant page and the workbench (plan 38): ask a question
 * and stream its answer into the thread, continue an answer that paused on questions, stop, and keep the thread.
 * Where the conversation lives (creating it, the URL, the composer) stays with each surface.
 */
export function useAssistantTurns({ onTitle, onSettled }: { onTitle?: () => void; onSettled?: () => void } = {}) {
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  /** Change the answer being written (always the thread's last message). */
  const patchLast = useCallback(
    (fn: (m: UiMessage) => UiMessage) =>
      setMessages((prev) => {
        const last = prev[prev.length - 1];
        return last?.role === "assistant" ? [...prev.slice(0, -1), fn(last)] : prev;
      }),
    [],
  );

  const handlers = (): StreamHandlers => ({
    onDelta: (t) => patchLast((m) => ({ ...m, content: m.content + t })),
    // The server re-sends the answer after checking every statement against its source.
    onFinalText: (t) => patchLast((m) => ({ ...m, content: t, citations: [] })),
    onEvent: (ev) => patchLast((m) => ({ ...m, events: [...(m.events ?? []), ev] })),
    onCitation: (c) => patchLast((m) => ({ ...m, citations: [...(m.citations ?? []), c] })),
    onTitle: () => onTitle?.(),
    onError: (message) => patchLast((m) => ({ ...m, status: "error", error: message })),
    onStart: (messageId) => patchLast((m) => ({ ...m, id: messageId })),
  });

  const run = async (call: (signal: AbortSignal) => Promise<void>): Promise<"done" | "stopped" | "conflict" | "failed"> => {
    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await call(controller.signal);
      // An answer that ended on questions can continue once they are answered (the server kept its state; if it
      // could not, continuing answers 409 and the answers go as a message).
      patchLast((m) => ({ ...(m.status === "streaming" ? { ...m, status: undefined } : m), resumable: pausedOnQuestions(m) }));
      return "done";
    } catch (err) {
      if (controller.signal.aborted) {
        patchLast((m) => ({ ...m, status: "stopped" }));
        return "stopped";
      }
      if (err instanceof ApiError && err.status === 409) {
        patchLast((m) => ({ ...m, status: undefined }));
        return "conflict";
      }
      patchLast((m) => ({ ...m, status: "error", error: err instanceof Error ? err.message : "The request failed" }));
      return "failed";
    } finally {
      abortRef.current = null;
      setStreaming(false);
      onSettled?.();
    }
  };

  /** Ask in conversation ``sessionId``: the question and an empty answer join the thread, and the answer streams in. */
  const ask = async (sessionId: string, content: string, files: Attachment[], plan?: PlanChoices, playbook?: PlaybookChoice,
                     openDocument?: OpenDocument) => {
    const now = new Date().toISOString();
    setMessages((prev) => [
      ...prev,
      { role: "user", content, files, created_at: now },
      { role: "assistant", content: "", events: [], citations: [], status: "streaming", prompt: content, promptFiles: files, created_at: now },
    ]);
    return run((signal) => streamMessage(sessionId, content, handlers(), signal, { files, plan, playbook, openDocument }));
  };

  /**
   * Ask in Search mode in conversation ``sessionId``. The answer arrives whole, once checked; suggested follow-ups
   * are fetched after it is on screen so they never delay it.
   */
  const search = async (sessionId: string, content: string, plan?: PlanChoices) => {
    const now = new Date().toISOString();
    setMessages((prev) => [
      ...prev,
      { role: "user", content, events: [{ type: "search_turn" }], created_at: now },
      { role: "assistant", content: "", events: [], citations: [], status: "streaming", search: { phase: "gathering" }, created_at: now },
    ]);
    let messageId = "";
    let answer: AskResult | null = null;
    const live = (change: Partial<SearchLive>) =>
      patchLast((m) => (m.search ? { ...m, search: { ...m.search, ...change } } : m));
    const outcome = await run((signal) => streamSearch(sessionId, content, {
      ...handlers(),
      onStart: (id) => {
        messageId = id;
        patchLast((m) => ({ ...m, id }));
      },
      onError: (message) => patchLast((m) => ({ ...m, status: "error", error: message, search: undefined })),
      onEvent: (ev) => {
        const data = ev as unknown as Record<string, unknown>;
        if (ev.type === "search_standalone") live({ standalone: String(data.question ?? "") });
        else if (ev.type === "search_evidence") live({ evidence: data as unknown as AskResult });
        else if (ev.type === "search_progress") live({ phase: data.phase === "verifying" ? "verifying" : "writing" });
        else if (ev.type === "search_result") {
          const result = data.result as AskResult;
          answer = result;
          patchLast((m) => ({
            ...m,
            search: undefined,
            status: undefined,
            content: [result.key_finding, result.answer].filter(Boolean).join("\n\n"),
            citations: result.abstained ? [] : result.span_citations ?? [],
            events: [{ type: "search_result", result, standalone: data.standalone, followups: [] }],
          }));
        }
      },
    }, signal, plan));
    // Stopped or failed before the answer: nothing is left "searching".
    patchLast((m) => (m.search ? { ...m, search: undefined } : m));
    const found = answer as AskResult | null;
    if (outcome === "done" && messageId && found && !found.abstained) {
      searchFollowups(sessionId, messageId)
        .then(({ items }) =>
          setMessages((prev) => prev.map((m) => (m.id === messageId
            ? { ...m, events: (m.events ?? []).map((e) => (e.type === "search_result" ? { ...e, followups: items } : e)) }
            : m))))
        .catch(() => {}); // suggestions are optional
    }
    return outcome;
  };

  /**
   * Continue the answer that paused on questions, with the lawyer's answers. "conflict": it can no longer continue
   * (a newer message, or answered elsewhere); the caller sends the answers as a new message instead.
   */
  const continueAnswer = async (sessionId: string, messageId: string, answers: Record<string, string | string[]>) => {
    patchLast((m) => ({ ...m, resumable: false, status: "streaming" }));
    return run((signal) => answerInputs(sessionId, messageId, answers, handlers(), signal));
  };

  const stop = useCallback(() => abortRef.current?.abort(), []);

  return { messages, setMessages, streaming, ask, search, continueAnswer, stop };
}
