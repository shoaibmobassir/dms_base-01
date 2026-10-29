import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  KIND_LABELS,
  createProfileField,
  deleteProfileField,
  patchProfileField,
  reorderProfileFields,
  useProfileFields,
  type ProfileField,
  type ProfileKind,
  type ProfileScope,
} from "@/api/profileFields";
import { useLookups } from "@/api/firmConfig";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Icon, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

const SCOPES: { key: ProfileScope; label: string }[] = [
  { key: "matter", label: "Matters" },
  { key: "client", label: "Clients" },
  { key: "document", label: "Documents" },
];

/** The fields a firm records on matters, clients and documents: ours can be renamed, required or retired; the firm adds its own. */
export function FieldsSection() {
  const [scope, setScope] = useState<ProfileScope>("matter");
  const fields = useProfileFields(scope, true);
  const lists = useLookups();
  const { toast, identityKey } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<ProfileKind>("text");
  const [listKey, setListKey] = useState("");
  const [section, setSection] = useState("");

  const save = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "profile-fields"] });
      if (done) toast(done);
      return true;
    } catch (err) {
      toast(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const all = fields.data ?? [];
  const active = all.filter((f) => f.active);
  const retired = all.filter((f) => !f.active);
  const sections = [...new Set(active.map((f) => f.section))];
  const needsList = kind === "choice" || kind === "multi_choice";

  const move = (key: string, by: number) => {
    const order = active.map((f) => f.field_key);
    const i = order.indexOf(key);
    const j = i + by;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    void save(() => reorderProfileFields(scope, order));
  };

  return (
    <section className="space-y-6" data-testid="admin-fields">
      <div className="flex flex-wrap gap-1">
        {SCOPES.map((s) => (
          <button key={s.key} type="button" onClick={() => setScope(s.key)} data-testid={`fields-scope-${s.key}`}
            className={cn("rounded-md px-3 py-1.5 text-sm", scope === s.key ? "bg-wine-soft font-semibold text-wine" : "text-muted-foreground hover:bg-secondary")}>
            {s.label}
          </button>
        ))}
      </div>

      <form
        className="grid items-end gap-3 rounded-lg border border-border p-4 sm:grid-cols-[1fr_12rem_12rem_10rem_auto]"
        onSubmit={(e) => {
          e.preventDefault();
          void save(() => createProfileField(scope, { label: label.trim(), kind, lookup_list_key: needsList ? listKey : null, section: section.trim() || "Details" }),
            "Field added").then((ok) => ok && setLabel(""));
        }}
      >
        <label className="space-y-1 text-xs font-medium text-ink">
          New field
          <Input value={label} maxLength={120} placeholder="e.g. Funding arrangement" onChange={(e) => setLabel(e.target.value)} data-testid="field-new-label" />
        </label>
        <label className="space-y-1 text-xs font-medium text-ink">
          What it holds
          <select className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm font-normal" value={kind}
            onChange={(e) => setKind(e.target.value as ProfileKind)} data-testid="field-new-kind">
            {(Object.keys(KIND_LABELS) as ProfileKind[]).map((k) => <option key={k} value={k}>{KIND_LABELS[k]}</option>)}
          </select>
        </label>
        <label className={cn("space-y-1 text-xs font-medium text-ink", !needsList && "invisible")}>
          Which list
          <select className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm font-normal" value={listKey}
            onChange={(e) => setListKey(e.target.value)} data-testid="field-new-list" disabled={!needsList}>
            <option value="">Choose a list…</option>
            {(lists.data ?? []).map((l) => <option key={l.list_key} value={l.list_key}>{l.name}</option>)}
          </select>
        </label>
        <label className="space-y-1 text-xs font-medium text-ink">
          Under the heading
          <Input value={section} maxLength={120} placeholder="Details" list="field-sections" onChange={(e) => setSection(e.target.value)} />
          <datalist id="field-sections">{sections.map((s) => <option key={s} value={s} />)}</datalist>
        </label>
        <Button type="submit" disabled={busy || !label.trim() || (needsList && !listKey)} data-testid="field-add">Add field</Button>
      </form>

      {fields.isPending ? <TableSkeleton /> : (
        <>
          {sections.map((s) => (
            <div key={s}>
              <SectionLabel>{s}</SectionLabel>
              <ul className="divide-y divide-border rounded-lg border border-border bg-card">
                {active.filter((f) => f.section === s).map((f) => (
                  <FieldRow key={f.field_key} field={f} busy={busy} lists={lists.data ?? []}
                    onUp={() => move(f.field_key, -1)} onDown={() => move(f.field_key, 1)}
                    onPatch={(changes, done) => void save(() => patchProfileField(scope, f.field_key, changes), done)}
                    onDelete={async () => {
                      if (await confirm({ title: `Delete the field “${f.label}”?`, description: "No record holds a value for it, so nothing is lost.", confirmLabel: "Delete field" }))
                        void save(() => deleteProfileField(scope, f.field_key), "Field deleted");
                    }} />
                ))}
              </ul>
            </div>
          ))}
          {active.length === 0 && <p className="text-sm text-muted-foreground">No fields yet.</p>}
          {retired.length > 0 && (
            <div>
              <SectionLabel>Retired (still shown on records that have a value)</SectionLabel>
              <ul className="divide-y divide-border rounded-lg border border-border">
                {retired.map((f) => (
                  <li key={f.field_key} className="flex items-center justify-between gap-3 px-3 py-2 text-sm text-muted-foreground" data-testid={`field-${f.field_key}`}>
                    <span>{f.label} <span className="text-xs">· {KIND_LABELS[f.kind]}</span></span>
                    <Button size="sm" variant="ghost" disabled={busy} onClick={() => void save(() => patchProfileField(scope, f.field_key, { active: true }), "Brought back")}>
                      Bring back
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function FieldRow({ field, busy, lists, onPatch, onDelete, onUp, onDown }: {
  field: ProfileField; busy: boolean; lists: { list_key: string; name: string }[];
  onPatch: (changes: Partial<ProfileField>, done?: string) => void; onDelete: () => void; onUp: () => void; onDown: () => void;
}) {
  const confirm = useConfirm();
  const [draft, setDraft] = useState(field.label);
  useEffect(() => setDraft(field.label), [field.label]);
  const rename = () => {
    const next = draft.trim();
    if (!next || next === field.label) return setDraft(field.label);
    onPatch({ label: next }, "Renamed");
  };
  const list = field.lookup_list_key ? lists.find((l) => l.list_key === field.lookup_list_key)?.name ?? field.lookup_list_key : null;
  return (
    <li className="flex flex-wrap items-center gap-2 px-3 py-1.5" data-testid={`field-${field.field_key}`}>
      <Input className="h-8 min-w-40 flex-1 border-transparent bg-transparent shadow-none focus-visible:border-input" value={draft} maxLength={120}
        disabled={busy} aria-label={`Name of ${field.label}`} onChange={(e) => setDraft(e.target.value)} onBlur={rename}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") setDraft(field.label);
        }} />
      <span className="w-44 shrink-0 text-xs text-muted-foreground">{KIND_LABELS[field.kind]}{list ? `: ${list}` : ""}</span>
      <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Switch checked={field.required} disabled={busy} onCheckedChange={async (v) => {
          // Changes what every person must fill in from now on: ask first, and say what it does and does not do.
          if (!(await confirm({
            title: v ? `Make “${field.label}” required?` : `Stop requiring “${field.label}”?`,
            description: v ? "Everyone opening or saving a record will have to give a value for it. Records already saved are not changed."
              : "People may leave it empty. Values already saved are kept.",
            confirmLabel: v ? "Make it required" : "Stop requiring it",
          }))) return;
          onPatch({ required: v }, v ? "Now required" : "No longer required");
        }}
          aria-label={`${field.label} is required`} data-testid={`field-required-${field.field_key}`} />
        Required
      </label>
      <Button size="sm" variant="ghost" className="px-1.5" disabled={busy} onClick={onUp} aria-label={`Move ${field.label} up`}>
        <Icon name="arrow_upward" style={{ fontSize: 16 }} />
      </Button>
      <Button size="sm" variant="ghost" className="px-1.5" disabled={busy} onClick={onDown} aria-label={`Move ${field.label} down`}>
        <Icon name="arrow_downward" style={{ fontSize: 16 }} />
      </Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={async () => {
        if (!(await confirm({ title: `Retire “${field.label}”?`, description: "It disappears from forms. Values already saved on records are kept, and it can be brought back.", confirmLabel: "Retire the field", destructive: true }))) return;
        onPatch({ active: false }, "Retired");
      }} data-testid={`field-retire-${field.field_key}`}>
        Retire
      </Button>
      {!field.is_system && (
        <Button size="sm" variant="ghost" disabled={busy} onClick={onDelete} data-testid={`field-delete-${field.field_key}`}>
          Delete
        </Button>
      )}
    </li>
  );
}
