import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { Icon } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";

export type SearchRead = {
  text: string; filters: { operator: string; value: string; negated: boolean }[]; problems: string[]
  interpreted?: { original: string; query: string; residual: string; used_llm: boolean; applied: { operator: string; value: string; phrase: string; because: string }[] }
};

/** The operator text the server wrote for one reading, so removing it can take exactly that token out of the query. */
const token = (operator: string, value: string) => `${operator}:${/\s/.test(value) ? `"${value.replace(/"/g, "")}"` : value}`;
type Operators = { operators: { operator: string; filters: string; example: string }[]; words: { write: string; finds: string }[] };

/**
 * How the search box was read (plan 21, S12): the filters it found, and anything it could not use, said plainly
 * rather than silently ignored.
 */
export function SearchReadout({ search, onChange }: { search?: SearchRead; onChange?: (query: string) => void }) {
  if (!search || (search.filters.length === 0 && search.problems.length === 0)) return null;
  const read = search.interpreted?.applied ?? [];
  const reason = (f: { operator: string; value: string }) => read.find((a) => a.operator === f.operator && a.value.toLowerCase() === f.value.toLowerCase());
  // Taking a reading away leaves the person's query as operator text without it, which the server then reads as typed.
  const without = (a: { operator: string; value: string }) => (search.interpreted?.query ?? "").replace(token(a.operator, a.value), "").replace(/\s+/g, " ").trim();
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs" data-testid="search-readout">
      {read.length > 0 && <span className="text-muted-foreground" data-testid="search-understood">Read as</span>}
      {search.filters.map((f, i) => {
        const why = reason(f);
        return (
          <span key={i} className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary px-2 py-0.5" data-testid="search-filter"
            title={why ? `You wrote “${why.phrase}”: ${why.because}` : undefined}>
            {f.negated ? "not " : ""}{f.operator}: <span className="font-medium">{f.value}</span>
            {why && onChange && (
              <button type="button" aria-label={`Remove ${f.operator} ${f.value}`} data-testid="search-filter-remove"
                className="text-muted-foreground hover:text-foreground" onClick={() => onChange(without(why))}>×</button>
            )}
          </span>
        );
      })}
      {search.problems.map((p, i) => (
        <span key={`p${i}`} className="text-destructive" role="status" data-testid="search-problem">{p}</span>
      ))}
    </div>
  );
}

/** A small "?" beside a search box: what can be typed besides words, with examples that can be clicked in. */
export function SearchHelp({ kind, onPick }: { kind: "document" | "matter"; onPick?: (example: string) => void }) {
  const { identityKey } = useApp();
  const [open, setOpen] = useState(false);
  const help = useQuery({
    queryKey: [identityKey, "search-operators", kind],
    queryFn: () => apiFetch<Operators>(`/api/search/operators?kind=${kind}`),
    enabled: open && Boolean(identityKey),
    staleTime: Infinity,
  });
  return (
    <span className="relative">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label="How to search" data-testid="search-help"
        className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-border text-muted-foreground hover:bg-secondary hover:text-foreground">
        <Icon name="help" style={{ fontSize: 18 }} />
      </button>
      {open && (
        <div className="absolute left-0 z-30 mt-1 w-[min(92vw,26rem)] rounded-lg border border-border bg-card p-3 text-sm shadow-lg" data-testid="search-help-panel">
          <p className="mb-2 text-xs text-muted-foreground">Type words, and narrow with any of these. Click one to add it.</p>
          <table className="w-full text-xs">
            <tbody>
              {(help.data?.words ?? []).map((w) => (
                <tr key={w.write}><td className="py-0.5 pr-3 font-mono">{w.write}</td><td className="text-muted-foreground">{w.finds}</td></tr>
              ))}
              {(help.data?.operators ?? []).map((o) => (
                <tr key={o.operator}>
                  <td className="py-0.5 pr-3">
                    <button type="button" className="font-mono text-wine hover:underline" data-testid={`search-help-${o.operator}`}
                      onClick={() => { onPick?.(o.example); setOpen(false); }}>{o.example}</button>
                  </td>
                  <td className="text-muted-foreground">{o.filters}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </span>
  );
}
