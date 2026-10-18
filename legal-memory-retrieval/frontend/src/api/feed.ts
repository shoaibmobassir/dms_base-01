import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { useApp } from "@/context/AppContext";

/**
 * Updates and the bell read the same two lists from the server, so the count beside Updates, the count on the
 * bell and the Updates page always agree. "Waiting" stays until it is dealt with; "news" stops counting once seen.
 */
export type NewsItem = {
  at: string | null; kind: "matter" | "document" | "comment"; what: string; text: string; detail?: string; link: string
  matter_number: string | null; matter_title: string | null; is_new: boolean
};
export type WaitingItem = { title: string; detail: string | null; date?: string | null; link: string };
export type Waiting = { kind: string; count: number; text: string; link: string; items?: WaitingItem[] };
export type Feed = { news: NewsItem[]; waiting: Waiting[] };

/** Query keys every change in the app refreshes (see main.tsx). */
export const ATTENTION_KEYS = ["me-feed", "me-feed-summary", "my-work"];

export function useFeed(enabled = true) {
  const { identityKey } = useApp();
  return useQuery({
    queryKey: [identityKey, "me-feed"],
    queryFn: () => apiFetch<Feed>("/api/me/feed"),
    enabled: Boolean(identityKey) && enabled,
  });
}

export function useFeedSummary() {
  const { identityKey } = useApp();
  return useQuery({
    queryKey: [identityKey, "me-feed-summary"],
    queryFn: () => apiFetch<{ new: number; waiting: number }>("/api/me/feed/summary"),
    enabled: Boolean(identityKey),
    refetchInterval: 60_000,
    refetchOnWindowFocus: "always",
  });
}

/** Mark the news as seen: the counts drop, the "new" dots on what is already shown stay for this visit. */
export async function markFeedSeen() {
  await apiFetch("/api/me/feed/seen", { method: "POST" });
}
