import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { createTemplate, deleteTemplate, patchTemplate, useMatterTemplates, type MatterTemplate, type TemplateFolder } from "@/api/templates";
import { useLookups } from "@/api/firmConfig";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Icon, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

const selectCls = "h-8 rounded-md border border-input bg-transparent px-2 text-xs";

/** Matter templates: choose one on the left; edit its folder tree and defaults on the right. */
export function TemplatesSection() {
  const templates = useMatterTemplates(null, true);
  const { toast, identityKey } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");

  const save = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      const out = await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matter-templates"] });
      if (done) toast(done);
      return out ?? true;
    } catch (err) {
      toast(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (templates.isPending) return <TableSkeleton />;
  const all = templates.data?.items ?? [];
  const current = all.find((t) => t.template_id === selected) ?? all[0];

  return (
    <section className="grid gap-6 md:grid-cols-[16rem_1fr]" data-testid="admin-templates">
      <div className="space-y-4">
        <ul className="space-y-0.5">
          {all.map((t) => (
            <li key={t.template_id}>
              <button type="button" onClick={() => setSelected(t.template_id)} data-testid={`template-${t.template_id}`}
                className={cn("flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm",
                  current?.template_id === t.template_id ? "bg-wine-soft font-semibold text-wine" : "hover:bg-secondary", !t.active && "text-muted-foreground line-through")}>
                <span className="truncate">{t.name}</span>
                <span className="text-xs text-muted-foreground">{t.folders.length}</span>
              </button>
            </li>
          ))}
        </ul>
        <form className="space-y-2 rounded-lg border border-border p-3" onSubmit={(e) => {
          e.preventDefault();
          void save(() => createTemplate({ name: name.trim(), folders: [{ path: "Documents", creation: "with_matter", purpose: "documents", fixed: false }] }), "Template created")
            .then((out) => {
              if (out && typeof out === "object") setSelected((out as MatterTemplate).template_id);
              if (out) setName("");
            });
        }}>
          <div className="text-xs font-semibold text-ink">New template</div>
          <Input placeholder="Name (e.g. Employment dispute)" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} data-testid="template-new-name" />
          <Button size="sm" className="w-full" type="submit" disabled={busy || !name.trim()} data-testid="template-create">Create template</Button>
        </form>
      </div>
      {current && (
        <TemplateEditor key={`${current.template_id}:${current.folders.length}:${current.active}`} template={current} busy={busy}
          onSave={(changes, done) => save(() => patchTemplate(current.template_id, changes), done)}
          onDelete={async () => {
            if (await confirm({ title: `Delete the template “${current.name}”?`, description: "No matter was made from it, so nothing changes for existing matters.", confirmLabel: "Delete template" }))
              void save(() => deleteTemplate(current.template_id), "Template deleted").then((ok) => ok && setSelected(null));
          }} />
      )}
    </section>
  );
}

