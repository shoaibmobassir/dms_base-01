import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { EmptyState, Icon, PageHeader, SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

type NewsItem = {
  at: string | null; kind: "matter" | "document"; what: string; text: string; link: string
  matter_number: string | null; matter_title: string | null; is_new: boolean
};
type Waiting = { kind: string; count: number; text: string; link: string };
type Feed = { news: NewsItem[]; waiting: Waiting[] };
type Follows = { matters: { matter_id: string; matter_number: string | null; title: string }[]; documents: { document_id: string; doc_number: number | null; title: string }[] };

export function useFeedSummary() {
  const { identityKey } = useApp();
  return useQuery({
    queryKey: [identityKey, "me-feed-summary"],
    queryFn: () => apiFetch<{ new: number; waiting: number }>("/api/me/feed/summary"),
    enabled: Boolean(identityKey),
    refetchInterval: 120_000,
    refetchOnWindowFocus: "always",
  });
}

/** Follow or stop following a matter or a document; what others do there then shows under Updates. */
/** Follow or stop following a matter or document: what others do on it then shows under Updates. */
export function useFollowToggle(type: "matter" | "document", id: string, following: boolean) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  return async () => {
    try {
      await apiFetch(`/api/me/follows/${type}/${encodeURIComponent(id)}`, { method: following ? "DELETE" : "PUT" });
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(id) || q.queryKey.some((k) => typeof k === "string" && k.startsWith("me-")) });
      toast(following ? `No longer following this ${type}` : `Following this ${type}: what others do on it shows under Updates`);
    } catch (err) {
      toast(firmError(err));
    }
  };
}

export function FollowButton({ type, id, following, className, iconOnly }: { type: "matter" | "document"; id: string; following: boolean; className?: string; iconOnly?: boolean }) {
  const toggle = useFollowToggle(type, id, following);
  return (
    <button type="button" onClick={() => void toggle()} aria-pressed={following} data-testid={`follow-${type}`}
      title={following ? "Stop following" : `Be told what others do on this ${type}`}
      aria-label={iconOnly ? (following ? `Following this ${type}: stop` : `Follow this ${type}`) : undefined}
      className={cn("inline-flex min-h-9 items-center gap-1.5 rounded-md border border-border px-2.5 py-2 text-sm hover:bg-secondary", following ? "bg-wine-soft text-wine" : "bg-card", className)}>
      <Icon name={following ? "notifications_active" : "notifications"} style={{ fontSize: 18 }} />
      {iconOnly ? <span className="hidden xl:inline">{following ? "Following" : "Follow"}</span> : following ? "Following" : "Follow"}
    </button>
  );
}

/**
 * Updates (plan 21, S14): what is waiting on you, then what others did on the matters and documents you follow.
 * Opening the page marks the news as seen.
 */
export function UpdatesPage() {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const feed = useQuery({ queryKey: [identityKey, "me-feed"], queryFn: () => apiFetch<Feed>("/api/me/feed"), enabled: Boolean(identityKey) });
  const follows = useQuery({ queryKey: [identityKey, "me-follows"], queryFn: () => apiFetch<Follows>("/api/me/follows"), enabled: Boolean(identityKey) });
  // Seen once shown: the count in the navigation clears, the "new" marks stay for this visit.
  const loaded = feed.isSuccess;
  useEffect(() => {
    if (!loaded) return;
    void apiFetch("/api/me/feed/seen", { method: "POST" }).then(() => queryClient.invalidateQueries({ queryKey: [identityKey, "me-feed-summary"] }));
  }, [loaded, identityKey, queryClient]);

  const news = feed.data?.news ?? [];
  const waiting = feed.data?.waiting ?? [];
  const followed = (follows.data?.matters.length ?? 0) + (follows.data?.documents.length ?? 0);

  return (
    <div className="space-y-8" data-testid="updates-page">
      <PageHeader compact title="Updates" subtitle="What is waiting on you, and what others did on the matters and documents you follow." />
      {waiting.length > 0 && (
        <section data-testid="updates-waiting">
          <SectionLabel>Waiting on you</SectionLabel>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {waiting.map((w) => (
              <li key={w.kind}>
                <Link to={w.link} className="flex items-center gap-3 px-3 py-2.5 text-sm hover:bg-secondary/60" data-testid={`waiting-${w.kind}`}>
                  <Icon name="priority_high" className="text-wine" style={{ fontSize: 18 }} />
                  <span className="flex-1">{w.text}</span>
                  <Icon name="chevron_right" className="text-muted-foreground" style={{ fontSize: 18 }} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section data-testid="updates-news">
        <SectionLabel>From what you follow</SectionLabel>
        {feed.isPending ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : news.length === 0 ? (
          <EmptyState icon="notifications" title={followed ? "Nothing new on what you follow" : "You are not following anything yet"}
            description={followed ? undefined : "Open a matter or a document and choose Follow. What others add or change there will show here."} />
        ) : (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {news.map((n, i) => (
              <li key={`${n.link}-${n.at}-${i}`}>
                <Link to={n.link} className="flex items-start gap-3 px-3 py-2.5 text-sm hover:bg-secondary/60" data-testid="news-item">
                  <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.is_new ? "bg-wine" : "bg-transparent")} aria-label={n.is_new ? "New" : undefined} />
                  <span className="min-w-0 flex-1">
                    <span className="block">{n.text}</span>
                    <span className="block text-xs text-muted-foreground">
                      {[n.kind === "document" && n.matter_title ? `${n.matter_number ? `${n.matter_number} · ` : ""}${n.matter_title}` : null, n.at ? formatDateTime(n.at) : null].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
      {followed > 0 && (
        <section data-testid="updates-following">
          <SectionLabel>You follow</SectionLabel>
          <ul className="flex flex-wrap gap-2 text-sm">
            {(follows.data?.matters ?? []).map((m) => (
              <li key={m.matter_id}><Link to={`/matters/${encodeURIComponent(m.matter_id)}`} className="rounded-full border border-border px-3 py-1 hover:bg-secondary">{m.matter_number ? `${m.matter_number} · ` : ""}{m.title}</Link></li>
            ))}
            {(follows.data?.documents ?? []).map((d) => (
              <li key={d.document_id}><Link to={`/documents/${encodeURIComponent(d.document_id)}`} className="rounded-full border border-border px-3 py-1 hover:bg-secondary">{d.doc_number ? `${d.doc_number} · ` : ""}{d.title}</Link></li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
