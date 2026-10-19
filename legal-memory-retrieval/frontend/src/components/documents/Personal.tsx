import { useState } from "react";
import { Link } from "react-router-dom";
import { deleteSearch, relate, saveSearch, setFavourite, unrelate, useRefreshPersonal, useRelated, useSavedSearches, type SavedSearch } from "@/api/personal";
import { firmError } from "@/api/firm";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

/** The star on a document: one click adds it to, or takes it off, the viewer's favourites. */
export function FavouriteStar({ documentId, on, className }: { documentId: string; on: boolean; className?: string }) {
  const { toast } = useApp();
  const refresh = useRefreshPersonal();
  const [state, setState] = useState(on);
  const [seen, setSeen] = useState(on);
  if (seen !== on) {
    // The list refetched: follow what the server says.
    setSeen(on);
    setState(on);
  }
  const toggle = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const next = !state;
    setState(next);
    try {
      await setFavourite(documentId, next);
      await refresh();
    } catch (err) {
      setState(!next);
      toast(firmError(err));
    }
  };
  return (
    <button
      type="button" onClick={(e) => void toggle(e)} aria-pressed={state} data-testid="favourite-star"
      aria-label={state ? "Remove from favourites" : "Add to favourites"} title={state ? "Remove from favourites" : "Add to favourites"}
      className={cn("inline-flex shrink-0 items-center rounded p-0.5 hover:bg-secondary", state ? "text-wine" : "text-muted-foreground/50 hover:text-muted-foreground", className)}
    >
      <Icon name="star" style={{ fontSize: 16, fontVariationSettings: state ? "'FILL' 1" : undefined }} />
    </button>
  );
}

/**
 * Saved searches for one list: pick one to apply it, or save the filters now showing under a name.
 * `current` is what the list is filtered by; `onApply` puts a saved set of filters back.
 */
export function SavedSearches({ kind, current, onApply }: { kind: SavedSearch["kind"]; current: Record<string, string>; onApply: (params: Record<string, string>) => void }) {
  const { toast } = useApp();
  const saved = useSavedSearches(kind);
  const refresh = useRefreshPersonal();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const items = saved.data ?? [];
  const hasFilters = Object.keys(current).length > 0;

  const save = async () => {
    setError(null);
    try {
      await saveSearch(name.trim(), kind, current, shared);
      await refresh();
      toast(`Saved as “${name.trim()}”`);
      setNaming(false);
      setName("");
      setShared(false);
    } catch (err) {
      setError(firmError(err));
    }
  };
  const remove = async (s: SavedSearch) => {
    try {
      await deleteSearch(s.search_id);
      await refresh();
      // Undo saves it again under the same name, with the same filters and sharing.
      toast(`Saved search “${s.name}” removed`, { action: { label: "Undo", onClick: () => void saveSearch(s.name, kind, s.params, !!s.shared).then(refresh) } });
    } catch (err) {
      toast(firmError(err));
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="saved-searches">
      {items.map((s) => (
        <span key={s.search_id} className="inline-flex items-center rounded-full border border-border" data-testid="saved-search">
          <button type="button" onClick={() => onApply(s.params)} className="rounded-l-full px-3 py-1 hover:bg-secondary"
            title={s.mine ? undefined : `Shared by ${s.owner_name}`} data-testid="saved-search-apply">
            {s.name}{s.shared && <Icon name="group" className="ml-1 text-muted-foreground" style={{ fontSize: 13, verticalAlign: "-2px" }} />}
          </button>
          {s.mine && (
            <button type="button" onClick={() => void remove(s)} aria-label={`Remove saved search ${s.name}`} data-testid="saved-search-remove"
              className="rounded-r-full px-1.5 py-1 text-muted-foreground hover:bg-secondary hover:text-foreground">
              <Icon name="close" style={{ fontSize: 14 }} />
            </button>
          )}
        </span>
      ))}
      {!naming && hasFilters && (
        <button type="button" onClick={() => setNaming(true)} className="text-xs font-medium text-wine hover:underline" data-testid="save-search">
          Save this search
        </button>
      )}
      {naming && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void save(); }}>
          <Input autoFocus className="h-8 w-48" placeholder="Name it" aria-label="Name of the saved search" maxLength={80}
            value={name} onChange={(e) => setName(e.target.value)} data-testid="save-search-name" />
          <label className="flex items-center gap-1 text-xs text-muted-foreground">
            <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} data-testid="save-search-shared" /> Share with the firm
          </label>
          <Button type="submit" size="sm" className="h-8" disabled={!name.trim()} data-testid="save-search-submit">Save</Button>
          <Button type="button" size="sm" variant="ghost" className="h-8" onClick={() => { setNaming(false); setError(null); }}>Cancel</Button>
          {error && <span className="text-xs text-destructive" role="alert">{error}</span>}
        </form>
      )}
    </div>
  );
}

