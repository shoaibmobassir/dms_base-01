import type { Attachment, AskResult, ChatMessage } from "@/api/types";

export type UiMessage = ChatMessage & {
  status?: "streaming" | "stopped" | "error";
  error?: string;
  prompt?: string;
  promptFiles?: Attachment[];
  /** A Search answer being found. */
  search?: SearchLive;
};

export type SearchLive = { phase: "gathering" | "writing" | "verifying"; standalone?: string; evidence?: AskResult };

/** The checked answer kept on a Search turn (server: app/chat/search_turns.py). */
export type SearchSaved = { type: "search_result"; result: AskResult; standalone?: string; followups?: string[] };

export const searchResultOf = (m: UiMessage): SearchSaved | undefined =>
  (m.events ?? []).find((e) => e.type === "search_result") as unknown as SearchSaved | undefined;

/** Whether a message was asked in Search mode (a question says so itself). */
export const askedAsSearch = (m: UiMessage | undefined): boolean => !!m && (m.events ?? []).some((e) => e.type === "search_turn");
