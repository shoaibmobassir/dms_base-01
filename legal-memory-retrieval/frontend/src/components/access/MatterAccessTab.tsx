import { MatterAgents } from "@/components/admin/AgentsAdmin";
import { IfFeature } from "@/components/common/IfFeature";
import { formatDate, formatDateTime } from "@/lib/format";
import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { StepDialog } from "@/components/common/StepDialog";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addGrant,
  addScreen,
  decideRequest,
  listOwnAccessDocs,
  resetDocumentAccess,
  setViewOnly,
  removeGrant,
  setMatterMode,
  useMatterAccess,
  useTeams,
  type AccessLevel,
  type AccessMode,
} from "@/api/access";
import { usePeople } from "@/api/resources";
import { liftMatterScreen } from "@/api/walls";
import { AccessReport } from "@/components/access/AccessReport";
import { MatterShareLinks } from "@/components/documents/Sharing";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { EmptyState, Icon, SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

const MODES: { mode: AccessMode; title: string; body: string; icon: string }[] = [
  { mode: "open", title: "Firm-open", body: "Every lawyer in the firm can find and read this matter.", icon: "public" },
  { mode: "team", title: "Team", body: "The matter team plus people and teams granted access.", icon: "groups" },
  { mode: "restricted", title: "Restricted (wall)", body: "Only people and teams granted below. Staffing alone does not pass the wall.", icon: "lock" },
];

const LEVEL_LABEL: Record<AccessLevel, string> = { read: "Read", edit: "Edit", manage: "Manage" };
const selectCls =
  "h-9 rounded-md border border-input bg-transparent px-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

/** Who can see this matter, and the controls to change it (matter managers, risk & compliance). */
export function MatterAccessTab({ matterId }: { matterId: string }) {
  const access = useMatterAccess(matterId);
  const people = usePeople();
  const teams = useTeams();
  const { identityKey, toast } = useApp();
  const askReason = useAskReason();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [changing, setChanging] = useState(false);
  const [granting, setGranting] = useState(false);
  const [screening, setScreening] = useState(false);
  const confirm = useConfirm();

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: [identityKey, "matter-access", matterId] }),
      queryClient.invalidateQueries({ queryKey: [identityKey, "matter", matterId] }),
    ]);

  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await refresh();
      if (done) toast(done);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change was not saved");
    } finally {
      setBusy(false);
    }
  };

  if (access.isPending) return <p className="text-sm text-muted-foreground">Loading access…</p>;
  if (access.isError || !access.data) {
    return <EmptyState icon="lock" title="Access settings are available to this matter's managers" />;
  }
  const a = access.data;
  const current = MODES.find((m) => m.mode === a.mode) ?? MODES[1];

  return (
    <div className="space-y-10" data-testid="matter-access">
      <section>
        <SectionLabel>Who can see this matter</SectionLabel>
        {/* Read first: what is true now. Changing it is a separate, deliberate act in steps (plan 29). */}
        <div className="flex flex-wrap items-start justify-between gap-4 rounded-lg border border-border bg-card p-4" data-testid="access-current">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-sm font-semibold text-ink" data-testid="access-current-mode">
              <Icon name={current.icon} style={{ fontSize: 18 }} className="text-wine" />
              {current.title}
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{current.body}</p>
            <ul className="mt-2 space-y-0.5 text-xs text-muted-foreground">
              {a.mode !== "open" && <li>{a.hide_existence ? "Its existence is hidden from people outside it." : "People outside it can see that it exists and ask for access."}</li>}
              <li>{a.readers_view_only ? "People who can only read it cannot download its documents." : "People who can read it can download its documents."}</li>
            </ul>
          </div>
          <Button variant="outline" disabled={busy} onClick={() => setChanging(true)} data-testid="access-change">
            <Icon name="edit" style={{ fontSize: 16 }} /> Change who can see this matter…
          </Button>
        </div>
        <ModeDialog open={changing} onClose={() => setChanging(false)} access={a} teamSize={a.team.length}
          onSave={async (mode, hide, viewOnly) => {
            await setMatterMode(matterId, { mode, hide_existence: mode === "open" ? false : hide, row_version: a.row_version });
            if (viewOnly !== !!a.readers_view_only) await setViewOnly(matterId, viewOnly);
            await refresh();
            toast(`Saved: ${MODES.find((m) => m.mode === mode)!.title.toLowerCase()}`);
          }} />
        <OwnAccessDocuments matterId={matterId} busy={busy} run={run} />
        {a.compiled && (
          <p className="mt-3 text-xs text-muted-foreground" data-testid="access-summary">
            {a.mode === "open" ? "All lawyers" : `${a.compiled.allowed} people`} can open it
            {a.compiled.denied ? ` · ${a.compiled.denied} screened` : ""}{a.updated_by_name ? ` · last changed by ${a.updated_by_name}` : ""}
          </p>
        )}
      </section>

      <IfFeature feature="agent_protocol"><MatterAgents matterId={matterId} /></IfFeature>

      {a.pending_requests.length > 0 && (
        <section>
          <SectionLabel>Access requests ({a.pending_requests.length})</SectionLabel>
          <ul className="divide-y divide-border rounded-lg border border-border" data-testid="access-requests">
            {a.pending_requests.map((r) => (
              <li key={r.request_id} className="flex flex-wrap items-center justify-between gap-3 p-3">
                <div>
                  <div className="text-sm font-medium">
                    {r.requester_name} wants to {r.level === "edit" ? "edit" : "read"}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {[r.created_at ? `Asked ${formatDate(r.created_at)}` : null, r.reason ? `“${r.reason}”` : null].filter(Boolean).join(" · ")}
                  </div>
                  {r.already_has && <div className="mt-1 text-xs text-muted-foreground" data-testid="request-already-has">They already have this access another way; approving changes nothing, so you can close it.</div>}
                </div>
                <div className="flex gap-2">
                  {r.already_has ? (
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(() => decideRequest(r.request_id, { approve: true, note: "Already had this access" }), `${r.requester_name}'s request closed`)}>
                      Close the request
                    </Button>
                  ) : (
                    <>
                      <Button size="sm" variant="outline" disabled={busy} onClick={async () => {
                        if (!(await confirm({ title: `Let ${r.requester_name} ${r.level === "edit" ? "edit" : "read"} this matter?`, description: "They will be able to open it and everything in it. This is recorded.", confirmLabel: "Approve" }))) return;
                        void run(() => decideRequest(r.request_id, { approve: true }), `${r.requester_name} can now ${r.level === "edit" ? "edit" : "read"} this matter`);
                      }}>
                        Approve
                      </Button>
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(() => decideRequest(r.request_id, { approve: false }), `${r.requester_name}'s request declined`)}>
                        Decline
                      </Button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <SectionLabel>Matter team</SectionLabel>
        <p className="mb-2 text-xs text-muted-foreground">
          {a.mode === "restricted"
            ? "In a restricted matter the team needs grants below to pass the wall."
            : "The team can open this matter while it is firm-open or team-only."}
        </p>
        <ul className="flex flex-wrap gap-2">
          {a.team.map((t) => (
            <li key={t.member_id} className="rounded-md border border-border px-2.5 py-1 text-xs">
              {t.name} <span className="text-muted-foreground">· {t.role_on_matter ?? t.role}</span>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <SectionLabel>Granted access</SectionLabel>
        {a.grants.length === 0 ? (
          <p className="text-sm text-muted-foreground">No individual or team grants.</p>
        ) : (
          <table className="w-full text-sm" data-testid="access-grants">
            <thead className="text-left text-xs text-muted-foreground">
              <tr>
                <th className="py-2">Person or team</th>
                <th>Level</th>
                <th>Reason</th>
                <th>Expires</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {a.grants.map((g) => (
                <tr key={g.grant_id}>
                  <td className="py-2">
                    {g.principal_name ?? g.principal_id}
                    {g.principal_type === "team" && <span className="text-xs text-muted-foreground"> · team of {g.team_size}</span>}
                  </td>
                  <td>{LEVEL_LABEL[g.level]}</td>
                  <td className="max-w-xs truncate text-muted-foreground">{g.reason || "—"}</td>
                  <td className="text-muted-foreground">{g.expires_at ? new Date(g.expires_at).toLocaleDateString() : "—"}</td>
                  <td className="text-right">
                    <Button size="sm" variant="ghost" disabled={busy} onClick={async () => {
                      if (!(await confirm({ title: `Take access away from ${g.principal_name ?? g.principal_id}?`, description: "They lose the access this grant gave them. Access they have another way (the team, a firm-open matter) is not affected.", confirmLabel: "Take access away", destructive: true }))) return;
                      void run(() => removeGrant(matterId, g.grant_id), "Access removed");
                    }}>
                      Remove…
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="mt-3">
          <Button variant="outline" size="sm" disabled={busy} onClick={() => setGranting(true)} data-testid="grant-open">
            <Icon name="person_add" style={{ fontSize: 16 }} /> Give access…
          </Button>
        </div>
        <GrantDialog open={granting} onClose={() => setGranting(false)}
          people={(people.data ?? []).map((p) => ({ id: p.member_id, label: `${p.name} · ${p.role}` }))}
          teams={(teams.data ?? []).map((t) => ({ id: t.team_id, label: `${t.name} (${t.member_count})` }))}
          onGrant={async (body) => { await addGrant(matterId, body); await refresh(); toast("Access given"); }} />
      </section>

      {a.can_manage_screens && (
        <section>
          <SectionLabel>Screens (ethical wall exclusions)</SectionLabel>
          <p className="mb-2 text-xs text-muted-foreground">
            A screened person cannot see this matter anywhere — search, Ask the Firm, the Assistant, calendar or counts — even when it is firm-open.
          </p>
          {a.screens.length > 0 && (
            <ul className="mb-3 divide-y divide-border rounded-lg border border-border" data-testid="access-screens">
              {a.screens.map((s) => (
                <li key={s.member_id} className="flex items-center justify-between gap-3 p-3 text-sm">
                  <span>
                    {s.name} <span className="text-xs text-muted-foreground">· {s.reason}</span>
                  </span>
                  {s.via_client ? (
                    <span className="text-xs text-muted-foreground" data-testid="access-screen-via-client">From a client wall (lifted in Admin)</span>
                  ) : (a.pending_removals ?? []).some((p) => p.member_id === s.member_id) ? (
                    <span className="text-xs text-muted-foreground" data-testid="access-screen-pending">Waiting for a second person to lift it</span>
                  ) : (
                    <Button size="sm" variant="ghost" disabled={busy} data-testid="access-screen-lift" onClick={async () => {
                      // Two people: the one who asks says why; another approves in Admin. Otherwise still confirm.
                      const why = a.two_person_removal
                        ? await askReason({ title: `Ask for the screen on ${s.name} to be lifted?`, description: "A second person must approve. The reason is recorded.", confirmLabel: "Ask to lift", destructive: false })
                        : "";
                      if (a.two_person_removal && !why) return;
                      if (!a.two_person_removal && !(await confirm({ title: `Lift the screen on ${s.name}?`, description: "They will be able to see this matter again if they are otherwise allowed to.", confirmLabel: "Lift the screen" }))) return;
                      void run(async () => {
                        const out = await liftMatterScreen(matterId, s.member_id, (why ?? "").trim());
                        toast(out.lifted ? "Screen lifted" : "Asked: a second person must approve before the screen is lifted");
                      });
                    }}>
                      Lift…
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <Button variant="outline" size="sm" disabled={busy} onClick={() => setScreening(true)} data-testid="screen-open">
            <Icon name="shield_person" style={{ fontSize: 16 }} /> Screen someone…
          </Button>
          <ScreenDialog open={screening} onClose={() => setScreening(false)}
            people={(people.data ?? []).map((p) => ({ id: p.member_id, label: `${p.name} · ${p.role}` }))}
            onScreen={async (body) => { await addScreen(matterId, body); await refresh(); toast("Person screened"); }} />
        </section>
      )}

      <MatterShareLinks matterId={matterId} canEdit />

      <AccessReport matterId={matterId} />

      {a.history.length > 0 && (
        <section>
          <SectionLabel>Change history</SectionLabel>
          <ul className="space-y-1 text-xs text-muted-foreground" data-testid="access-history">
            {a.history.slice(0, 15).map((h, i) => (
              <li key={i}>
                {formatDateTime(h.occurred_at)} · {h.member_name ?? (h.member_id ? "Someone" : "The system")} · {ACCESS_ACTION[h.action] ?? h.action.replace("access.", "").replace(/_/g, " ")}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

type Option = { id: string; label: string };

const selectBox = selectCls + " w-full";

/** Choose who can see the matter: pick, set the options, then read what it means before it is saved. */
function ModeDialog({ open, onClose, access, teamSize, onSave }: {
  open: boolean; onClose: () => void; access: { mode: AccessMode; hide_existence: boolean; readers_view_only?: boolean }; teamSize: number;
  onSave: (mode: AccessMode, hide: boolean, viewOnly: boolean) => Promise<void>;
}) {
  const [mode, setMode] = useState<AccessMode>(access.mode);
  const [hide, setHide] = useState(access.hide_existence);
  const [viewOnly, setViewOnly] = useState(!!access.readers_view_only);
  useEffect(() => { if (open) { setMode(access.mode); setHide(access.hide_existence); setViewOnly(!!access.readers_view_only); } }, [open, access]);
  const to = MODES.find((m) => m.mode === mode)!;
  const from = MODES.find((m) => m.mode === access.mode)!;
  const changed = mode !== access.mode || (mode !== "open" && hide !== access.hide_existence) || viewOnly !== !!access.readers_view_only;
  const consequence: Record<AccessMode, string> = {
    open: "Every lawyer in the firm will be able to find and read this matter.",
    team: "Only the matter team, and people or teams given access, will be able to open it.",
    restricted: `Only people and teams given access will be able to open it. The ${teamSize} on the team will need access given to them too.`,
  };
  return (
    <StepDialog open={open} onClose={onClose} title="Who can see this matter" confirmLabel={changed ? `Save: ${to.title}` : "Nothing to change"}
      destructive={mode === "open" && access.mode !== "open"} testId="access-mode-dialog"
      onConfirm={async () => { if (changed) await onSave(mode, hide, viewOnly); }}
      steps={[
        { name: "Who", question: "Choose who may open this matter.", ready: true, body: (
          <div className="grid gap-2" role="radiogroup" aria-label="Who can see this matter">
            {MODES.map((m) => (
              <button key={m.mode} type="button" role="radio" aria-checked={mode === m.mode} onClick={() => setMode(m.mode)} data-testid={`access-mode-${m.mode}`}
                className={cn("rounded-lg border p-3 text-left transition-colors", mode === m.mode ? "border-wine bg-wine-soft/40" : "border-border hover:border-wine/40")}>
                <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                  <Icon name={m.icon} style={{ fontSize: 18 }} className={mode === m.mode ? "text-wine" : "text-muted-foreground"} /> {m.title}
                  {m.mode === access.mode && <span className="rounded bg-secondary px-1.5 text-xs font-normal text-muted-foreground">now</span>}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{m.body}</p>
              </button>
            ))}
          </div>
        ) },
        { name: "Options", question: "Set what else follows from that.", ready: true, body: (
          <div className="space-y-4 text-sm">
            {mode !== "open" ? (
              <label className="flex items-start gap-3">
                <Switch checked={hide} onCheckedChange={setHide} data-testid="access-hide-existence" />
                <span>Hide that this matter exists from people outside it (no search results, counts or “request access”).</span>
              </label>
            ) : <p className="text-muted-foreground">A firm-open matter cannot be hidden: everyone can already find it.</p>}
            <label className="flex items-start gap-3">
              <Switch checked={viewOnly} onCheckedChange={setViewOnly} data-testid="access-view-only" />
              <span>View only: people who can read but not edit this matter cannot download its documents.</span>
            </label>
          </div>
        ) },
        { name: "Review", question: "Check what this will do, then save.", ready: changed, body: (
          <div className="space-y-3 text-sm" data-testid="access-review">
            {changed ? (
              <>
                <p><span className="text-muted-foreground">Now:</span> <span className="font-medium">{from.title}</span> <span className="text-muted-foreground">→ After:</span> <span className="font-medium">{to.title}</span></p>
                <ul className="list-disc space-y-1 pl-5">
                  <li>{consequence[mode]}</li>
                  {mode !== "open" && hide !== access.hide_existence && <li>{hide ? "People outside it will no longer see that it exists." : "People outside it will see that it exists and can ask for access."}</li>}
                  {viewOnly !== !!access.readers_view_only && <li>{viewOnly ? "People who can only read it can no longer download from it." : "People who can only read it can download again."}</li>}
                </ul>
                <p className="text-xs text-muted-foreground">The change is recorded in this matter's history with your name.</p>
              </>
            ) : <p className="text-muted-foreground">You have not changed anything. Go back to choose, or cancel.</p>}
          </div>
        ) },
      ]} />
  );
}

/** Give a person or team access: who, how much and until when, then why — and a last look before it is given. */
function GrantDialog({ open, onClose, people, teams, onGrant }: {
  open: boolean; onClose: () => void; people: Option[]; teams: Option[];
  onGrant: (body: { principal_type: "member" | "team"; principal_id: string; level: AccessLevel; reason: string; expires_at: string | null }) => Promise<void>;
}) {
  const [type, setType] = useState<"member" | "team">("member");
  const [id, setId] = useState("");
  const [level, setLevel] = useState<AccessLevel>("read");
  const [expires, setExpires] = useState("");
  const [reason, setReason] = useState("");
  useEffect(() => { if (open) { setType("member"); setId(""); setLevel("read"); setExpires(""); setReason(""); } }, [open]);
  const options = type === "member" ? people : teams;
  const who = options.find((o) => o.id === id)?.label ?? "";
  const meaning: Record<AccessLevel, string> = {
    read: "read the matter and its documents",
    edit: "read and change the matter's documents",
    manage: "do everything, including changing the team and who can see the matter",
  };
  return (
    <StepDialog open={open} onClose={onClose} title="Give access" confirmLabel="Give access" testId="grant-dialog"
      onConfirm={() => onGrant({ principal_type: type, principal_id: id, level, reason: reason.trim(), expires_at: expires || null })}
      steps={[
        { name: "Who", question: "Choose the person or team.", ready: !!id, body: (
          <div className="space-y-3">
            <select className={selectBox} value={type} onChange={(e) => { setType(e.target.value as "member" | "team"); setId(""); }} aria-label="Give access to">
              <option value="member">A person</option>
              <option value="team">A team</option>
            </select>
            <select className={selectBox} value={id} onChange={(e) => setId(e.target.value)} aria-label="Who" data-testid="grant-principal">
              <option value="">Choose…</option>
              {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          </div>
        ) },
        { name: "How much", question: "Choose how much they may do, and until when.", ready: true, body: (
          <div className="space-y-3 text-sm">
            <div className="grid gap-2" role="radiogroup" aria-label="Level">
              {(["read", "edit", "manage"] as AccessLevel[]).map((l) => (
                <label key={l} className={cn("flex cursor-pointer items-start gap-2 rounded-md border p-2.5", level === l ? "border-wine bg-wine-soft/40" : "border-border")}>
                  <input type="radio" name="grant-level" checked={level === l} onChange={() => setLevel(l)} className="mt-1 accent-[var(--wine)]" />
                  <span><span className="font-medium">{LEVEL_LABEL[l]}</span> <span className="text-muted-foreground">— {meaning[l]}</span></span>
                </label>
              ))}
            </div>
            <label className="block">
              <span className="mb-1 block text-muted-foreground">Until (leave empty for no end date)</span>
              <Input type="date" value={expires} min={new Date().toISOString().slice(0, 10)} onChange={(e) => setExpires(e.target.value)} aria-label="Expires" className="w-48" />
            </label>
          </div>
        ) },
        { name: "Why", question: "Say why, then review. The reason is kept with the grant.", ready: reason.trim().length >= 3, body: (
          <div className="space-y-3 text-sm">
            <label className="block">
              <span className="mb-1 block text-muted-foreground">Reason</span>
              <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. covering for the lead while on leave" aria-label="Reason" />
            </label>
            <p data-testid="grant-review" className="rounded-md bg-secondary/60 px-3 py-2">
              <span className="font-medium">{who}</span> will be able to {meaning[level]}{expires ? `, until ${formatDate(expires)}` : ", with no end date"}.
            </p>
          </div>
        ) },
      ]} />
  );
}

/** Screen someone from the matter: an ethical-wall exclusion needs a reason, and a last look. */
function ScreenDialog({ open, onClose, people, onScreen }: {
  open: boolean; onClose: () => void; people: Option[]; onScreen: (body: { member_id: string; reason: string }) => Promise<void>;
}) {
  const [id, setId] = useState("");
  const [reason, setReason] = useState("");
  useEffect(() => { if (open) { setId(""); setReason(""); } }, [open]);
  const who = people.find((o) => o.id === id)?.label ?? "";
  return (
    <StepDialog open={open} onClose={onClose} title="Screen someone from this matter" confirmLabel="Screen them" destructive testId="screen-dialog"
      onConfirm={() => onScreen({ member_id: id, reason: reason.trim() })}
      steps={[
        { name: "Who", question: "Choose the person to keep out.", ready: !!id, body: (
          <select className={selectBox} value={id} onChange={(e) => setId(e.target.value)} aria-label="Person to screen" data-testid="screen-member">
            <option value="">Choose a person…</option>
            {people.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        ) },
        { name: "Why", question: "Give the reason, then review. A screen is an ethical-wall decision and is recorded.", ready: reason.trim().length >= 3, body: (
          <div className="space-y-3 text-sm">
            <label className="block">
              <span className="mb-1 block text-muted-foreground">Reason (required)</span>
              <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. acted for the counterparty" aria-label="Reason" />
            </label>
            <p data-testid="screen-review" className="rounded-md bg-secondary/60 px-3 py-2">
              <span className="font-medium">{who}</span> will not be able to see this matter anywhere (search, Ask the Firm, the Assistant, calendar or counts), even if it is firm-open.
            </p>
          </div>
        ) },
      ]} />
  );
}

/** Documents with their own access (restricted or private), and one step to put the restricted ones back on the matter's. */
function OwnAccessDocuments({ matterId, busy, run }: { matterId: string; busy: boolean; run: (fn: () => Promise<unknown>, done?: string) => Promise<void> }) {
  const { identityKey } = useApp();
  const askReason = useAskReason();
  const docs = useQuery({ queryKey: [identityKey, "matter-access", matterId, "own-access-docs"], queryFn: () => listOwnAccessDocs(matterId), enabled: Boolean(identityKey) });
  const items = docs.data ?? [];
  if (!items.length) return null;
  const restricted = items.filter((d) => d.visibility === "restricted").length;
  const reset = async () => {
    const why = await askReason({ title: `Put ${restricted} restricted ${restricted === 1 ? "document" : "documents"} back on the matter's access?`, description: "The reason is recorded.", confirmLabel: "Put back", destructive: false });
    if (why) void run(() => resetDocumentAccess(matterId, why).then(() => docs.refetch()), "Documents now follow the matter's access");
  };
  return (
    <div className="mt-4 rounded-md border border-border px-3 py-2 text-sm" data-testid="access-own-docs">
      <span>
        {items.length} {items.length === 1 ? "document has" : "documents have"} their own access
        {items.length - restricted > 0 ? ` (${items.length - restricted} private to their owner)` : ""}.
      </span>
      {restricted > 0 && (
        <Button size="sm" variant="outline" className="ml-3 h-7" disabled={busy} onClick={reset} data-testid="access-reset-docs">
          Apply the matter's access to {restricted}
        </Button>
      )}
    </div>
  );
}

/** Access history in words, not audit codes. */
const ACCESS_ACTION: Record<string, string> = {
  "access.mode": "changed who can open the matter", "access.grant": "gave access", "access.revoke": "took access away",
  "access.screen": "screened someone", "access.unscreen": "lifted a screen", "access.request": "asked for access",
  "access.request.decide": "decided an access request", "access.request_withdrawn": "withdrew an access request", "access.view_only": "changed downloads for readers",
  "access.bulk": "changed access across several matters", "access.client_screen": "put up a client wall",
  "access.documents_reset": "reset private documents to the matter's access", "access.handover": "handed the matter over",
  "access.report": "downloaded the access report",
};
