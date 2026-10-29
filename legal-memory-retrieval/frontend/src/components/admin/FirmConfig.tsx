import { useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  addLookupValue,
  createList,
  deleteList,
  patchLookupValue,
  putSetting,
  reorderLookup,
  resetSetting,
  useFirmSettings,
  useLookups,
  type FirmSetting,
  type LookupList,
  type LookupValue,
  type SettingValue,
} from "@/api/firmConfig";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Icon, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { StepDialog } from "@/components/common/StepDialog";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

function useSave(invalidate: string) {
  const { toast, identityKey } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const save = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, invalidate] });
      if (done) toast(done);
      return true;
    } catch (err) {
      toast(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, save };
}

// ── Settings ─────────────────────────────────────────────────────────────────

/** Firm settings, grouped as on the server. Read first; changing them is a deliberate edit with a review (plan 29). */
/** ``only`` shows one group (the Sign-in screen); by default the Sign-in group is left to that screen. */
export function SettingsSection({ only }: { only?: string } = {}) {
  const settings = useFirmSettings();
  const { save } = useSave("firm-settings");
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, SettingValue>>({});
  const [reviewing, setReviewing] = useState(false);
  const groups = useMemo(() => {
    const out: { name: string; items: FirmSetting[] }[] = [];
    for (const s of settings.data ?? []) {
      if (only ? s.group !== only : s.group === "Sign-in") continue;
      const g = out.find((x) => x.name === s.group);
      if (g) g.items.push(s);
      else out.push({ name: s.group, items: [s] });
    }
    return out;
  }, [settings.data, only]);

  if (settings.isPending) return <TableSkeleton />;
  const all = groups.flatMap((g) => g.items);
  const setDraftValue = (setting: FirmSetting, value: SettingValue | undefined) =>
    setDraft((d) => {
      const out = { ...d };
      if (value === undefined || value === setting.value) delete out[setting.key]; else out[setting.key] = value;
      return out;
    });
  const changes = all.filter((s) => s.key in draft);
  const show = (s: FirmSetting, v: SettingValue) =>
    s.kind === "bool" ? (v === true ? "On" : "Off") : s.kind === "choice" ? (s.choices.find((c) => c.value === String(v))?.label ?? String(v)) : String(v) || "—";
  const stop = () => { setEditing(false); setDraft({}); setReviewing(false); };
  const apply = async () => {
    for (const s of changes) {
      const v = draft[s.key];
      // Back to the default is "put back", not a stored copy of it.
      if (v === s.default) await resetSetting(s.key); else await putSetting(s.key, v);
      if (s.key.startsWith("captions.")) void queryClient.invalidateQueries({ queryKey: [identityKey] });
    }
    await save(async () => undefined, `Saved ${changes.length} ${changes.length === 1 ? "setting" : "settings"}`);
    stop();
  };

  return (
    <section className="space-y-6" data-testid="admin-settings">
      {editing ? (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-wine/40 bg-wine-soft/30 px-4 py-3 text-sm" data-testid="settings-editing-bar">
          <span className="font-medium">Editing.</span>
          <span className="text-muted-foreground">Nothing is saved until you have reviewed the changes.</span>
          <span className="ml-auto flex gap-2">
            <Button variant="outline" size="sm" onClick={stop} data-testid="settings-discard">{changes.length ? "Discard changes" : "Stop editing"}</Button>
            <Button size="sm" disabled={changes.length === 0} onClick={() => setReviewing(true)} data-testid="settings-review">
              Review {changes.length || ""} {changes.length === 1 ? "change" : "changes"}
            </Button>
          </span>
        </div>
      ) : (
        <Button variant="outline" size="sm" onClick={() => setEditing(true)} data-testid="settings-edit"><Icon name="edit" style={{ fontSize: 16 }} /> Edit…</Button>
      )}
      {groups.map((g) => (
        <div key={g.name}>
          {!only && <SectionLabel>{g.name}</SectionLabel>}
          <div className="divide-y divide-border rounded-lg border border-border bg-card">
            {g.items.map((st) => (
              <SettingRow key={st.key} setting={st} editing={editing} value={st.key in draft ? draft[st.key] : st.value}
                changed={st.key in draft} onChange={(v) => setDraftValue(st, v)} display={(v) => show(st, v)} />
            ))}
          </div>
        </div>
      ))}
      <StepDialog open={reviewing} onClose={() => setReviewing(false)} title="Review the changes" confirmLabel={`Save ${changes.length} ${changes.length === 1 ? "change" : "changes"}`}
        onConfirm={apply} testId="settings-review-dialog"
        steps={[{ name: "Review", question: "These take effect for the whole firm at once and are recorded in the audit trail.", ready: changes.length > 0, body: (
          <ul className="space-y-2 text-sm" data-testid="settings-review-list">
            {changes.map((c) => (
              <li key={c.key}>
                <span className="font-medium">{c.label}</span>
                <div className="text-muted-foreground">{show(c, c.value)} <span aria-hidden>→</span> <span className="font-medium text-foreground">{show(c, draft[c.key])}</span></div>
              </li>
            ))}
          </ul>
        ) }]} />
    </section>
  );
}