/** Documents linked to this one (an attachment, a reply, the version that replaced it), in the Info panel. */
export function RelatedDocuments({ documentId, canEdit }: { documentId: string; canEdit: boolean }) {
  const { toast } = useApp();
  const related = useRelated(documentId);
  const refresh = useRefreshPersonal();
  const [adding, setAdding] = useState(false);
  const [ref, setRef] = useState("");
  const [relation, setRelation] = useState("related");
  const [error, setError] = useState<string | null>(null);
  const items = related.data?.items ?? [];

  const add = async () => {
    setError(null);
    try {
      await relate(documentId, ref.trim(), relation);
      await refresh();
      setRef("");
      setAdding(false);
    } catch (err) {
      setError(firmError(err));
    }
  };
  const remove = async (other: string) => {
    try {
      await unrelate(documentId, other);
      await refresh();
    } catch (err) {
      toast(firmError(err));
    }
  };

  return (
    <div data-testid="related-documents">
      <SectionLabel
        right={canEdit && !adding ? (
          <button type="button" onClick={() => setAdding(true)} className="text-xs font-semibold text-wine hover:underline" data-testid="related-add">Link a document</button>
        ) : undefined}
      >
        Related documents
      </SectionLabel>
      {items.length === 0 && !adding && <p className="text-xs text-muted-foreground">None linked.</p>}
      <ul className="space-y-1">
        {items.map((d) => (
          <li key={d.document_id} className="flex items-start gap-2 text-sm" data-testid="related-row">
            <span className="min-w-0 flex-1">
              <span className="block text-xs uppercase tracking-wide text-muted-foreground">{d.relation_label}</span>
              <Link to={`/documents/${encodeURIComponent(d.document_id)}`} className="block truncate hover:underline">
                {d.doc_number ? `${d.doc_number} · ` : ""}{d.title}
              </Link>
            </span>
            {canEdit && (
              <button type="button" onClick={() => void remove(d.document_id)} aria-label={`Unlink ${d.title}`} data-testid="related-remove"
                className="mt-3 rounded p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground">
                <Icon name="link_off" style={{ fontSize: 15 }} />
              </button>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (ref.trim()) void add(); }}>
          <select value={relation} onChange={(e) => setRelation(e.target.value)} aria-label="How they are related" data-testid="related-relation"
            className="h-8 w-full rounded-md border border-border bg-background px-2 text-sm">
            {(related.data?.relations ?? []).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <Input autoFocus className="h-8" placeholder="Document number, e.g. 85423" aria-label="The other document's number" value={ref}
            onChange={(e) => setRef(e.target.value)} data-testid="related-ref" />
          {error && <p className="text-xs text-destructive" role="alert" data-testid="related-error">{error}</p>}
          <div className="flex gap-2">
            <Button type="submit" size="sm" className="h-7" disabled={!ref.trim()} data-testid="related-submit">Link</Button>
            <Button type="button" size="sm" variant="ghost" className="h-7" onClick={() => { setAdding(false); setError(null); }}>Cancel</Button>
          </div>
        </form>
      )}
    </div>
  );
}
