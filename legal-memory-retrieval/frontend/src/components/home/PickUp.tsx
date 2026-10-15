import { Link } from "react-router-dom";
import { useRecentDocuments, useRecentMatters } from "@/api/personal";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";

/**
 * "Pick up where you left off": the documents and matters this person opened last, first thing on Home — the way a
 * DMS home works. Both lists are read through the access rules, so a matter walled off since yesterday is gone.
 */
export function PickUp() {
  const docs = useRecentDocuments(5);
  const matters = useRecentMatters(5);
  if (docs.isPending && matters.isPending) return null;
  const noDocs = (docs.data ?? []).length === 0;
  const noMatters = (matters.data ?? []).length === 0;
  if (noDocs && noMatters) return null;
  return (
    <section className="grid gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" aria-label="Pick up where you left off" data-testid="home-pick-up">
      <div data-testid="home-recent-documents">
        <SectionLabel
          right={
            <Link to="/documents?view=recent" className="text-xs font-semibold text-wine hover:underline">
              All recent
            </Link>
          }
        >
          Recent documents
        </SectionLabel>
        {noDocs ? (
          <p className="text-sm text-muted-foreground">Documents you open appear here.</p>
        ) : (
          <ul>
            {docs.data!.map((d) => (
              <li key={d.document_id}>
                <Link
                  to={`/documents/${encodeURIComponent(d.document_id)}`}
                  className="group flex items-center gap-3 border-b border-border py-2.5 transition-colors hover:bg-secondary/60"
                >
                  <Icon name="description" className="shrink-0 text-muted-foreground group-hover:text-wine" style={{ fontSize: 18 }} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-foreground">{d.title}</span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {[d.matter_title, d.document_type].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  {d.doc_number != null && <span className="shrink-0 font-mono-id text-xs text-muted-foreground">No. {d.doc_number}</span>}
                  {d.last_at && <span className="hidden w-20 shrink-0 text-right text-xs tabular-nums text-muted-foreground sm:block">{formatDate(d.last_at)}</span>}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div data-testid="home-recent-matters">
        <SectionLabel
          right={
            <Link to="/matters" className="text-xs font-semibold text-wine hover:underline">
              All matters
            </Link>
          }
        >
          Recent matters
        </SectionLabel>
        {noMatters ? (
          <p className="text-sm text-muted-foreground">Matters you open appear here.</p>
        ) : (
          <ul>
            {matters.data!.map((m) => (
              <li key={m.matter_id}>
                <Link to={`/matters/${encodeURIComponent(m.matter_id)}`} className="group flex items-center gap-3 border-b border-border py-2.5 transition-colors hover:bg-secondary/60">
                  <Icon name="gavel" className="shrink-0 text-muted-foreground group-hover:text-wine" style={{ fontSize: 18 }} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-foreground">{m.title}</span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {[m.matter_number ?? m.matter_code, m.client_name].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
