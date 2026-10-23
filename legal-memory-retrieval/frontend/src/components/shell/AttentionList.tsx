import type React from "react";
import { Link } from "react-router-dom";
import type { NewsItem, Waiting } from "@/api/feed";
import { Icon } from "@/components/common/primitives";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

/** In the bell, each row is a menu item (arrow keys move between them); on the Updates page, a plain link. */
function Row({ menu, children }: { menu?: boolean; children: React.ReactElement }) {
  return menu ? <DropdownMenuItem asChild className="cursor-pointer p-0 focus:bg-secondary/60">{children}</DropdownMenuItem> : children;
}

/**
 * What is waiting on the person, named where the server names it. The bell and the Updates page both show
 * this, so they list the same things.
 */
export function WaitingRows({ waiting, compact, onNavigate }: { waiting: Waiting[]; compact?: boolean; onNavigate?: () => void }) {
  const row = cn("flex items-start gap-3 text-sm hover:bg-secondary/60", compact ? "rounded-md px-3 py-2" : "px-3 py-2.5");
  const limit = compact ? 3 : Infinity;
  return (
    <ul className={cn(!compact && "divide-y divide-border rounded-lg border border-border")} data-testid="waiting-list">
      {waiting.flatMap((w) => {
        const items = w.items ?? [];
        if (!items.length) {
          return [
            <li key={w.kind}>
              <Row menu={compact}><Link to={w.link} onClick={onNavigate} className={row} data-testid={`waiting-${w.kind}`}>
                <Icon name="priority_high" className="mt-0.5 text-wine" style={{ fontSize: 18 }} aria-hidden />
                <span className="min-w-0 flex-1">{w.text}</span>
              </Link></Row>
            </li>,
          ];
        }
        const shown = items.slice(0, limit);
        const rows = shown.map((it, i) => (
          <li key={`${w.kind}-${i}`}>
            <Row menu={compact}><Link to={it.link} onClick={onNavigate} className={row} data-testid={`waiting-${w.kind}`}>
              <Icon name={w.kind === "missed" ? "event_busy" : "priority_high"} className={cn("mt-0.5", w.kind === "missed" ? "text-destructive" : "text-wine")} style={{ fontSize: 18 }} aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block truncate" title={it.title}>{it.title}</span>
                {(it.date || it.detail) && (
                  <span className={cn("block truncate text-xs", w.kind === "missed" ? "text-destructive" : "text-muted-foreground")}>
                    {[it.date ? `${w.kind === "missed" ? "Missed on " : ""}${formatDate(it.date)}` : null, it.detail].filter(Boolean).join(" · ")}
                  </span>
                )}
              </span>
            </Link></Row>
          </li>
        ));
        if (w.count > shown.length) {
          rows.push(
            <li key={`${w.kind}-more`}>
              <Row menu={compact}><Link to={w.link} onClick={onNavigate} className={cn(row, "text-wine")}>
                <span className="w-[18px]" aria-hidden />
                <span>See all {w.count}</span>
              </Link></Row>
            </li>,
          );
        }
        return rows;
      })}
    </ul>
  );
}

/** One piece of news: someone did something on what the person follows, or wrote to them in a comment. */
export function NewsRow({ n, compact, onNavigate }: { n: NewsItem; compact?: boolean; onNavigate?: () => void }) {
  const where = n.matter_title ? `${n.matter_number ? `${n.matter_number} · ` : ""}${n.matter_title}` : null;
  return (
    <Row menu={compact}><Link to={n.link} onClick={onNavigate} data-testid="news-item"
      className={cn("flex items-start gap-3 text-sm hover:bg-secondary/60", compact ? "rounded-md px-3 py-2" : "px-3 py-2.5")}>
      <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.is_new ? "bg-wine" : "bg-transparent")} aria-label={n.is_new ? "New" : undefined} />
      <span className="min-w-0 flex-1">
        <span className={cn("block", compact && "truncate")} title={n.text}>{n.text}{n.times && n.times > 1 ? <span className="text-muted-foreground"> · {n.times} times</span> : null}</span>
        {n.detail && <span className={cn("block text-xs text-foreground/80", compact ? "truncate" : "line-clamp-2")}>“{n.detail}”</span>}
        <span className="block truncate text-xs text-muted-foreground">
          {[n.kind !== "matter" ? where : null, n.at ? formatDateTime(n.at) : null].filter(Boolean).join(" · ")}
        </span>
      </span>
    </Link></Row>
  );
}
