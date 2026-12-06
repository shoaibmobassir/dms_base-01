import { Button } from "@/components/ui/button";
import { SavedSearches } from "@/components/documents/Personal";
import { SearchHelp, SearchReadout } from "@/components/common/SearchHelp";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { DataTable, type TableSort } from "@/components/common/DataTable";
import { BulkBar } from "@/components/common/BulkBar";
import { useQueryClient } from "@tanstack/react-query";
import { useApp } from "@/context/AppContext";
import { Action, EmptyState, Icon, PageHeader, SearchField, StatusLabel } from "@/components/common/primitives";
import { can, useMyAccess } from "@/api/access";
import { NewMatterDialog } from "@/components/matter/MatterEditors";
import { Pager, QueryState } from "@/components/common/QueryState";
import { PAGE_SIZE, setPinned, useMatters } from "@/api/resources";
import type { Matter } from "@/api/types";
import { formatDate, isOverdue } from "@/lib/format";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import { useSurface } from "@/api/surface";

const PILLS = ["All", "Pending", "Open", "On hold", "Closed", "Archived"];

export function MattersPage() {
  const navigate = useNavigate();
  const { matter_ops: ops } = useSurface();
  const [page, setPage] = useState(0);
  // Search words, status, "my matters" and the sort live in the URL: they survive Back, a reload, and can be shared.
  const [params, setParams] = useSearchParams();
  const [query, setQueryState] = useState(() => params.get("q") ?? "");
  const setQuery = (v: string) => {
    setQueryState(v);
    setParams((prev) => { const next = new URLSearchParams(prev); if (v.trim()) next.set("q", v); else next.delete("q"); return next; }, { replace: true });
  };
  const status = params.get("status") ?? "All";
  const mine = params.get("mine") === "1";
  const sort: TableSort | undefined = params.get("sort")
    ? { key: params.get("sort")!, dir: params.get("dir") === "asc" ? "asc" : "desc" }
    : undefined;
  const update = (patch: Record<string, string | null>) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(patch)) {
          if (v === null) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace: true },
    );
  // "All" means all matters: it also turns off "My matters" (two chips lit at once read as a contradiction).
  const setStatus = (v: string) => update(v === "All" ? { status: null, mine: null } : { status: v });
  const q = useDebounced(query.trim());
  const matters = useMatters({ q, status: status === "All" ? undefined : status, mine, sort, page });
  const myAccess = useMyAccess();
  // "New matter" in the command palette arrives as ?new=1.
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState<Map<string, Matter>>(new Map());
  const [busy, setBusy] = useState(false);
  const pinAll = async (pinned: boolean) => {
    setBusy(true);
    let failed = 0;
    for (const m of chosen.values()) {
      try {
        await setPinned(m.matter_id, pinned);
      } catch {
        failed += 1;
      }
    }
    await queryClient.invalidateQueries({ queryKey: [identityKey, "pinned-matters"] });
    setBusy(false);
    toast(failed ? `${failed} could not be ${pinned ? "pinned" : "unpinned"}` : `${chosen.size} ${pinned ? "pinned" : "unpinned"}`);
    setChosen(new Map());
  };
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    if (params.get("new") !== "1") return;
    if (ops && params.get("advanced") !== "1") {
      navigate("/ops/new", { replace: true });
      return;
    }
    setCreating(true);
    setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.delete("new");
        next.delete("advanced");
        return next;
      }, { replace: true });
  }, [params, setParams, ops, navigate]);

  useEffect(() => {
    setPage(0);
    setChosen(new Map());
  }, [q, status, mine]);
  useEffect(() => setPage(0), [params.get("sort"), params.get("dir")]);
  // Esc clears the selection, as in the folder lists.
  useEffect(() => {
    if (!chosen.size) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("[role=dialog]")) setChosen(new Map()); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chosen.size]);

  return (
    <div className="space-y-8">
      <PageHeader
        compact
        title="Matters"
        count={matters.data ? `${matters.data.total} ${matters.data.total === 1 ? "matter" : "matters"}` : undefined}
        subtitle={params.get("sort") ? "Every matter you can open, sorted by the column you chose." : "Every matter you can open, newest first."}
        actions={
          can(myAccess.data, "matters.create") ? (
            <Action primary icon="add" to={ops ? "/ops/new" : undefined} onClick={ops ? undefined : () => setCreating(true)} testId="matters-new">
              New matter
            </Action>
          ) : undefined
        }
      />
      {creating && can(myAccess.data, "matters.create") && (
        <NewMatterDialog open onClose={() => setCreating(false)} onCreated={(id) => { setCreating(false); navigate(`/matters/${id}`); }} />
      )}

      <SavedSearches
        kind="matters"
        current={{ ...(query.trim() ? { q: query.trim() } : {}), ...(status !== "All" ? { status } : {}), ...(mine ? { mine: "1" } : {}) }}
        onApply={(saved) => { setQuery(saved.q ?? ""); update({ status: saved.status ?? null, mine: saved.mine ? "1" : null }); }}
      />
      <SearchReadout search={matters.data?.search} />
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex-1">
          <SearchField value={query} onChange={setQuery} placeholder="Search words, or narrow: status:open client:00901 lead:voss" testId="matters-search" label="Search matters" />
        </div>
        <SearchHelp kind="matter" onPick={(example) => setQuery(`${query} ${example}`.trim())} />
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => update({ mine: mine ? null : "1" })}
            aria-pressed={mine}
            data-testid="matters-mine"
            className={cn(
              "rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
              mine ? "border-wine bg-wine-soft text-wine" : "border-border text-muted-foreground hover:bg-secondary",
            )}
          >
            My matters
          </button>
          <span className="mx-1 h-5 w-px bg-border" aria-hidden />
          {PILLS.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setStatus(s)}
              aria-pressed={s === "All" ? status === "All" && !mine : status === s}
              className={cn(
                "rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
                (s === "All" ? status === "All" && !mine : status === s) ? "border-wine bg-wine-soft text-wine" : "border-border text-muted-foreground hover:bg-secondary",
              )}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      <BulkBar count={chosen.size} noun="matter" onClear={() => setChosen(new Map())}>
        <Action icon="push_pin" onClick={() => void pinAll(true)} testId="bulk-pin">
          {busy ? "Working…" : "Pin to sidebar"}
        </Action>
        <Action icon="keep_off" onClick={() => void pinAll(false)} testId="bulk-unpin">
          Unpin
        </Action>
      </BulkBar>
      <QueryState
        query={matters}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <EmptyState
            title="No matters match"
            description={[query.trim() ? `Nothing matches “${query.trim()}”` : "Nothing matches", status !== "All" ? `among ${status.toLowerCase()} matters` : null, mine ? "that you are on" : null].filter(Boolean).join(" ") + ". Matters you cannot open are not listed."}
            action={
              <div className="flex flex-wrap justify-center gap-2">
                {query.trim() && <Button variant="outline" onClick={() => setQuery("")}>Clear the search</Button>}
                {(status !== "All" || mine) && <Button variant="outline" onClick={() => update({ status: null, mine: null })}>Show all matters</Button>}
              </div>
            }
          />
        }
      >
        {(d) => (
          <>
            <DataTable
              testId="matters-table"
              getRowKey={(m) => m.matter_id}
              getRowHref={(m) => `/matters/${m.matter_id}`}
              onRowClick={(m) => navigate(`/matters/${m.matter_id}`)}
              rows={d.items}
              selection={{
                selected: new Set(chosen.keys()),
                label: (m) => m.title,
                onChange: (next) => {
                  const rows = new Map(d.items.map((x) => [x.matter_id, x] as const));
                  setChosen((prev) => {
                    const out = new Map<string, Matter>();
                    for (const id of next as Set<string>) {
                      const row = rows.get(id) ?? prev.get(id);
                      if (row) out.set(id, row);
                    }
                    return out;
                  });
                },
              }}
              sort={sort}
              onSort={(next) => update({ sort: next.key, dir: next.dir })}
              columns={[
                {
                  key: "matter",
                  header: "Matter",
                  sortKey: "title",
                  render: (m) => (
                    <div>
                      <div className="font-mono-id text-xs text-muted-foreground">{m.matter_number || ""}</div>
                      <div className="text-foreground">{m.title}</div>
                      {/* On a phone the other columns are hidden: client and status ride under the title. */}
                      <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground md:hidden">
                        <span>{m.client_name || "No client"}</span>
                        <StatusLabel status={m.status || "Open"} className="text-xs" />
                      </div>
                    </div>
                  ),
                },
                {
                  key: "client",
                  secondary: true,
                  header: "Client",
                  sortKey: "client",
                  render: (m) => (
                    <div className="text-sm">
                      <div>{m.client_name || "—"}</div>
                      <div className="text-xs text-muted-foreground">{m.practice_area}</div>
                    </div>
                  ),
                },
                { key: "lead", secondary: true, wide: true, header: "Lead", render: (m) => <span className="text-sm">{m.lead_name || "—"}</span> },
                {
                  key: "next",
                  secondary: true,
                  header: "Next deadline",
                  sortKey: "deadline",
                  render: (m) =>
                    m.next_deadline_date ? (
                      <div className="text-sm" title={m.next_deadline_title ?? undefined}>
                        <div className={isOverdue(m.next_deadline_date) ? "flex items-center gap-1 font-medium tabular-nums text-destructive" : "tabular-nums"}>
                          {isOverdue(m.next_deadline_date) && <Icon name="error" style={{ fontSize: 14 }} aria-label="Missed" />}
                          {formatDate(m.next_deadline_date)}{isOverdue(m.next_deadline_date) && " · missed"}
                        </div>
                        <div className="max-w-[200px] truncate text-xs text-muted-foreground">{m.next_deadline_title}</div>
                      </div>
                    ) : (
                      <span className="text-sm text-muted-foreground">—</span>
                    ),
                },
                {
                  key: "status",
                  header: "Status",
                  secondary: true,
                  sortKey: "status",
                  render: (m) => <StatusLabel status={m.status || "Open"} />,
                },
                { key: "docs", secondary: true, header: "Documents", sortKey: "documents", align: "right", render: (m) => <span className="text-sm tabular-nums">{m.document_count ?? "—"}</span> },
                { key: "opened", secondary: true, wide: true, header: "Opened", sortKey: "opened", align: "right", render: (m) => <span className="whitespace-nowrap text-sm tabular-nums">{formatDate(m.opened_date)}</span> },
              ]}
            />
            <Pager page={page} total={d.total} pageSize={PAGE_SIZE} onPage={setPage} />
          </>
        )}
      </QueryState>
    </div>
  );
}
