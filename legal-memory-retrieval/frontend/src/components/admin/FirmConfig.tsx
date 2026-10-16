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

/** Firm settings, grouped as on the server. Each saves on its own; a changed one can be put back. */
/** ``only`` shows one group (the Sign-in screen); by default the Sign-in group is left to that screen. */
export function SettingsSection({ only }: { only?: string } = {}) {
  const settings = useFirmSettings();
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
  return (
    <section className="space-y-8" data-testid="admin-settings">
      {groups.map((g) => (
        <div key={g.name}>
          {!only && <SectionLabel>{g.name}</SectionLabel>}
          <div className="divide-y divide-border rounded-lg border border-border bg-card">
            {g.items.map((s) => (
              <SettingRow key={s.key} setting={s} />
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

function SettingRow({ setting }: { setting: FirmSetting }) {
  const { busy, save } = useSave("firm-settings");
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(String(setting.value));
  useEffect(() => setDraft(String(setting.value)), [setting.value]);

  const commit = (value: SettingValue) =>
    save(() => putSetting(setting.key, value), "Saved").then((ok) => {
      // Captions live in the shell's firm profile.
      if (ok && setting.key.startsWith("captions.")) void queryClient.invalidateQueries({ queryKey: [identityKey] });
      if (!ok) setDraft(String(setting.value));
    });

  const commitDraft = () => {
    if (draft === String(setting.value)) return;
    if (setting.kind === "int") {
      const n = Number(draft);
      if (!Number.isInteger(n)) return setDraft(String(setting.value));
      void commit(n);
    } else void commit(draft);
  };

  const id = `setting-${setting.key}`;
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3" data-testid={id}>
      <div className="min-w-0 flex-1 basis-64">
        <label htmlFor={id} className="text-sm font-medium text-ink">
          {setting.label}
        </label>
        {setting.help && <p className="text-xs text-muted-foreground">{setting.help}</p>}
      </div>
      <div className="flex items-center gap-2">
        {setting.kind === "bool" && (
          <Switch id={id} checked={setting.value === true} disabled={busy} onCheckedChange={(v) => void commit(v)} />
        )}
        {setting.kind === "choice" && (
          <select
            id={id}
            className="h-9 max-w-64 rounded-md border border-input bg-transparent px-2 text-sm"
            value={String(setting.value)}
            disabled={busy}
            onChange={(e) => void commit(e.target.value)}
          >
            {setting.choices.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        )}
        {(setting.kind === "text" || setting.kind === "int") && (
          <Input
            id={id}
            className={setting.kind === "int" ? "w-24" : "w-56"}
            type={setting.kind === "int" ? "number" : "text"}
            min={setting.minimum ?? undefined}
            max={setting.maximum ?? undefined}
            maxLength={setting.max_length ?? undefined}
            value={draft}
            disabled={busy}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitDraft}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              if (e.key === "Escape") setDraft(String(setting.value));
            }}
          />
        )}
        <Button
          size="sm"
          variant="ghost"
          className={cn(!setting.changed && "invisible")}
          disabled={busy || !setting.changed}
          title={`Put back to ${String(setting.default)}`}
          onClick={() => void save(() => resetSetting(setting.key), "Put back to the default")}
        >
          Reset
        </Button>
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
