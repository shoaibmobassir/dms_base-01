import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { groupNews, markFeedSeen, useFeed, useFeedSummary } from "@/api/feed";
import { Icon } from "@/components/common/primitives";
import { NewsRow, WaitingRows } from "@/components/shell/AttentionList";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useApp } from "@/context/AppContext";

/**
 * The bell: what is waiting on the person, then what is new for them. It reads the same lists as Updates and
 * shows the same count as the mark beside Updates. Opening it marks the news as seen (waiting items stay until
 * they are dealt with).
 */
export function Notifications() {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const summary = useFeedSummary();
  // Loaded before it opens, so keyboard focus lands on the first item, not on "See all updates" while it loads.
  const feed = useFeed(true);
  const count = (summary.data?.new ?? 0) + (summary.data?.waiting ?? 0);
  const waiting = feed.data?.waiting ?? [];
  const fresh = groupNews((feed.data?.news ?? []).filter((n) => n.is_new));

  const loaded = open && feed.isSuccess && !feed.isFetching;
  useEffect(() => {
    if (!loaded || !summary.data?.new) return;
    void markFeedSeen().then(() => queryClient.invalidateQueries({ queryKey: [identityKey, "me-feed-summary"] }));
  }, [loaded, summary.data?.new, identityKey, queryClient]);

  // Once closed, what was new is no longer new: the next opening shows the news as it is now.
  const toggle = (next: boolean) => {
    setOpen(next);
    if (!next) void queryClient.invalidateQueries({ queryKey: [identityKey, "me-feed"] });
  };
  const close = () => toggle(false);
  return (
    <DropdownMenu open={open} onOpenChange={toggle}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="relative rounded-md p-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
          aria-label={count ? `Notifications: ${count} waiting or new` : "Notifications"}
          data-testid="notifications"
        >
          <Icon name="notifications" style={{ fontSize: 20 }} />
          {count > 0 && (
            <span className="absolute right-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-wine-fill px-1 text-xs font-semibold leading-none text-primary-foreground" data-testid="notifications-count">
              {count > 99 ? "99+" : count}
            </span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-[70vh] w-[22rem] max-w-[calc(100vw-2rem)] overflow-y-auto p-1">
        {feed.isPending ? (
          <p className="px-3 py-4 text-sm text-muted-foreground">Loading…</p>
        ) : waiting.length === 0 && fresh.length === 0 ? (
          <p className="px-3 py-4 text-sm text-muted-foreground" data-testid="notifications-empty">Nothing is waiting on you, and nothing is new.</p>
        ) : (
          <div data-testid="notifications-list">
            {waiting.length > 0 && (
              <>
                <p className="px-3 pb-1 pt-2 text-xs font-semibold text-muted-foreground">Waiting on you</p>
                <WaitingRows waiting={waiting} compact onNavigate={close} />
              </>
            )}
            {fresh.length > 0 && (
              <>
                <p className="px-3 pb-1 pt-2 text-xs font-semibold text-muted-foreground">New</p>
                <ul>
                  {fresh.slice(0, 5).map((n, i) => (
                    <li key={`${n.link}-${n.at}-${i}`}><NewsRow n={n} compact onNavigate={close} /></li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
        <DropdownMenuItem asChild className="mt-1 cursor-pointer rounded-none border-t border-border px-3 py-2 text-xs font-semibold text-wine">
          <Link to="/updates" onClick={close} data-testid="notifications-all">See all updates</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
