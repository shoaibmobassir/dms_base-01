import { TemplatePicker } from "@/components/matter/MatterTemplate";
import { useLookups } from "@/api/firmConfig";
import { useProfileFields } from "@/api/profileFields";
import { ProfileForm, tidyProfile, type ProfileValues } from "@/components/profile/ProfileFields";
import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  EVENT_KINDS,
  RELATIONS,
  ROLES,
  addArgument,
  addEvent,
  closeMatter,
  createMatter,
  getCloseCheck,
  reopenMatter,
  deleteCheck,
  deleteMatter,
  deleteArgument,
  deleteEvent,
  firmError,
  linkMatter,
  removeStaff,
  setStaff,
  unlinkMatter,
  updateArgument,
  updateEvent,
  updateMatter,
  type MatterInput,
} from "@/api/firm";
import { useMatters, usePeople } from "@/api/resources";
import type { MatterArgument, MatterDetail, TeamMember, TimelineEvent } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Icon } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";
import { ClientPicker } from "@/components/common/ClientPicker";
import { PersonPicker } from "@/components/common/PersonPicker";
import { useConfirm } from "@/components/common/Confirm";
import { Field, fieldControl } from "@/components/common/Field";
import { useApp } from "@/context/AppContext";
import { todayISO } from "@/lib/format";

const inputCls = fieldControl;

/** Run a write, report its outcome, and refresh what it changed. */
export function useFirmWrite(matterId?: string) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async <T,>(fn: () => Promise<T>, done?: string): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      const out = await fn();
      if (matterId) await queryClient.invalidateQueries({ queryKey: [identityKey, "matter", matterId] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matters"] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "arguments"] }); // the argument bank
      if (done) toast(done);
      return out;
    } catch (err) {
      setError(firmError(err));
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, error, setError };
}

function Shell({ open, onClose, title, description, children, testId }: {
  open: boolean; onClose: () => void; title: string; description?: ReactNode; children: ReactNode; testId?: string;
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid={testId}>
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{title}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>
        <div className="space-y-3 text-sm">{children}</div>
      </DialogContent>
    </Dialog>
  );
}

function Footer({ busy, error, onCancel, onSubmit, label, disabled, testId }: {
  busy: boolean; error: string | null; onCancel: () => void; onSubmit: () => void; label: string; disabled?: boolean; testId?: string;
}) {
  return (
    <>
      {error && <p className="text-sm text-destructive" data-testid="form-error">{error}</p>}
      <div className="sticky -bottom-6 -mx-6 -mb-6 flex justify-end gap-2 border-t border-border bg-card px-6 py-3">
        <Button variant="outline" onClick={onCancel}>Cancel</Button>
        <Button disabled={busy || disabled} onClick={onSubmit} data-testid={testId}>{busy ? "Saving…" : label}</Button>
      </div>
    </>
  );
}

/** Pick the team by name: a filter box and ticks, instead of a list that needs Ctrl-click. */
export function TeamChooser({ people, value, onChange, label = "Team besides you", testId = "new-matter-team" }: {
  people: { member_id: string; name: string; role?: string | null }[]; value: string[]; onChange: (ids: string[]) => void; label?: string; testId?: string;
}) {
  const [q, setQ] = useState("");
  const shown = people.filter((p) => !q.trim() || p.name.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 40);
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <fieldset className="space-y-1.5" data-testid={testId}>
      <legend className="text-sm font-medium">{label} {value.length > 0 && <span className="font-normal text-muted-foreground">· {value.length} chosen</span>}</legend>
      <input className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a person" aria-label="Find a person for the team" />
      <ul className="max-h-36 overflow-y-auto rounded-md border border-border">
        {shown.map((p) => (
          <li key={p.member_id}>
            <label className="flex min-h-9 cursor-pointer items-center gap-2 px-3 py-1.5 hover:bg-secondary/60">
              <input type="checkbox" checked={value.includes(p.member_id)} onChange={() => toggle(p.member_id)} />
              <span className="min-w-0 flex-1 truncate">{p.name}</span>
              {p.role && <span className="shrink-0 text-xs text-muted-foreground">{p.role}</span>}
            </label>
          </li>
        ))}
        {shown.length === 0 && <li className="px-3 py-2 text-xs text-muted-foreground">Nobody by that name.</li>}
      </ul>
    </fieldset>
  );
}

