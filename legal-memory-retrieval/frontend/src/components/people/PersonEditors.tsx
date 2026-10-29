import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { deactivatePerson, firmError, getPersonLimits, reactivatePerson, setPersonLimits, updatePerson, type Usage } from "@/api/firm";
import type { Person } from "@/api/types";
import { Field, fieldControl } from "@/components/common/Field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";

const list = (text: string) => text.split(/[,\n]/).map((s) => s.trim()).filter(Boolean);

export function usePersonWrite(personId: string) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      for (const k of ["person", "people", "admin-users"]) await queryClient.invalidateQueries({ queryKey: [identityKey, k] });
      toast(done);
      return true;
    } catch (err) {
      setError(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, error, personId };
}

/** An administrator edits someone's profile: title, office, email, what they practise. */
export function EditPersonDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { run, busy, error } = usePersonWrite(person.member_id);
  const [name, setName] = useState(person.name);
  const [role, setRole] = useState(person.role);
  const [office, setOffice] = useState(person.office ?? "");
  const [email, setEmail] = useState(person.email ?? "");
  const [areas, setAreas] = useState(person.practice_areas.join(", "));
  const [specs, setSpecs] = useState(person.specializations.join(", "));
  const submit = async () => {
    const body = { name: name.trim(), role: role.trim(), office, email, practice_areas: list(areas), specializations: list(specs) };
    if (await run(() => updatePerson(person.member_id, body), "Profile updated")) onClose();
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid="edit-person-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Edit {person.name}</DialogTitle>
          <DialogDescription>Changes are recorded in the audit trail.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Name">{(f) => <input {...f} className={fieldControl} value={name} onChange={(e) => setName(e.target.value)} data-testid="edit-person-name" />}</Field>
            <Field label="Title">{(f) => <input {...f} className={fieldControl} value={role} onChange={(e) => setRole(e.target.value)} />}</Field>
            <Field label="Office">{(f) => <input {...f} className={fieldControl} value={office} onChange={(e) => setOffice(e.target.value)} />}</Field>
            <Field label="Email">{(f) => <input {...f} type="email" className={fieldControl} value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          </div>
          <Field label="Practice areas" hint="Separate with commas.">{(f) => <input {...f} className={fieldControl} value={areas} onChange={(e) => setAreas(e.target.value)} />}</Field>
          <Field label="Specialisations" hint="Separate with commas.">{(f) => <textarea {...f} className={`${fieldControl} min-h-16`} value={specs} onChange={(e) => setSpecs(e.target.value)} />}</Field>
          {error && <p className="text-destructive" role="alert" data-testid="form-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button disabled={busy || !name.trim()} onClick={() => void submit()} data-testid="edit-person-save">{busy ? "Saving…" : "Save"}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Someone has left or is away: they can no longer sign in or be staffed, and their history stays. */
export function DeactivatePersonDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { run, busy, error } = usePersonWrite(person.member_id);
  const [reason, setReason] = useState("");
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="deactivate-person-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Deactivate {person.name}?</DialogTitle>
          <DialogDescription>
            They can no longer sign in, their keys stop working and they cannot be staffed on matters. Their past work and history stay. You can reactivate them.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <Field label="Why" hint="Recorded in the audit trail. Required.">
            {(f) => <textarea {...f} className={`${fieldControl} min-h-16`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="deactivate-reason" />}
          </Field>
          {error && <p className="text-destructive" role="alert" data-testid="form-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button
              variant="destructive"
              disabled={busy || !reason.trim()}
              onClick={() => void run(() => deactivatePerson(person.member_id, reason.trim()), `${person.name} deactivated`).then((ok) => ok && onClose())}
              data-testid="deactivate-confirm"
            >
              {busy ? "Working…" : "Deactivate"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function useReactivate(person: Person) {
  const { run, busy } = usePersonWrite(person.member_id);
  return { busy, reactivate: () => run(() => reactivatePerson(person.member_id), `${person.name} reactivated`) };
}


const LIMIT_FIELDS = [
  { kind: "ai_requests", label: "AI requests a day", hint: "Ask, the assistant, AI review, drafting, workflows." },
  { kind: "uploads", label: "File uploads a day", hint: "" },
  { kind: "agent_calls", label: "Requests from AI tools a day", hint: "Claude, MCP clients and agents using this person's access." },
  { kind: "ai_tokens", label: "Model tokens a day", hint: "Checked before each AI request." },
] as const;

/** An administrator sets someone's daily limits and the date their access ends — for investor and trial accounts. Empty
 *  uses the firm's setting (Firm rules → Usage limits); 0 there means no limit. */
export function LimitsDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { run, busy, error } = usePersonWrite(person.member_id);
  const [data, setData] = useState<Usage | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [ends, setEnds] = useState("");
  useEffect(() => {
    void getPersonLimits(person.member_id).then((u) => {
      setData(u);
      setValues(Object.fromEntries(LIMIT_FIELDS.map((f) => [f.kind, u.own_limits?.[f.kind] == null ? "" : String(u.own_limits[f.kind])])));
      setEnds(u.expires_at ? u.expires_at.slice(0, 10) : "");
    });
  }, [person.member_id]);
  const save = async () => {
    const body: Record<string, unknown> = Object.fromEntries(LIMIT_FIELDS.map((f) => [`daily_${f.kind}`, values[f.kind] === "" ? null : Number(values[f.kind])]));
    body.expires_at = ends ? `${ends}T23:59:59Z` : null;
    if (await run(() => setPersonLimits(person.member_id, body), `${person.name}'s limits saved`)) onClose();
  };
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="limits-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Limits for {person.name}</DialogTitle>
          <DialogDescription>Each day starts again at midnight UTC. Leave a field empty to use the firm's setting.</DialogDescription>
        </DialogHeader>
        {!data ? <p className="text-sm text-muted-foreground">Loading…</p> : (
          <div className="space-y-3">
            {LIMIT_FIELDS.map((f) => {
              const today = data.kinds.find((k) => k.kind === f.kind);
              return (
                <Field key={f.kind} label={f.label} hint={`${f.hint}${f.hint ? " " : ""}Used today: ${today?.used ?? 0}${today?.limit ? ` of ${today.limit}` : ""}.`}>
                  {(p) => <input {...p} type="number" min={0} inputMode="numeric" className={fieldControl} value={values[f.kind] ?? ""} placeholder="Firm setting"
                    onChange={(e) => setValues((v) => ({ ...v, [f.kind]: e.target.value }))} data-testid={`limit-${f.kind}`} />}
                </Field>
              );
            })}
            <Field label="Access ends on" hint="After this day the person cannot sign in or use any key. Empty: no end.">
              {(p) => <input {...p} type="date" className={fieldControl} value={ends} onChange={(e) => setEnds(e.target.value)} data-testid="limit-expires" />}
            </Field>
          </div>
        )}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy} className="mr-auto">Cancel</Button>
          <Button onClick={() => void save()} disabled={busy || !data} data-testid="limits-save">{busy ? "Saving…" : "Save"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
