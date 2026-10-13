import { useMemo, useState } from "react";
import type { ProfileEntry, ProfileField, ProfileSection, ProfileValue } from "@/api/profileFields";
import { useLookups } from "@/api/firmConfig";
import { usePeople } from "@/api/resources";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, fieldControl } from "@/components/common/Field";
import { SectionLabel } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";

export type ProfileValues = Record<string, ProfileValue>

const isEmpty = (v: ProfileValue | undefined) => v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);

/** One control per field, chosen by the field's kind. ``onChange(null)`` clears the field. */
function Control({ field, value, onChange, id, describedBy }: {
  field: ProfileField; value: ProfileValue | undefined; onChange: (v: ProfileValue) => void; id: string; describedBy?: string;
}) {
  const lists = useLookups();
  const people = usePeople();
  const common = { id, "aria-describedby": describedBy, "data-testid": `profile-${field.field_key}`, className: fieldControl };
  const options = lists.data?.find((l) => l.list_key === field.lookup_list_key)?.values ?? [];

  switch (field.kind) {
    case "long_text":
      return <textarea {...common} className={`${fieldControl} min-h-20`} value={(value as string) ?? ""} maxLength={10000} onChange={(e) => onChange(e.target.value)} />;
    case "number":
    case "money":
      return (
        <input {...common} type="number" min={field.kind === "money" ? 0 : undefined} step="any" value={value === null || value === undefined ? "" : String(value)}
          onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
      );
    case "date":
      return <input {...common} type="date" value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)} />;
    case "yes_no":
      return (
        <select {...common} value={value === true ? "yes" : value === false ? "no" : ""} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "yes")}>
          <option value="">Not set</option>
          <option value="yes">Yes</option>
          <option value="no">No</option>
        </select>
      );
    case "choice": {
      // A value retired from its list stays selectable on a record that already has it.
      const current = typeof value === "string" && value && !options.some((o) => o.value_key === value) ? value : null;
      return (
        <select {...common} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Not set</option>
          {current && <option value={current}>{current} (retired)</option>}
          {options.map((o) => <option key={o.value_key} value={o.value_key}>{o.label}</option>)}
        </select>
      );
    }
    case "multi_choice": {
      const chosen = Array.isArray(value) ? value : [];
      return (
        <div id={id} role="group" aria-describedby={describedBy} className="flex flex-wrap gap-x-4 gap-y-1.5" data-testid={`profile-${field.field_key}`}>
          {options.map((o) => (
            <label key={o.value_key} className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={chosen.includes(o.value_key)}
                onChange={(e) => onChange(e.target.checked ? [...chosen, o.value_key] : chosen.filter((k) => k !== o.value_key))} />
              {o.label}
            </label>
          ))}
        </div>
      );
    }
    case "person":
      return (
        <select {...common} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Not set</option>
          {(people.data ?? []).map((p) => <option key={p.member_id} value={p.member_id}>{p.name}, {p.role}</option>)}
        </select>
      );
    case "list":
      return (
        <textarea {...common} className={`${fieldControl} min-h-16`} placeholder="One per line" value={Array.isArray(value) ? value.join("\n") : ""}
          onChange={(e) => onChange(e.target.value.split("\n"))} />
      );
    default:
      return <input {...common} type="text" maxLength={500} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />;
  }
}

/** Lists are typed one per line; blank lines are dropped only when the form is read out, so typing a new line works. */
export function tidyProfile(values: ProfileValues): ProfileValues {
  const out: ProfileValues = {};
  for (const [k, v] of Object.entries(values)) {
    if (Array.isArray(v)) {
      const items = v.map((s) => s.trim()).filter(Boolean);
      out[k] = items.length ? items : null;
    } else out[k] = typeof v === "string" && !v.trim() ? null : v;
  }
  return out;
}

/**
 * The fields of a record type as a form, grouped under their headings. ``applies`` is the matter type: fields
 * limited to other types are left out. ``requiredOnly`` shows just what must be filled (the short "new" forms).
 */