const lines = (text: string) => text.split("\n").map((s) => s.trim()).filter(Boolean);

// ── new matter ───────────────────────────────────────────────────────────────

export function NewMatterDialog({ open, onClose, onCreated, defaultClientId }: { open: boolean; onClose: () => void; onCreated: (id: string) => void; defaultClientId?: string }) {
  const { me } = useApp();
  const people = usePeople();
  const { run, busy, error } = useFirmWrite();
  const [form, setForm] = useState<MatterInput>({ title: "", client_id: defaultClientId ?? "", practice_area: "", access_mode: "team" });
  const [facts, setFacts] = useState("");
  const [team, setTeam] = useState<string[]>([]);
  const set = (patch: Partial<MatterInput>) => setForm((f) => ({ ...f, ...patch }));
  // Profile fields: the required ones are always on the form; the rest open on request.
  const fields = useProfileFields("matter");
  const lists = useLookups();
  const options = (key: string) => lists.data?.find((l) => l.list_key === key)?.values ?? [];
  const [profile, setProfile] = useState<ProfileValues>({});
  const [more, setMore] = useState(false);
  // undefined until the person (or the suggestion for the matter type) picks; null = no template.
  const [templateId, setTemplateId] = useState<string | null | undefined>(undefined);
  const [optionalFolders, setOptionalFolders] = useState<string[]>([]);
  const hasRequired = (fields.data ?? []).some((f) => f.required);

  const submit = async () => {
    const filled = Object.fromEntries(Object.entries(tidyProfile(profile)).filter(([, v]) => v !== null));
    const out = await run(() => createMatter({
      ...form,
      ...(Object.keys(filled).length ? { profile: filled } : {}),
      ...(templateId ? { template_id: templateId, optional_folders: optionalFolders } : {}),
      facts: lines(facts),
      team: team.map((member_id) => ({ member_id, role: "Associate" })),
    }), "Matter opened");
    if (out) onCreated(out.matter_id);
  };

  return (
    <Shell open={open} onClose={onClose} title="New matter" testId="new-matter-dialog"
      description="You lead it unless you name another lead. A client that is new to the firm goes through intake first: Risk checks it for conflicts before work starts.">
      <Field label="Title (required)">{(f) => <input {...f} required className={inputCls} value={form.title} onChange={(e) => set({ title: e.target.value })} placeholder="e.g. Acme — Series B financing" data-testid="new-matter-title" />}</Field>
      <ClientPicker value={form.client_id || null} onChange={(id) => set({ client_id: id ?? "" })} testId="new-matter-client" />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label="Practice area (required)">{(f) => <input {...f} required list="new-matter-practice-list" className={inputCls} value={form.practice_area} onChange={(e) => set({ practice_area: e.target.value })} placeholder="Pick or type" data-testid="new-matter-practice" />}</Field>
        <Field label="Matter type" hint="Sets the starting folders.">{(f) => <input {...f} list="new-matter-type-list" className={inputCls} value={form.matter_type ?? ""} onChange={(e) => set({ matter_type: e.target.value })} placeholder="Pick or type" data-testid="new-matter-type" />}</Field>
      </div>
      {/* The firm's own lists suggest values; typing something else is still allowed. */}
      <datalist id="new-matter-practice-list">{options("practice_area").map((o) => <option key={o.value_key} value={o.label} />)}</datalist>
      <datalist id="new-matter-court-list">{options("court").map((o) => <option key={o.value_key} value={o.label} />)}</datalist>
      <datalist id="new-matter-type-list">{options("matter_type").map((o) => <option key={o.value_key} value={o.label} />)}</datalist>
      <datalist id="new-matter-office-list">{[...new Set((people.data ?? []).map((p) => p.office).filter(Boolean))].map((o) => <option key={o} value={o as string} />)}</datalist>
      <Field label="Who can see it">
        {(f) => (
          <select {...f} className={inputCls} value={form.access_mode} onChange={(e) => set({ access_mode: e.target.value as MatterInput["access_mode"] })} data-testid="new-matter-access">
            <option value="team">The matter team</option>
            <option value="open">Everyone in the firm</option>
            <option value="restricted">Restricted (named people only)</option>
          </select>
        )}
      </Field>
      <TeamChooser people={(people.data ?? []).filter((p) => p.member_id !== me?.member_id)} value={team} onChange={setTeam} />
      {hasRequired && !more && <ProfileForm fields={fields.data ?? []} values={profile} onChange={setProfile} applies={form.matter_type} requiredOnly />}
      <details className="rounded-md border border-border" open={more} onToggle={(e) => setMore((e.target as HTMLDetailsElement).open)}>
        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold text-wine" data-testid="new-matter-more">More details: office, other side, forum, folders, facts</summary>
        <div className="space-y-3 border-t border-border p-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Office">{(f) => <input {...f} list="new-matter-office-list" className={inputCls} value={form.office ?? ""} onChange={(e) => set({ office: e.target.value })} />}</Field>
            <Field label="Opposing party">{(f) => <input {...f} className={inputCls} value={form.opposing_party ?? ""} onChange={(e) => set({ opposing_party: e.target.value })} />}</Field>
            <Field label="Forum or court">{(f) => <input {...f} list="new-matter-court-list" className={inputCls} value={form.court ?? ""} onChange={(e) => set({ court: e.target.value })} />}</Field>
          </div>
          <TemplatePicker matterType={form.matter_type} value={templateId} onChange={setTemplateId} optional={optionalFolders} onOptional={setOptionalFolders} />
          <Field label="Key facts" hint="One per line.">{(f) => <textarea {...f} className={`${inputCls} min-h-20`} value={facts} onChange={(e) => setFacts(e.target.value)} />}</Field>
          {more && <ProfileForm fields={fields.data ?? []} values={profile} onChange={setProfile} applies={form.matter_type} />}
        </div>
      </details>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Create matter"
        disabled={!form.title.trim() || !form.practice_area.trim() || !form.client_id} testId="new-matter-submit" />
    </Shell>
  );
}