function TemplateEditor({ template, busy, onSave, onDelete }: {
  template: MatterTemplate; busy: boolean;
  onSave: (changes: Parameters<typeof patchTemplate>[1], done?: string) => Promise<unknown>; onDelete: () => void;
}) {
  const lists = useLookups();
  const types = lists.data?.find((l) => l.list_key === "matter_type")?.values ?? [];
  const [name, setName] = useState(template.name);
  const [description, setDescription] = useState(template.description);
  const [matterTypes, setMatterTypes] = useState<string[]>(template.matter_types);
  const [access, setAccess] = useState<string>(template.access_mode ?? "");
  const [folders, setFolders] = useState<TemplateFolder[]>(template.folders);
  useEffect(() => setFolders(template.folders), [template.folders]);

  const setFolder = (i: number, patch: Partial<TemplateFolder>) => setFolders((list) => list.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  const move = (i: number, by: number) => setFolders((list) => {
    const j = i + by;
    if (j < 0 || j >= list.length) return list;
    const next = [...list];
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });
  const dirty = name !== template.name || description !== template.description || access !== (template.access_mode ?? "")
    || JSON.stringify(matterTypes) !== JSON.stringify(template.matter_types) || JSON.stringify(folders) !== JSON.stringify(template.folders);

  return (
    <div className="space-y-5" data-testid="template-editor">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-xs font-medium text-ink">
          Name
          <Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} data-testid="template-name" />
        </label>
        <label className="space-y-1 text-xs font-medium text-ink">
          Who can see a matter made from it
          <select className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm font-normal" value={access} onChange={(e) => setAccess(e.target.value)}>
            <option value="">The firm's usual setting</option>
            <option value="team">The matter team</option>
            <option value="open">Everyone in the firm</option>
            <option value="restricted">Named people only</option>
          </select>
        </label>
        <label className="space-y-1 text-xs font-medium text-ink sm:col-span-2">
          What it is for
          <Input value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} />
        </label>
      </div>

      <div>
        <SectionLabel>Offered first for</SectionLabel>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-sm">
          {types.map((t) => (
            <label key={t.value_key} className="flex items-center gap-1.5">
              <input type="checkbox" checked={matterTypes.includes(t.label)}
                onChange={(e) => setMatterTypes((list) => (e.target.checked ? [...list, t.label] : list.filter((x) => x !== t.label)))} />
              {t.label}
            </label>
          ))}
          {matterTypes.length === 0 && <span className="text-xs text-muted-foreground">No type chosen: offered for every matter.</span>}
        </div>
      </div>

      <div>
        <SectionLabel right={<span className="text-xs text-muted-foreground">Write sub-folders as Parent/Child</span>}>Folders</SectionLabel>
        <ul className="divide-y divide-border rounded-lg border border-border bg-card" data-testid="template-folders">
          {folders.map((f, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2 px-3 py-1.5">
              <Input className="h-8 min-w-48 flex-1" value={f.path} maxLength={500} aria-label="Folder path" style={{ paddingLeft: `${0.75 + (f.path.split("/").length - 1) * 1}rem` }}
                onChange={(e) => setFolder(i, { path: e.target.value })} data-testid={`template-folder-${i}`} />
              <select className={selectCls} value={f.creation} aria-label="When it is made" onChange={(e) => setFolder(i, { creation: e.target.value as TemplateFolder["creation"] })}>
                <option value="with_matter">Made with the matter</option>
                <option value="optional">Offered later</option>
              </select>
              <select className={selectCls} value={f.purpose} aria-label="What it holds" onChange={(e) => setFolder(i, { purpose: e.target.value as TemplateFolder["purpose"] })}>
                <option value="documents">Documents</option>
                <option value="email">Email</option>
              </select>
              <label className="flex items-center gap-1 text-xs text-muted-foreground" title="Only whoever manages the matter can rename or remove it">
                <input type="checkbox" checked={f.fixed} onChange={(e) => setFolder(i, { fixed: e.target.checked })} /> Fixed
              </label>
              <Button size="sm" variant="ghost" className="px-1.5" onClick={() => move(i, -1)} aria-label="Move up"><Icon name="arrow_upward" style={{ fontSize: 16 }} /></Button>
              <Button size="sm" variant="ghost" className="px-1.5" onClick={() => move(i, 1)} aria-label="Move down"><Icon name="arrow_downward" style={{ fontSize: 16 }} /></Button>
              <Button size="sm" variant="ghost" className="px-1.5" onClick={() => setFolders((list) => list.filter((_, j) => j !== i))} aria-label={`Remove ${f.path}`}>
                <Icon name="close" style={{ fontSize: 16 }} />
              </Button>
            </li>
          ))}
          {folders.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">No folders yet.</li>}
        </ul>
        <Button size="sm" variant="outline" className="mt-2" data-testid="template-folder-add"
          onClick={() => setFolders((list) => [...list, { path: "", creation: "with_matter", purpose: "documents", fixed: false }])}>
          Add a folder
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
        <Button disabled={busy || !dirty || !name.trim() || folders.some((f) => !f.path.trim())} data-testid="template-save"
          onClick={() => void onSave({ name: name.trim(), description, matter_types: matterTypes, access_mode: (access || null) as MatterTemplate["access_mode"],
            folders: folders.map((f) => ({ ...f, path: f.path.trim() })) }, "Template saved")}>
          Save template
        </Button>
        <span className="text-xs text-muted-foreground">
          {template.matter_count} matter{template.matter_count === 1 ? "" : "s"} made from it. Saving does not change them; a matter's lead can add new folders from its page.
        </span>
        <span className="flex-1" />
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void onSave({ active: !template.active }, template.active ? "Retired" : "Brought back")} data-testid="template-retire">
          {template.active ? "Retire" : "Bring back"}
        </Button>
        {!template.is_system && template.matter_count === 0 && (
          <Button size="sm" variant="ghost" disabled={busy} onClick={onDelete} data-testid="template-delete">Delete</Button>
        )}
      </div>
    </div>
  );
}
