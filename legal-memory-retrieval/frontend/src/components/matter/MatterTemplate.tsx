import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { applyTemplate, useMatterTemplateState, useMatterTemplates, type MatterTemplate } from "@/api/templates";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { fieldControl } from "@/components/common/Field";
import { useApp } from "@/context/AppContext";

/**
 * Choose a template for a new matter (the one for its type is preselected) and tick any optional folders to
 * add straight away. "No template" leaves the matter without folders.
 */
export function TemplatePicker({ matterType, value, onChange, optional, onOptional }: {
  matterType?: string | null; value: string | null | undefined; onChange: (id: string | null) => void;
  optional: string[]; onOptional: (paths: string[]) => void;
}) {
  const templates = useMatterTemplates(matterType);
  const items = templates.data?.items ?? [];
  const suggested = templates.data?.suggested ?? null;
  // Follow the suggestion (it changes as the matter type is typed) until the person chooses for themselves:
  // the value is still ours to change while it is unset or is the suggestion we last put there.
  const applied = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (!templates.data || (value !== undefined && value !== applied.current)) return;
    applied.current = suggested;
    if (value !== suggested) onChange(suggested);
  }, [value, suggested, templates.data, onChange]);
  const current: MatterTemplate | undefined = items.find((t) => t.template_id === value);
  const made = current?.folders.filter((f) => f.creation === "with_matter") ?? [];
  const later = current?.folders.filter((f) => f.creation === "optional") ?? [];

  return (
    <div className="space-y-2" data-testid="template-picker">
      <label className="block space-y-1">
        <span className="text-sm font-medium text-ink">Folders</span>
        <select className={fieldControl} value={value ?? ""} onChange={(e) => { onChange(e.target.value || null); onOptional([]); }} data-testid="new-matter-template">
          <option value="">No template (add folders yourself)</option>
          {items.map((t) => <option key={t.template_id} value={t.template_id}>{t.name}{t.template_id === suggested ? " (suggested)" : ""}</option>)}
        </select>
      </label>
      {current && (
        <p className="text-xs text-muted-foreground">
          {made.length} folder{made.length === 1 ? "" : "s"}: {made.filter((f) => !f.path.includes("/")).map((f) => f.path).join(", ")}.
        </p>
      )}
      {later.length > 0 && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <span className="text-xs text-muted-foreground">Also add now:</span>
          {later.map((f) => (
            <label key={f.path} className="flex items-center gap-1.5 text-xs">
              <input type="checkbox" checked={optional.includes(f.path)}
                onChange={(e) => onOptional(e.target.checked ? [...optional, f.path] : optional.filter((p) => p !== f.path))} />
              {f.path}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

/** On an existing matter: give it a template, pull in folders the template has gained, or add its optional folders. */
export function MatterTemplateDialog({ matterId, matterType, open, onClose }: { matterId: string; matterType?: string | null; open: boolean; onClose: () => void }) {
  const state = useMatterTemplateState(matterId, open);
  const templates = useMatterTemplates(matterType);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [templateId, setTemplateId] = useState<string>("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const has = state.data?.template ?? null;
  const optional = has ? state.data?.optional ?? [] : templates.data?.items.find((t) => t.template_id === templateId)?.folders.filter((f) => f.creation === "optional").map((f) => f.path) ?? [];
  const missing = state.data?.missing ?? [];
  const nothing = !!has && missing.length === 0 && chosen.length === 0;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await applyTemplate(matterId, { template_id: has ? null : templateId, optional_folders: chosen });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matter", matterId] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "workspace"] });
      toast(out.added.length ? `Added ${out.added.length} folder${out.added.length === 1 ? "" : "s"}` : "The matter already has every folder");
      onClose();
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid="matter-template-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Folders from a template</DialogTitle>
          <DialogDescription>Adds folders the matter does not have. Nothing is renamed, moved or removed.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          {has ? (
            <p>
              This matter uses the <strong>{has.name}</strong> template.{" "}
              {missing.length > 0 ? `The template has gained ${missing.length} folder${missing.length === 1 ? "" : "s"} since: ${missing.join(", ")}.` : "It has all of the template's standard folders."}
            </p>
          ) : (
            <label className="block space-y-1">
              <span className="font-medium text-ink">Template</span>
              <select className={fieldControl} value={templateId} onChange={(e) => { setTemplateId(e.target.value); setChosen([]); }} data-testid="matter-template-select">
                <option value="">Choose a template…</option>
                {(templates.data?.items ?? []).map((t) => <option key={t.template_id} value={t.template_id}>{t.name}</option>)}
              </select>
            </label>
          )}
          {optional.length > 0 && (
            <fieldset className="space-y-1">
              <legend className="meta-label pb-1 text-xs">Optional folders</legend>
              {optional.map((p) => (
                <label key={p} className="flex items-center gap-2">
                  <input type="checkbox" checked={chosen.includes(p)} data-testid={`matter-template-optional-${p}`}
                    onChange={(e) => setChosen((list) => (e.target.checked ? [...list, p] : list.filter((x) => x !== p)))} />
                  {p}
                </label>
              ))}
            </fieldset>
          )}
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button disabled={busy || nothing || (!has && !templateId)} onClick={() => void submit()} data-testid="matter-template-apply">
              {busy ? "Adding…" : "Add folders"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
