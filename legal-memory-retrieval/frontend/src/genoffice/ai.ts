/**
 * The Word editor's AI calls. GenOffice's agent runs in the page and edits the document through its own tools; only
 * the model call leaves the page, and it goes to Precentis (`/api/editor/documents/<id>/ai/v1`, OpenAI-compatible),
 * which uses the firm's model and keys, counts the member's usage, records the call and marks text aimed at an AI.
 * GenOffice's own OpenAI-compatible client speaks to it; the session cookie and CSRF header authenticate.
 */
import type { AiChatRequest, AiChatResponse, AiStreamChunk, AiStreamRequest } from "../../vendor/genoffice/apps/docs/src/shared/ipc";
import { chatOpenAiCompatible, streamOpenAiCompatible } from "../../vendor/genoffice/packages/ai-provider/src/protocols/openai-compatible";
import { createStreamWatchdog } from "../../vendor/genoffice/packages/ai-provider/src/watchdog";
import { authHeaders } from "@/api/client";

const handlers = new Set<(chunk: AiStreamChunk) => void>();
const running = new Map<string, AbortController>();
const MAX_TOKENS = 8000;

// absolute: GenOffice's client parses the address with new URL(), which refuses a path on its own
export const endpoint = (documentId: string) =>
  `${location.origin}/api/editor/documents/${encodeURIComponent(documentId)}/ai/v1`;

export function onAiChunk(handler: (chunk: AiStreamChunk) => void): () => void {
  handlers.add(handler);
  return () => handlers.delete(handler);
}

function emit(chunk: AiStreamChunk): void {
  for (const h of handlers) h(chunk);
}

export async function aiStream(documentId: string, request: AiStreamRequest): Promise<void> {
  const abort = new AbortController();
  running.set(request.requestId, abort);
  const requestId = request.requestId;
  const config = { apiKey: "", model: request.settings.providers.custom?.model ?? "firm-default" };
  try {
    await streamOpenAiCompatible(endpoint(documentId), config, request.system, request.messages, request.tools ?? [],
      Math.min(request.maxTokens ?? MAX_TOKENS, MAX_TOKENS), {
        signal: abort.signal,
        onDelta: (text) => emit({ requestId, type: "delta", text }),
        onReasoningDelta: (text) => emit({ requestId, type: "reasoning", text }),
        onToolCall: (toolCall) => emit({ requestId, type: "tool-call", toolCall }),
        onUsage: (usage) => emit({ requestId, type: "usage", usage }),
        onStopReason: (stopReason) => emit({ requestId, type: "done", stopReason }),
        onActivity: () => emit({ requestId, type: "ping" }),
      }, { headers: authHeaders() });
    emit({ requestId, type: "done" });
  } catch (err) {
    if (!abort.signal.aborted) {
      const message = err instanceof Error ? err.message : String(err);
      emit({ requestId, type: "error", error: friendly(message), errorCode: /429|limit/i.test(message) ? "overloaded" : undefined });
    }
  } finally {
    running.delete(requestId);
  }
}

export function cancelAiStream(requestId: string): void {
  running.get(requestId)?.abort();
}

export async function aiChat(documentId: string, request: AiChatRequest): Promise<AiChatResponse> {
  const abort = new AbortController();
  const wd = createStreamWatchdog(abort.signal);
  const config = { apiKey: "", model: request.settings.providers.custom?.model ?? "firm-default" };
  try {
    return await chatOpenAiCompatible(wd, endpoint(documentId), config, request.system, request.user, { headers: authHeaders() });
  } catch (err) {
    return { ok: false, error: friendly(err instanceof Error ? err.message : String(err)) };
  }
}

/** The server's refusals (usage limit, not allowed) arrive as HTTP errors with a detail a lawyer can read. */
function friendly(message: string): string {
  const detail = /"detail"\s*:\s*"([^"]+)"/.exec(message)?.[1];
  return detail ?? message;
}