export function ProfileForm({ fields, values, onChange, applies, requiredOnly }: {
  fields: ProfileField[]; values: ProfileValues; onChange: (next: ProfileValues) => void; applies?: string | null; requiredOnly?: boolean;
}) {
  const groups = useMemo(() => {
    const out: { section: string; fields: ProfileField[] }[] = [];
    for (const f of fields) {
      if (!f.active && isEmpty(values[f.field_key])) continue;
      if (requiredOnly && !f.required) continue;
      if (f.applies_to.length && !f.applies_to.includes(applies ?? "") && isEmpty(values[f.field_key])) continue;
      const g = out.find((x) => x.section === f.section);
      if (g) g.fields.push(f);
      else out.push({ section: f.section, fields: [f] });
    }
    return out;
    // values is read only to keep already-filled retired fields on the form
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fields, applies, requiredOnly]);

  if (!groups.length) return null;
  return (
    <div className="space-y-5" data-testid="profile-form">
      {groups.map((g) => (
        <fieldset key={g.section} className="space-y-3">
          <legend className="meta-label text-xs">{g.section}</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {g.fields.map((f) => (
              <Field key={f.field_key} label={f.required ? `${f.label} (required)` : f.label} hint={f.help || undefined}
                className={f.kind === "long_text" || f.kind === "list" || f.kind === "multi_choice" ? "sm:col-span-2" : undefined}>
                {(p) => (
                  <Control field={f} id={p.id} describedBy={p["aria-describedby"]} value={values[f.field_key]}
                    onChange={(v) => onChange({ ...values, [f.field_key]: v })} />
                )}
              </Field>
            ))}
          </div>
        </fieldset>
      ))}
    </div>
  );
}

function shown(entry: ProfileEntry): string {
  const d = entry.display;
  if (isEmpty(d)) return "";
  if (Array.isArray(d)) return d.join(", ");
  if (entry.kind === "date") return formatDate(String(d));
  if (entry.kind === "money" || entry.kind === "number") return Number(d).toLocaleString("en-IN");
  return String(d);
}

/** A record's profile, read-only: only the fields that have a value, under their headings. */
export function ProfileCard({ sections, canEdit, onEdit, testId = "profile-card" }: {
  sections: ProfileSection[]; canEdit?: boolean; onEdit?: () => void; testId?: string;
}) {
  const filled = sections.map((s) => ({ ...s, fields: s.fields.filter((f) => !isEmpty(f.value)) })).filter((s) => s.fields.length);
  return (
    <section data-testid={testId}>
      <SectionLabel right={canEdit && onEdit ? (
        <button type="button" onClick={onEdit} className="text-xs font-semibold text-wine hover:underline" data-testid={`${testId}-edit`}>
          {filled.length ? "Edit details" : "Add details"}
        </button>
      ) : undefined}>
        Details
      </SectionLabel>
      {filled.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing recorded yet.</p>
      ) : (
        <div className="space-y-4">
          {filled.map((s) => (
            <div key={s.section}>
              <div className="meta-label pb-1 text-xs">{s.section}</div>
              <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-[minmax(9rem,auto)_1fr]">
                {s.fields.map((f) => (
                  <div key={f.field_key} className="contents" data-testid={`profile-value-${f.field_key}`}>
                    <dt className="text-muted-foreground">{f.label}</dt>
                    <dd className="min-w-0 break-words text-foreground">{shown(f)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

/** Edit a record's profile. Only what changed is sent; clearing a field removes its value. */
export function ProfileDialog({ open, onClose, title, sections, applies, onSave }: {
  open: boolean; onClose: () => void; title: string; sections: ProfileSection[]; applies?: string | null;
  /** Save the changed fields; resolve to an error message, or null when saved. */
  onSave: (changes: ProfileValues) => Promise<string | null>;
}) {
  const fields = useMemo(() => sections.flatMap((s) => s.fields), [sections]);
  const initial = useMemo(() => Object.fromEntries(fields.map((f) => [f.field_key, f.value])) as ProfileValues, [fields]);
  const [values, setValues] = useState<ProfileValues>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    const tidy = tidyProfile(values);
    const changes: ProfileValues = {};
    for (const f of fields) {
      const before = isEmpty(initial[f.field_key]) ? null : initial[f.field_key];
      const after = tidy[f.field_key] ?? null;
      if (JSON.stringify(before) !== JSON.stringify(after)) changes[f.field_key] = after;
    }
    if (!Object.keys(changes).length) return onClose();
    setBusy(true);
    setError(null);
    const problem = await onSave(changes);
    setBusy(false);
    if (problem) setError(problem);
    else onClose();
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto" data-testid="profile-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{title}</DialogTitle>
          <DialogDescription>Leave a field empty to clear it. Changes are recorded in the audit trail.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 text-sm">
          <ProfileForm fields={fields} values={values} onChange={setValues} applies={applies} />
          {error && <p className="text-sm text-destructive" role="alert" data-testid="profile-error">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button disabled={busy} onClick={() => void submit()} data-testid="profile-save">{busy ? "Saving…" : "Save details"}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
