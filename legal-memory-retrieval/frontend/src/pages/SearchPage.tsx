import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { apiFetch } from "@/api/client";
import { useScopedQuery } from "@/api/resources";
import { useSurface } from "@/api/surface";
import type { SearchResult } from "@/api/types";
import { EmptyState, Icon, PageHeader } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

type Kind = SearchResult["kind"];
type Tab = "all" | Kind;

const KINDS: { kind: Kind; label: string; icon: string; path: string }[] = [
  { kind: "document", label: "Documents", icon: "description", path: "/documents" },
  { kind: "email", label: "Email", icon: "mail", path: "/documents" },
  { kind: "matter", label: "Matters", icon: "gavel", path: "/matters" },
  { kind: "client", label: "Clients", icon: "apartment", path: "/clients" },
  { kind: "member", label: "People", icon: "person", path: "/people" },
];
const LIMIT = 50;
const PREVIEW = 5;

/** One kind of result, read under the person's access by the firm's search endpoint. */
function useKind(q: string, kind: Kind) {
  return useScopedQuery(
    ["search-page", kind, q],
    () => apiFetch<{ results: SearchResult[] }>(`/api/search?q=${encodeURIComponent(q)}&kind=${kind}&limit=${LIMIT}`).then((r) => r.results),
    q.length >= 2,
  );
}

/**
 * Search everything the person may open, in one place: documents (title, type, number, words inside), filed email,
 * matters, clients and people. Each group shows a few results under "All" and the full list on its own tab.
 */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const surface = useSurface();
  const q = (params.get("q") ?? "").trim();
  const tab = (params.get("kind") as Tab | null) ?? "all";
  const [draft, setDraft] = useState(q);
  useEffect(() => setDraft(q), [q]);

  const results = {
    document: useKind(q, "document"),
    email: useKind(q, "email"),
    matter: useKind(q, "matter"),
    client: useKind(q, "client"),
    member: useKind(q, "member"),
  } as const;
  const loading = KINDS.some((k) => results[k.kind].isPending && q.length >= 2);
  const total = KINDS.reduce((n, k) => n + (results[k.kind].data?.length ?? 0), 0);
  // A group that filled its page may hold more: then "All" is a floor too, not a count (27d).
  const totalCapped = KINDS.some((k) => (results[k.kind].data?.length ?? 0) >= LIMIT);

  const set = (patch: { q?: string; kind?: Tab }) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (patch.q !== undefined) next.set("q", patch.q);
      if (patch.kind !== undefined) {
        if (patch.kind === "all") next.delete("kind");
        else next.set("kind", patch.kind);
      }
      return next;
    });

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-6 py-8 md:px-10" data-testid="search-page">
      <PageHeader compact title="Search" subtitle="Documents, filed email, matters, clients and people you are allowed to see." />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          set({ q: draft.trim() });
        }}
        className="flex flex-col gap-2 sm:flex-row"
        role="search"
      >
        <label className="flex h-11 flex-1 items-center gap-2.5 rounded-lg border border-border bg-card px-3.5 shadow-sm focus-within:border-wine/50 focus-within:ring-2 focus-within:ring-wine/10">
          <Icon name="search" className="text-muted-foreground" style={{ fontSize: 20 }} />
          <input
            autoFocus={!q}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder='Words, a phrase in quotes, a document number, a client or a matter'
            aria-label="Search the firm"
            className="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
            data-testid="search-page-input"
          />
        </label>
        <button type="submit" className="h-11 rounded-lg bg-primary px-5 text-sm font-medium text-primary-foreground transition hover:bg-primary/90 active:translate-y-px">
          Search
        </button>
      </form>

      {q.length >= 2 && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border">
          <div className="-mb-px flex gap-1 max-sm:w-full max-sm:overflow-x-auto max-sm:[&>*]:shrink-0 sm:flex-wrap" role="tablist" aria-label="Kind of result">
            <TabButton active={tab === "all"} onClick={() => set({ kind: "all" })} testId="search-tab-all">
              All {!loading && <Count n={total} capped={totalCapped} />}
            </TabButton>
            {KINDS.map((k) => (
              <TabButton key={k.kind} active={tab === k.kind} onClick={() => set({ kind: k.kind })} testId={`search-tab-${k.kind}`}>
                {k.label} {results[k.kind].data && <Count n={results[k.kind].data!.length} capped={results[k.kind].data!.length >= LIMIT} />}
              </TabButton>
            ))}
          </div>
          <div className="flex items-center gap-3 pb-2 text-sm">
            <Link to={`/documents?q=${encodeURIComponent(q)}`} className="inline-flex items-center gap-1 text-muted-foreground hover:text-wine" data-testid="search-open-documents">
              <Icon name="tune" style={{ fontSize: 16 }} /> Filter documents
            </Link>
            {surface.ask && (
              <Link to={`/ask?q=${encodeURIComponent(q)}`} className="inline-flex items-center gap-1 font-medium text-wine hover:underline" data-testid="search-ask">
                <Icon name="manage_search" style={{ fontSize: 16 }} /> Ask the Firm instead
              </Link>
            )}
          </div>
        </div>
      )}

      {q.length < 2 ? (
        <EmptyState
          icon="search"
          title="Search the firm"
          description={
            <span>
              Type at least two characters. A document number such as <span className="font-mono-id">6765</span> finds that document;
              words find titles and the text inside documents and email.
            </span>
          }
        />
      ) : loading ? (
        <div className="space-y-3" aria-busy="true" aria-label="Searching">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="h-14 animate-pulse rounded-lg bg-secondary/70" />
          ))}
        </div>
      ) : tab === "all" ? (
        total === 0 ? (
          <EmptyState icon="search_off" title={`Nothing matches “${q}”`} description="Check the spelling, use fewer words, or search for a document or matter number." />
        ) : (
          <div className="space-y-8">
            {KINDS.filter((k) => (results[k.kind].data?.length ?? 0) > 0).map((k) => {
              const rows = results[k.kind].data!;
              return (
                <section key={k.kind} aria-label={k.label} data-testid={`search-group-${k.kind}`}>
                  <div className="mb-2 flex items-baseline justify-between">
                    <h2 className="meta-label text-xs">{k.label}</h2>
                    {rows.length > PREVIEW && (
                      <button type="button" onClick={() => set({ kind: k.kind })} className="text-sm text-wine hover:underline">
                        See all {rows.length >= LIMIT ? `${LIMIT}+` : rows.length}
                      </button>
                    )}
                  </div>
                  <ResultList rows={rows.slice(0, PREVIEW)} onOpen={(to) => navigate(to)} />
                </section>
              );
            })}
          </div>
        )
      ) : (results[tab].data?.length ?? 0) === 0 ? (
        <EmptyState icon="search_off" title={`No ${KINDS.find((k) => k.kind === tab)?.label.toLowerCase()} match “${q}”`} description="Try All, or fewer words." />
      ) : (
        <ResultList rows={results[tab].data!} onOpen={(to) => navigate(to)} />
      )}
    </div>
  );
}