// ── resolve: close and reopen ────────────────────────────────────────────────

/** Close a matter with an outcome. Open court dates are shown first and must be marked done here or handled. */
export function CloseMatterDialog({ detail, open, onClose }: { detail: MatterDetail; open: boolean; onClose: () => void }) {
  const m = detail.matter;
  const { identityKey } = useApp();
  const check = useQuery({ queryKey: [identityKey, "close-check", m.matter_id], queryFn: () => getCloseCheck(m.matter_id), enabled: open });
  const { run, busy, error } = useFirmWrite(m.matter_id);
  const [outcome, setOutcome] = useState("");
  const [day, setDay] = useState(todayISO());
  const [markDone, setMarkDone] = useState(false);
  const deadlines = check.data?.deadlines ?? [];
  const mustHandle = deadlines.length > 0 && !markDone;
  const submit = async () => {
    const out = await run(
      () => closeMatter(m.matter_id, { outcome: outcome.trim(), closed_date: day, resolve_deadlines: markDone, row_version: detail.matter.row_version }),
      "Matter closed",
    );
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title={`Close ${m.matter_number || m.matter_code}`} testId="close-matter-dialog"
      description="Closing records the outcome and the date. The matter stays readable and can be reopened.">
      {check.isPending ? (
        <p className="text-muted-foreground">Checking what is still open…</p>
      ) : (
        <>
          {deadlines.length > 0 && (
            <div className="rounded-md border border-warning/60 bg-warning-soft p-3" data-testid="close-open-deadlines">
              <p className="font-medium text-warning-ink">{deadlines.length} court date{deadlines.length === 1 ? " is" : "s are"} still open</p>
              <ul className="mt-1 space-y-0.5 text-xs">
                {deadlines.slice(0, 6).map((d) => (
                  <li key={d.deadline_id}>{d.title} · {d.due_date}{d.confirmed ? "" : " · unconfirmed"}</li>
                ))}
              </ul>
              <label className="mt-2 flex items-center gap-2">
                <input type="checkbox" checked={markDone} onChange={(e) => setMarkDone(e.target.checked)} data-testid="close-mark-done" />
                Mark them done as part of closing
              </label>
            </div>
          )}
          {(check.data?.pending_requests ?? 0) > 0 && (
            <p className="text-xs text-muted-foreground">{check.data!.pending_requests} access request(s) on this matter are still pending.</p>
          )}
          <Field label="Outcome" hint="What happened, in a sentence or two. Required.">
            {(f) => <textarea {...f} className={`${inputCls} min-h-20`} value={outcome} onChange={(e) => setOutcome(e.target.value)} data-testid="close-outcome" />}
          </Field>
          <Field label="Closing date">{(f) => <input {...f} type="date" className={inputCls} value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Close matter"
            disabled={!outcome.trim() || mustHandle} testId="close-matter-submit" />
        </>
      )}
    </Shell>
  );
}

export function ReopenMatterDialog({ detail, open, onClose }: { detail: MatterDetail; open: boolean; onClose: () => void }) {
  const m = detail.matter;
  const { run, busy, error } = useFirmWrite(m.matter_id);
  const [reason, setReason] = useState("");
  const submit = async () => {
    const out = await run(() => reopenMatter(m.matter_id, reason.trim()), "Matter reopened");
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title={`Reopen ${m.matter_number || m.matter_code}`} testId="reopen-matter-dialog"
      description={m.outcome ? `It was closed with the outcome: ${m.outcome}` : undefined}>
      <Field label="Why is it being reopened?" hint="Recorded in the audit trail. Required.">
        {(f) => <textarea {...f} className={`${inputCls} min-h-20`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="reopen-reason" />}
      </Field>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Reopen matter" disabled={!reason.trim()} testId="reopen-matter-submit" />
    </Shell>
  );
}

// ── delete ───────────────────────────────────────────────────────────────────

const HOLDS: Record<string, string> = { documents: "documents", synced_files: "synced files", arguments: "arguments", projects: "projects" };

/** Remove a matter created by mistake. One that holds documents cannot be deleted: it is closed and archived. */
export function DeleteMatterDialog({ detail, open, onClose, onDeleted }: { detail: MatterDetail; open: boolean; onClose: () => void; onDeleted: () => void }) {
  const m = detail.matter;
  const { identityKey } = useApp();
  const { run, busy, error } = useFirmWrite();
  const [reason, setReason] = useState("");
  const check = useQuery({ queryKey: [identityKey, "matter-delete-check", m.matter_id], queryFn: () => deleteCheck(m.matter_id) });
  const holds = Object.entries(check.data?.holds ?? {});
  const submit = async () => {
    const out = await run(() => deleteMatter(m.matter_id, reason.trim()), `Matter ${m.matter_number ?? ""} deleted`.replace("  ", " "));
    if (out) onDeleted();
  };
  return (
    <Shell open={open} onClose={onClose} title={`Delete matter ${m.matter_number ?? m.matter_code}`} testId="delete-matter-dialog"
      description="For a matter created by mistake. Its team, timeline and dates go with it; its number is not used again.">
      {holds.length > 0 ? (
        <p className="rounded-md border border-border bg-secondary/50 px-3 py-2" data-testid="delete-matter-blocked">
          This matter holds {holds.map(([k, n]) => `${n} ${HOLDS[k] ?? k}`).join(", ")}, so it cannot be deleted. Close and archive it instead.
        </p>
      ) : (
        <Field label="Why is it being deleted?" hint="Recorded in the audit trail. Required.">
          {(f) => <textarea {...f} className={`${inputCls} min-h-20`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="delete-matter-reason" />}
        </Field>
      )}
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Delete matter"
        disabled={!reason.trim() || holds.length > 0 || !check.data} testId="delete-matter-submit" />
    </Shell>
  );
}

// ── edit ─────────────────────────────────────────────────────────────────────

export function EditMatterDialog({ detail, open, onClose }: { detail: MatterDetail; open: boolean; onClose: () => void }) {
  const m = detail.matter;
  const { run, busy, error } = useFirmWrite(m.matter_id);
  const [title, setTitle] = useState(m.title);
  const [status, setStatus] = useState(m.status || "Open");
  const [opposing, setOpposing] = useState(m.opposing_party ?? "");
  const [court, setCourt] = useState(m.court ?? "");
  const [outcome, setOutcome] = useState(m.outcome ?? "");
  const [facts, setFacts] = useState(m.facts.join("\n"));
  const [issues, setIssues] = useState(m.legal_issues.join("\n"));
  const submit = async () => {
    const changes: Record<string, unknown> = {};
    if (title !== m.title) changes.title = title;
    if (status !== (m.status || "Open")) changes.status = status;
    if (opposing !== (m.opposing_party ?? "")) changes.opposing_party = opposing;
    if (court !== (m.court ?? "")) changes.court = court;
    if (outcome !== (m.outcome ?? "")) changes.outcome = outcome;
    if (facts !== m.facts.join("\n")) changes.facts = lines(facts);
    if (issues !== m.legal_issues.join("\n")) changes.legal_issues = lines(issues);
    if (!Object.keys(changes).length) return onClose();
    const out = await run(() => updateMatter(m.matter_id, changes, m.row_version), "Matter updated");
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title="Edit matter" testId="edit-matter-dialog">
      <Field label="Title">{(f) => <input {...f} className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="edit-matter-title" />}</Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Status">
          {(f) => (
            <select {...f} className={inputCls} value={status} disabled={status === "Closed"} onChange={(e) => setStatus(e.target.value)} data-testid="edit-matter-status">
              {(status === "Closed" ? ["Closed"] : ["Open", "On hold"]).map((st) => <option key={st}>{st}</option>)}
            </select>
          )}
        </Field>
        <Field label="Opposing party">{(f) => <input {...f} className={inputCls} value={opposing} onChange={(e) => setOpposing(e.target.value)} />}</Field>
        <Field label="Forum or court" className="col-span-2">{(f) => <input {...f} className={inputCls} value={court} onChange={(e) => setCourt(e.target.value)} />}</Field>
      </div>
      {status === "Closed" && <Field label="Outcome">{(f) => <input {...f} className={inputCls} value={outcome} onChange={(e) => setOutcome(e.target.value)} />}</Field>}
      <Field label="Key facts" hint="One per line.">{(f) => <textarea {...f} className={`${inputCls} min-h-24`} value={facts} onChange={(e) => setFacts(e.target.value)} />}</Field>
      <Field label="Legal issues" hint="One per line.">{(f) => <textarea {...f} className={`${inputCls} min-h-16`} value={issues} onChange={(e) => setIssues(e.target.value)} />}</Field>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Save" disabled={!title.trim()} testId="edit-matter-save" />
    </Shell>
  );
}

// ── team ─────────────────────────────────────────────────────────────────────

export function TeamEditor({ matterId, team, canManage }: { matterId: string; team: TeamMember[]; canManage: boolean }) {
  const { run, busy, error } = useFirmWrite(matterId);
  const confirm = useConfirm();
  const [adding, setAdding] = useState("");
  const [role, setRole] = useState<string>("Associate");
  const onTeam = new Set(team.map((t) => t.member_id));
  const currentLead = team.find((t) => t.role_on_matter.toLowerCase() === "lead" && t.active !== false);
  // Handing over the lead: the new lead first, then the old one steps down to counsel (the server always keeps a lead).
  const makeLead = async (t: TeamMember) => {
    const ok = await confirm({
      title: `Make ${t.name} the lead?`,
      description: currentLead ? `${currentLead.name} stays on the matter as counsel.` : undefined,
      confirmLabel: "Make lead",
      destructive: false,
    });
    if (!ok) return;
    await run(async () => {
      await setStaff(matterId, t.member_id, { role: "Lead", started_at: t.started_at || null, ended_at: null });
      if (currentLead) await setStaff(matterId, currentLead.member_id, { role: "Counsel", started_at: currentLead.started_at || null, ended_at: currentLead.ended_at || null });
    }, `${t.name} is now the lead`);
  };
  const remove = async (t: TeamMember) => {
    if (await confirm({ title: `Remove ${t.name} from the team?`, description: "They lose team access to this matter. Their past work stays.", confirmLabel: "Remove" }))
      await run(() => removeStaff(matterId, t.member_id), "Removed from the team");
  };
  const save = (t: TeamMember, patch: Partial<Pick<TeamMember, "role_on_matter" | "started_at" | "ended_at">>) =>
    run(() => setStaff(matterId, t.member_id, {
      role: patch.role_on_matter ?? t.role_on_matter,
      started_at: (patch.started_at !== undefined ? patch.started_at : t.started_at) || null,
      ended_at: (patch.ended_at !== undefined ? patch.ended_at : t.ended_at) || null,
    }), "Team updated");
  return (
    <div className="space-y-3" data-testid="team-editor">
      {/* On a phone the table scrolls sideways inside its frame instead of running off the screen. */}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[34rem] text-sm">
          <thead className="bg-secondary/50 text-left text-xs font-medium text-muted-foreground">
            <tr><th className="px-3 py-2">Person</th><th className="px-3 py-2">Role</th><th className="px-3 py-2">From</th><th className="px-3 py-2">Until</th><th><span className="sr-only">Actions</span></th></tr>
          </thead>
          <tbody>
            {team.map((t) => (
              <tr key={t.member_id} className={t.active === false ? "text-muted-foreground" : ""} data-testid="team-row">
                <td className="px-3 py-2">
                  {t.name}
                  {t.active === false && <span className="ml-2 rounded bg-secondary px-1.5 text-xs">ended</span>}
                </td>
                <td className="px-3 py-2">
                  {canManage ? (
                    <select className="rounded border border-border bg-background px-1 py-0.5" value={t.role_on_matter}
                      onChange={(e) => void save(t, { role_on_matter: e.target.value })} disabled={busy} aria-label={`Role of ${t.name}`}>
                      {ROLES.map((r) => <option key={r}>{r}</option>)}
                    </select>
                  ) : t.role_on_matter}
                </td>
                <td className="px-3 py-2">
                  {canManage ? <input type="date" className="rounded border border-border bg-background px-1" value={t.started_at ?? ""}
                    onChange={(e) => void save(t, { started_at: e.target.value || null })} aria-label={`Start of ${t.name}`} /> : t.started_at ? formatDate(t.started_at) : "—"}
                </td>
                <td className="px-3 py-2">
                  {canManage ? <input type="date" className="rounded border border-border bg-background px-1" value={t.ended_at ?? ""}
                    onChange={async (e) => {
                      const day = e.target.value || null;
                      // Ending someone's time on the matter takes their access away: say so and ask first.
                      if (day && !(await confirm({
                        title: `End ${t.name}'s time on this matter on ${formatDate(day)}?`,
                        description: "From that day they cannot open the matter, unless they have access another way (a team or a grant).",
                        confirmLabel: "End on that day",
                      }))) return;
                      void save(t, { ended_at: day });
                    }} aria-label={`End of ${t.name}`} data-testid="team-ended" /> : t.ended_at ? formatDate(t.ended_at) : "—"}
                </td>
                <td className="px-3 py-2 text-right">
                  {canManage && t.role_on_matter.toLowerCase() !== "lead" && (
                    <span className="inline-flex items-center gap-1">
                      {t.active !== false && (
                        <button type="button" className="rounded px-1.5 py-0.5 text-xs text-wine hover:bg-secondary" disabled={busy}
                          onClick={() => void makeLead(t)} data-testid="team-make-lead">
                          Make lead
                        </button>
                      )}
                      <button type="button" aria-label={`Remove ${t.name}`} className="rounded p-1 hover:bg-secondary" onClick={() => void remove(t)}>
                        <Icon name="close" style={{ fontSize: 16 }} />
                      </button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {canManage && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-72"><PersonPicker value={adding || null} onChange={(id) => setAdding(id ?? "")} exclude={onTeam} label="Add to the team" testId="team-add-person" /></div>
          <select className="rounded-md border border-border bg-card px-2 py-1.5 text-sm" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role">
            {ROLES.filter((r) => r !== "Lead").map((r) => <option key={r}>{r}</option>)}
          </select>
          <Button size="sm" disabled={!adding || busy} data-testid="team-add"
            onClick={() => void run(() => setStaff(matterId, adding, { role, started_at: todayISO() }), "Added to the team").then(() => setAdding(""))}>
            Add
          </Button>
          <span className="text-xs text-muted-foreground">An end date removes team access from the next day.</span>
        </div>
      )}
      {error && <p className="text-sm text-destructive" data-testid="form-error">{error}</p>}
    </div>
  );
}

// ── timeline entries ─────────────────────────────────────────────────────────

export function TimelineEntryDialog({ matterId, entry, open, onClose }: { matterId: string; entry?: TimelineEvent; open: boolean; onClose: () => void }) {
  const { run, busy, error } = useFirmWrite(matterId);
  const [date, setDate] = useState(entry?.date ?? todayISO());
  const [title, setTitle] = useState(entry?.event ?? "");
  const [kind, setKind] = useState(entry?.doc_type?.toLowerCase() ?? "event");
  const [detail, setDetail] = useState(entry?.detail ?? "");
  const submit = async () => {
    const body = { occurred_on: date, title, kind, detail };
    const out = entry?.event_id
      ? await run(() => updateEvent(matterId, entry.event_id!, { ...body, row_version: entry.row_version }), "Timeline updated")
      : await run(() => addEvent(matterId, body), "Added to the timeline");
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title={entry ? "Edit timeline entry" : "Add to the timeline"} testId="timeline-dialog">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Date">{(f) => <input {...f} type="date" className={inputCls} value={date} onChange={(e) => setDate(e.target.value)} data-testid="timeline-date" />}</Field>
        <Field label="Kind">
          {(f) => (
            <select {...f} className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>
              {EVENT_KINDS.map((k) => <option key={k} value={k}>{k[0].toUpperCase() + k.slice(1)}</option>)}
            </select>
          )}
        </Field>
      </div>
      <Field label="What happened">{(f) => <input {...f} className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="timeline-title" />}</Field>
      <Field label="Details" hint="Optional.">{(f) => <textarea {...f} className={`${inputCls} min-h-20`} value={detail} onChange={(e) => setDetail(e.target.value)} />}</Field>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Save" disabled={!title.trim() || !date} testId="timeline-save" />
    </Shell>
  );
}

export function useDeleteTimelineEntry(matterId: string) {
  const { run } = useFirmWrite(matterId);
  return (eventId: string) => run(() => deleteEvent(matterId, eventId), "Removed from the timeline");
}

// ── arguments ────────────────────────────────────────────────────────────────

export function ArgumentDialog({ matterId, arg, open, onClose }: { matterId: string; arg?: MatterArgument; open: boolean; onClose: () => void }) {
  const { run, busy, error } = useFirmWrite(matterId);
  const [issue, setIssue] = useState(arg?.issue ?? "");
  const [position, setPosition] = useState(arg?.position ?? "");
  const [text, setText] = useState(arg?.argument ?? "");
  const [outcome, setOutcome] = useState(arg?.outcome ?? "");
  const submit = async () => {
    const body = { issue, position, argument: text, outcome };
    const out = arg
      ? await run(() => updateArgument(matterId, arg.argument_id, { ...body, row_version: arg.row_version }), "Argument updated")
      : await run(() => addArgument(matterId, body), "Argument recorded");
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title={arg ? "Edit argument" : "Record an argument"} testId="argument-dialog">
      <Field label="Issue">{(f) => <input {...f} className={inputCls} value={issue} onChange={(e) => setIssue(e.target.value)} data-testid="argument-issue" />}</Field>
      <Field label="Whose position" hint="For example: our client, or the opposing party.">{(f) => <input {...f} className={inputCls} value={position} onChange={(e) => setPosition(e.target.value)} />}</Field>
      <Field label="The argument">{(f) => <textarea {...f} className={`${inputCls} min-h-28`} value={text} onChange={(e) => setText(e.target.value)} data-testid="argument-text" />}</Field>
      <Field label="Outcome" hint="If it has been decided.">{(f) => <input {...f} className={inputCls} value={outcome} onChange={(e) => setOutcome(e.target.value)} />}</Field>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Save" disabled={!issue.trim() || !text.trim()} testId="argument-save" />
    </Shell>
  );
}

export function useDeleteArgument(matterId: string) {
  const { run } = useFirmWrite(matterId);
  return (argId: string) => run(() => deleteArgument(matterId, argId), "Argument removed");
}

// ── related matters ──────────────────────────────────────────────────────────

export function LinkMatterDialog({ matterId, open, onClose }: { matterId: string; open: boolean; onClose: () => void }) {
  const { run, busy, error } = useFirmWrite(matterId);
  const [q, setQ] = useState("");
  const [target, setTarget] = useState("");
  const [relation, setRelation] = useState<string>("related");
  const [note, setNote] = useState("");
  const matters = useMatters({ q: q || undefined, limit: 20 });
  const submit = async () => {
    const out = await run(() => linkMatter(matterId, target, relation, note), "Matters linked");
    if (out) onClose();
  };
  return (
    <Shell open={open} onClose={onClose} title="Link a related matter" testId="link-dialog"
      description="You need edit access to both matters: the link shows each to the other's team.">
      <Field label="Find a matter">{(f) => <input {...f} className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} data-testid="link-search" />}</Field>
      <select className={`${inputCls} h-32`} size={6} aria-label="Matters found" value={target} onChange={(e) => setTarget(e.target.value)} data-testid="link-target">
        {(matters.data?.items ?? []).filter((m) => m.matter_id !== matterId).map((m) => (
          <option key={m.matter_id} value={m.matter_id}>{m.matter_number || m.matter_code}, {m.title}</option>
        ))}
      </select>
      <Field label="How they relate">
        {(f) => (
          <select {...f} className={inputCls} value={relation} onChange={(e) => setRelation(e.target.value)}>
            {RELATIONS.map((r) => <option key={r} value={r}>{r.replace(/_/g, " ")}</option>)}
          </select>
        )}
      </Field>
      <Field label="Why" hint="Optional.">{(f) => <input {...f} className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      <Footer busy={busy} error={error} onCancel={onClose} onSubmit={() => void submit()} label="Link" disabled={!target} testId="link-save" />
    </Shell>
  );
}

export function useUnlinkMatter(matterId: string) {
  const { run } = useFirmWrite(matterId);
  return (relatedId: string) => run(() => unlinkMatter(matterId, relatedId), "Link removed");
}