function SettingRow({ setting, editing, value, changed, onChange, display }: {
  setting: FirmSetting; editing: boolean; value: SettingValue; changed: boolean;
  onChange: (v: SettingValue | undefined) => void; display: (v: SettingValue) => string;
}) {
  const id = `setting-${setting.key}`;
  return (
    <div className={cn("flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3", changed && "bg-wine-soft/40")} data-testid={id}>
      <div className="min-w-0 flex-1 basis-64">
        <label htmlFor={id} className="text-sm font-medium text-ink">
          {setting.label}
        </label>
        {setting.help && <p className="text-xs text-muted-foreground">{setting.help}</p>}
      </div>
      <div className="flex items-center gap-2">
        {!editing ? (
          <span className="text-sm" data-testid={`${id}-value`}>
            {display(value)}
            {setting.changed && <span className="ml-2 text-xs text-muted-foreground">(default: {display(setting.default)})</span>}
          </span>
        ) : (
          <>
            {setting.kind === "bool" && <Switch id={id} checked={value === true} onCheckedChange={(v) => onChange(v)} />}
            {setting.kind === "choice" && (
              <select id={id} className="h-9 max-w-64 rounded-md border border-input bg-transparent px-2 text-sm" value={String(value)} onChange={(e) => onChange(e.target.value)}>
                {setting.choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            )}
            {(setting.kind === "text" || setting.kind === "int") && (
              <Input id={id} className={setting.kind === "int" ? "w-24" : "w-56"} type={setting.kind === "int" ? "number" : "text"}
                min={setting.minimum ?? undefined} max={setting.maximum ?? undefined} maxLength={setting.max_length ?? undefined}
                value={String(value)}
                onChange={(e) => onChange(setting.kind === "int" ? (Number.isInteger(Number(e.target.value)) && e.target.value !== "" ? Number(e.target.value) : setting.value) : e.target.value)} />
            )}
            <Button size="sm" variant="ghost" className={cn(value === setting.default && !changed && "invisible")} title={`Put back to ${display(setting.default)}`}
              disabled={value === setting.default} onClick={() => onChange(setting.default)}>
              Reset
            </Button>
          </>
        )}
      </div>
    </div>
  );
}

// ── Lists ────────────────────────────────────────────────────────────────────

/** The firm's pick-lists: choose one on the left, edit its values on the right. */
export function ListsSection() {
  const lists = useLookups(true);
  const { busy, save } = useSave("lookups");
  const confirm = useConfirm();
  const [selected, setSelected] = useState<string | null>(null);
  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");

  if (lists.isPending) return <TableSkeleton />;
  const all = lists.data ?? [];
  const current = all.find((l) => l.list_key === selected) ?? all[0];

  return (
    <section className="grid gap-6 md:grid-cols-[16rem_1fr]" data-testid="admin-lists">
      <div className="space-y-4">
        <ul className="space-y-0.5">
          {all.map((l) => (
            <li key={l.list_key}>
              <button
                type="button"
                onClick={() => setSelected(l.list_key)}
                data-testid={`list-${l.list_key}`}
                className={cn(
                  "flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm",
                  current?.list_key === l.list_key ? "bg-wine-soft font-semibold text-wine" : "hover:bg-secondary",
                )}
              >
                <span className="truncate">{l.name}</span>
                <span className="text-xs text-muted-foreground">{l.values.filter((v) => v.active).length}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="space-y-2 rounded-lg border border-border p-3">
          <div className="text-xs font-semibold text-ink">New list</div>
          <Input placeholder="Name (e.g. Deal stages)" value={newName} onChange={(e) => {
            setNewName(e.target.value);
            setNewKey(e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "l_$1").slice(0, 49));
          }} />
          <Button
            size="sm"
            className="w-full"
            disabled={busy || newName.trim().length < 1 || !/^[a-z][a-z0-9_]{1,48}$/.test(newKey)}
            data-testid="list-create"
            onClick={() =>
              void save(() => createList({ list_key: newKey, name: newName.trim() }), "List created").then((ok) => {
                if (ok) {
                  setSelected(newKey);
                  setNewName("");
                  setNewKey("");
                }
              })
            }
          >
            Create list
          </Button>
        </div>
      </div>

      {current && (
        <ListEditor
          key={current.list_key}
          list={current}
          busy={busy}
          save={save}
          onDelete={async () => {
            if (await confirm({ title: `Delete the list “${current.name}”?`, description: "Its values are deleted with it.", confirmLabel: "Delete list" }))
              void save(() => deleteList(current.list_key), "List deleted").then((ok) => ok && setSelected(null));
          }}
        />
      )}
    </section>
  );
}

function ListEditor({
  list,
  busy,
  save,
  onDelete,
}: {
  list: LookupList;
  busy: boolean;
  save: (fn: () => Promise<unknown>, done?: string) => Promise<boolean>;
  onDelete: () => void;
}) {
  const [label, setLabel] = useState("");
  const active = list.values.filter((v) => v.active);
  const retired = list.values.filter((v) => !v.active);

  const move = (index: number, by: number) => {
    const order = active.map((v) => v.value_key);
    const to = index + by;
    if (to < 0 || to >= order.length) return;
    [order[index], order[to]] = [order[to], order[index]];
    void save(() => reorderLookup(list.list_key, order));
  };

  return (
    <div className="space-y-4" data-testid="list-editor">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold text-ink">{list.name}</h2>
          {list.description && <p className="text-sm text-muted-foreground">{list.description}</p>}
        </div>
        {!list.is_system && (
          <Button size="sm" variant="ghost" disabled={busy} onClick={onDelete} data-testid="list-delete">
            Delete list
          </Button>
        )}
      </div>

      {!list.is_locked && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!label.trim()) return;
            void save(() => addLookupValue(list.list_key, { label: label.trim() }), "Added").then((ok) => ok && setLabel(""));
          }}
        >
          <Input className="max-w-sm" placeholder="Add a value" value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} data-testid="value-new" />
          <Button type="submit" disabled={busy || !label.trim()} data-testid="value-add">
            Add
          </Button>
        </form>
      )}

      <ul className="divide-y divide-border rounded-lg border border-border bg-card" data-testid="list-values">
        {active.map((v, i) => (
          <ValueRow key={v.value_key} list={list} value={v} busy={busy} save={save} onUp={i > 0 ? () => move(i, -1) : undefined} onDown={i < active.length - 1 ? () => move(i, 1) : undefined} />
        ))}
        {active.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">No values yet.</li>}
      </ul>

      {retired.length > 0 && (
        <div>
          <SectionLabel>Retired (kept for old records)</SectionLabel>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {retired.map((v) => (
              <ValueRow key={v.value_key} list={list} value={v} busy={busy} save={save} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function ValueRow({
  list,
  value,
  busy,
  save,
  onUp,
  onDown,
}: {
  list: LookupList;
  value: LookupValue;
  busy: boolean;
  save: (fn: () => Promise<unknown>, done?: string) => Promise<boolean>;
  onUp?: () => void;
  onDown?: () => void;
}) {
  const [draft, setDraft] = useState(value.label);
  useEffect(() => setDraft(value.label), [value.label]);
  const rename = () => {
    const next = draft.trim();
    if (!next || next === value.label) return setDraft(value.label);
    void save(() => patchLookupValue(list.list_key, value.value_key, { label: next }), "Renamed").then((ok) => !ok && setDraft(value.label));
  };
  return (
    <li className="flex items-center gap-2 px-3 py-1.5" data-testid={`value-${value.value_key}`}>
      <Input
        className={cn("h-8 flex-1 border-transparent bg-transparent shadow-none focus-visible:border-input", !value.active && "text-muted-foreground")}
        value={draft}
        maxLength={200}
        disabled={busy}
        aria-label={`Name of ${value.label}`}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={rename}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") setDraft(value.label);
        }}
      />
      {value.active && (
        <>
          <Button size="sm" variant="ghost" className="px-1.5" disabled={busy || !onUp} onClick={onUp} aria-label={`Move ${value.label} up`}>
            <Icon name="arrow_upward" style={{ fontSize: 16 }} />
          </Button>
          <Button size="sm" variant="ghost" className="px-1.5" disabled={busy || !onDown} onClick={onDown} aria-label={`Move ${value.label} down`}>
            <Icon name="arrow_downward" style={{ fontSize: 16 }} />
          </Button>
        </>
      )}
      {!list.is_locked && (
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          data-testid={`value-toggle-${value.value_key}`}
          onClick={() => void save(() => patchLookupValue(list.list_key, value.value_key, { active: !value.active }), value.active ? "Retired" : "Brought back")}
        >
          {value.active ? "Retire" : "Bring back"}
        </Button>
      )}
    </li>
  );
}