function TabButton({ active, onClick, children, testId }: { active: boolean; onClick: () => void; children: ReactNode; testId: string }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      data-testid={testId}
      className={cn(
        "relative px-3 py-2.5 text-sm transition-colors",
        active ? "text-wine" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
      {active && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-wine" />}
    </button>
  );
}

function Count({ n, capped }: { n: number; capped: boolean }) {
  return <span className="ml-1 rounded bg-secondary px-1.5 text-xs tabular-nums text-muted-foreground">{capped ? `${n}+` : n}</span>;
}

function hrefOf(r: SearchResult) {
  const k = KINDS.find((x) => x.kind === r.kind)!;
  return `${k.path}/${encodeURIComponent(r.id)}`;
}

function ResultList({ rows, onOpen }: { rows: SearchResult[]; onOpen: (to: string) => void }) {
  return (
    <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
      {rows.map((r) => {
        const k = KINDS.find((x) => x.kind === r.kind)!;
        const to = hrefOf(r);
        return (
          <li key={`${r.kind}-${r.id}`}>
            <div
              role="link"
              tabIndex={0}
              onClick={() => onOpen(to)}
              onKeyDown={(e) => e.key === "Enter" && onOpen(to)}
              className="flex cursor-pointer gap-3 px-4 py-3 transition-colors hover:bg-secondary/50 focus-visible:bg-secondary/60 focus-visible:outline-none"
              data-testid="search-result"
            >
              <Icon name={k.icon} className="mt-0.5 shrink-0 text-muted-foreground" style={{ fontSize: 19 }} />
              <div className="min-w-0 flex-1">
                <div className="flex min-w-0 items-baseline gap-2">
                  <Link to={to} onClick={(e) => e.stopPropagation()} title={r.title} className="truncate font-medium text-foreground hover:text-wine hover:underline">
                    {r.title}
                  </Link>
                  {r.kind === "document" && r.code && <span className="shrink-0 font-mono-id text-xs text-muted-foreground">No. {r.code}</span>}
                  {r.kind === "matter" && r.code && <span className="shrink-0 font-mono-id text-xs text-muted-foreground">{r.code}</span>}
                  {r.kind === "client" && r.code && <span className="shrink-0 font-mono-id text-xs text-muted-foreground">{r.code}</span>}
                </div>
                {r.snippet && r.match_kind === "content" && <Highlighted text={r.snippet} />}
                <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
                  {r.subtitle && <span>{r.kind === "email" ? `From ${r.subtitle}` : r.subtitle}</span>}
                  {r.meta && <span>{r.meta}</span>}
                  {r.kind === "email" && r.code && <span>{formatDate(r.code)}</span>}
                  {r.status && <span>{r.status}</span>}
                </div>
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** A matching passage; the server marks hit words with << >>. */
function Highlighted({ text }: { text: string }) {
  const parts = text.split(/(<<.*?>>)/g);
  return (
    <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
      …
      {parts.map((p, i) =>
        p.startsWith("<<") && p.endsWith(">>") ? (
          <mark key={i} className="rounded bg-wine-soft px-0.5 text-wine">
            {p.slice(2, -2)}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
      …
    </p>
  );
}
