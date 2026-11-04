import { formatDate } from "@/lib/format";
import { TemplatesSection } from "@/components/admin/TemplatesAdmin";
import { FieldsSection } from "@/components/admin/ProfileFieldsAdmin";
import { useState } from "react";
import { LimitsDialog } from "@/components/people/PersonEditors";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  can,
  createTeam,
  decideRequest,
  deleteTeam,
  setTeamMember,
  setUserRoles,
  useAccessRequests,
  useAdminUsers,
  useFirmRoles,
  useMyAccess,
  useTeams,
  useWalls,
  type AdminUser,
  type FirmRole,
} from "@/api/access";
import { usePeople } from "@/api/resources";
import { createPerson, fetchArchived, firmError, importFile, restoreDocument, type ImportEntity, type ImportReport } from "@/api/firm";
import { downloadFile } from "@/api/client";
import { DataTable } from "@/components/common/DataTable";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { EmptyState, PageHeader, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Field } from "@/components/common/Field";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { ListsSection, SettingsSection } from "@/components/admin/FirmConfig";
import { RolesSection, PROGRAM_ROLES } from "@/components/admin/RolesAdmin";
import { HandoverMatters } from "@/components/admin/HandoverMatters";
import { RecordsSection } from "@/components/admin/RecordsAdmin";
import { AuditSection } from "@/components/admin/AuditAdmin";
import { ArchiveImportSection } from "@/components/admin/ArchiveImport";
import { BulkAccess, ClientWalls, ScreenRemovals } from "@/components/admin/WallsAdmin";
import { OpposingWalls } from "@/components/admin/OpposingWalls";
import { KeysSection, SignInSection } from "@/components/admin/SignInAdmin";
import { AgentsSection } from "@/components/admin/AgentsAdmin";
import { OrganizationSection, TeamRolesPicker } from "@/components/admin/OrganizationAdmin";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { sendPasswordLink, useOrganization } from "@/api/auth";
import { PracticeSync, Webhooks } from "@/components/admin/IntegrationsAdmin";
import { ConnectorsAdmin } from "@/components/admin/ConnectorsAdmin";
import { IfFeature } from "@/components/common/IfFeature";

type Section = "agents" | "users" | "roles" | "records" | "audit" | "teams" | "walls" | "requests" | "settings" | "lists" | "fields" | "templates" | "import" | "archive" | "integrations" | "signin" | "keys" | "organization";

type Group = "Organization" | "People" | "Security" | "Governance" | "Configuration" | "Data" | "Integrations";

const SECTIONS: { key: Section; label: string; group: Group; hint: string; permission: string[] }[] = [
  { key: "organization", label: "Organization", group: "Organization", hint: "The firm's name, how its people sign in, its directory, and what the service operator manages.", permission: ["settings.manage", "auth.manage", "users.manage"] },
  { key: "users", label: "Users & roles", group: "People", hint: "Who works here, what each person may do, and who is switched off.", permission: ["users.manage", "roles.manage", "walls.manage"] },
  { key: "roles", label: "Roles", group: "People", hint: "What each role allows across the firm. A role never opens a matter by itself.", permission: ["roles.manage", "users.manage"] },
  { key: "teams", label: "Teams", group: "People", hint: "Groups of people that can be given access together.", permission: ["teams.manage"] },
  { key: "signin", label: "Sign-in", group: "Security", hint: "Single sign-on, passwords and authenticator codes, and helping someone who is locked out.", permission: ["auth.manage"] },
  { key: "agents", label: "AI agents", group: "Security", hint: "The firm's AI agents: what each may propose, and switching one off at once.", permission: ["agents.manage"] },
  { key: "keys", label: "Keys", group: "Security", hint: "Every key for a program or tool, and service accounts for the directory and the practice system.", permission: ["apikeys.manage"] },
  { key: "walls", label: "Ethical walls", group: "Security", hint: "Client walls, opposing-team walls, hand-overs and access changes across many matters.", permission: ["walls.manage", "audit.read", "roles.manage"] },
  { key: "requests", label: "Access requests", group: "Security", hint: "People asking to see a matter they are not on.", permission: ["access_requests.decide", "walls.manage"] },
  { key: "records", label: "Records", group: "Governance", hint: "Retention by matter type, legal holds, and disposal approved by a second person.", permission: ["records.manage"] },
  { key: "audit", label: "Audit", group: "Governance", hint: "Everything people did and were refused, chained so a changed entry shows.", permission: ["audit.read"] },
  { key: "settings", label: "Firm rules", group: "Configuration", hint: "Firm-wide rules: numbering, conflict checks, closed matters, uploads.", permission: ["settings.manage"] },
  { key: "lists", label: "Lists", group: "Configuration", hint: "Pick-lists: document classes, statuses, matter types, courts.", permission: ["settings.manage"] },
  { key: "fields", label: "Fields", group: "Configuration", hint: "Profile fields the firm adds to clients, matters and documents.", permission: ["settings.manage"] },
  { key: "templates", label: "Matter templates", group: "Configuration", hint: "Matter templates: the folder tree and defaults a new matter starts with.", permission: ["settings.manage"] },
  { key: "import", label: "Import", group: "Data", hint: "Bring in clients, matters and people from a spreadsheet, and a document archive by folder.", permission: ["users.manage", "clients.create", "matters.create", "settings.manage"] },
  { key: "archive", label: "Trash", group: "Data", hint: "Documents moved to trash, and putting them back.", permission: ["users.manage"] },
  { key: "integrations", label: "Integrations", group: "Integrations", hint: "Webhooks to other systems, the practice-system link, and tool servers the Assistant may use.", permission: ["integrations.manage"] },
];
const GROUPS: Group[] = ["Organization", "People", "Security", "Governance", "Configuration", "Data", "Integrations"];

/** Firm administration, grouped by what it is for. The open section is kept in the address (``?section=walls``). */
export function AdminPage() {
  const me = useMyAccess();
  const visible = SECTIONS.filter((s) => s.permission.some((p) => can(me.data, p)));
  const [params, setParams] = useSearchParams();
  const asked = params.get("section") as Section | null;
  const active = visible.find((s) => s.key === asked)?.key ?? visible[0]?.key ?? null;
  // A link to a section this person's roles do not include: say so instead of quietly showing another one.
  const refused = asked && !visible.some((s) => s.key === asked) ? SECTIONS.find((s) => s.key === asked)?.label ?? null : null;
  const current = SECTIONS.find((s) => s.key === active);
  const open = (key: Section) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.set("section", key);
      return next;
    });

  if (me.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!visible.length || !active) {
    return <EmptyState icon="lock" title="Administration is for firm administrators and Risk & compliance"
      description="Your roles do not include it. Your own settings — profile, sign-in, keys — are under Settings."
      action={<div className="flex flex-wrap gap-2"><Button asChild><Link to="/settings">Open Settings</Link></Button><Button asChild variant="outline"><Link to="/">Home</Link></Button></div>} />;
  }
  return (
    <div className="space-y-8" data-testid="admin-page">
      <PageHeader compact title="Administration" subtitle="People, roles, teams, firm settings and who can see which matters. Every change is audited." />
      {refused && (
        <p className="rounded-md border border-border bg-secondary/50 px-3 py-2 text-sm" data-testid="admin-section-refused">
          “{refused}” is not part of your roles, so it is not shown. Here is what you can manage.
        </p>
      )}
      <div className="grid gap-8 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <nav aria-label="Administration" className="lg:sticky lg:top-4 lg:self-start">
          {/* On a phone or tablet the sections are one labelled choice, not a row that scrolls out of sight. */}
          <label className="block lg:hidden">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Section ({visible.length})</span>
            <select value={active} onChange={(e) => open(e.target.value as Section)} data-testid="admin-section-select"
              className="h-11 w-full rounded-md border border-border bg-card px-3 text-sm">
              {GROUPS.map((g) => {
                const items = visible.filter((x) => x.group === g);
                return items.length ? (
                  <optgroup key={g} label={g}>
                    {items.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                  </optgroup>
                ) : null;
              })}
            </select>
          </label>
          <div
            className="hidden lg:block lg:space-y-5"
            onKeyDown={(e) => {
              if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
              const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-admin-tab]"));
              const at = tabs.indexOf(document.activeElement as HTMLElement);
              if (at < 0) return;
              e.preventDefault();
              tabs[(at + (e.key === "ArrowDown" ? 1 : tabs.length - 1)) % tabs.length]?.focus();
            }}
          >
            {GROUPS.map((g) => {
              const items = visible.filter((s) => s.group === g);
              if (!items.length) return null;
              return (
                <div key={g} className="shrink-0">
                  <div className="meta-label mb-1.5 px-2 text-xs">{g}</div>
                  <ul className="flex gap-1 lg:block lg:space-y-0.5">
                    {items.map((s) => (
                      <li key={s.key}>
                        <button
                          type="button"
                          onClick={() => open(s.key)}
                          aria-current={active === s.key ? "page" : undefined}
                          data-testid={`admin-tab-${s.key}`}
                          data-admin-tab
                          tabIndex={active === s.key ? 0 : -1}
                          className={cn(
                            "w-full whitespace-nowrap rounded-md px-2 py-1.5 text-left text-sm transition-colors",
                            active === s.key ? "bg-wine-soft font-medium text-wine" : "text-muted-foreground hover:bg-secondary hover:text-foreground",
                          )}
                        >
                          {s.label}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </nav>
        <div className="min-w-0 space-y-8">
          {current && (
            <header className="border-b border-border pb-4" data-testid="admin-section-header">
              <h2 className="font-display text-2xl text-ink">{current.label}</h2>
              <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{current.hint}</p>
            </header>
          )}
      {active === "users" && can(me.data, "users.manage") && <OnboardPerson />}
      {active === "users" && <UsersSection canEdit={can(me.data, "roles.manage")} />}
      {active === "roles" && <RolesSection canEdit={can(me.data, "roles.manage")} />}
      {active === "teams" && <TeamsSection />}
      {active === "walls" && <ScreenRemovals />}
      {active === "walls" && can(me.data, "walls.manage") && <ClientWalls />}
      {active === "walls" && can(me.data, "walls.manage") && <OpposingWalls />}
      {active === "walls" && can(me.data, "walls.manage") && <HandoverMatters />}
      {active === "walls" && can(me.data, "walls.manage") && <BulkAccess />}
      {active === "organization" && <OrganizationSection />}
      {active === "signin" && <SignInSection />}
      {active === "keys" && <KeysSection />}
      {active === "agents" && <AgentsSection />}
      {active === "walls" && <WallsSection />}
      {active === "requests" && <RequestsSection />}
      {active === "integrations" && <Webhooks />}
      {active === "integrations" && <PracticeSync />}
      {active === "integrations" && <IfFeature feature="assistant"><ConnectorsAdmin /></IfFeature>}
      {active === "records" && <RecordsSection />}
      {active === "audit" && <AuditSection />}
      {active === "settings" && <SettingsSection />}
      {active === "lists" && <ListsSection />}
      {active === "fields" && <FieldsSection />}
      {active === "templates" && <TemplatesSection />}
      {active === "import" && <ImportSection />}
      {active === "import" && can(me.data, "settings.manage") && <ArchiveImportSection />}
      {active === "archive" && <ArchiveSection />}
        </div>
      </div>
    </div>
  );
}

function useRun() {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      if (done) toast(done);
      return true;
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change was not saved");
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, run };
}

/** Onboard someone: profile and firm roles (their sign-in key is issued separately). */
function OnboardPerson() {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const roles = useFirmRoles();
  const { busy, run } = useRun();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [title, setTitle] = useState("Associate");
  const [office, setOffice] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("fee_earner");
  const [sendLink, setSendLink] = useState(true);
  const [link, setLink] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const org = useOrganization(open);
  const passwordsOn = !!org.data?.sign_in.password;
  if (!open) {
    return (
      <div className="space-y-3">
        {link && (
          <OneTimeSecret title="Set-password link" value={link} onDone={() => setLink(null)}
            note="This server cannot send email, so pass the link to them yourself. It works once, for 7 days." />
        )}
        <Button size="sm" onClick={() => setOpen(true)} data-testid="admin-onboard">
          Add a person
        </Button>
      </div>
    );
  }
  const submit = async () => {
    setError(null);
    const ok = await run(async () => {
      try {
        const made = await createPerson({ name, role: title, office: office || undefined, email: email || undefined, roles: [role] });
        if (passwordsOn && sendLink && email) {
          // A link to set their first password (emailed; shown here only when this server cannot send mail).
          const sent = await sendPasswordLink(made.member_id);
          if (sent.link) setLink(sent.link);
        }
      } catch (err) {
        setError(firmError(err));
        throw err;
      }
      await queryClient.invalidateQueries({ queryKey: [identityKey, "admin-users"] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "people"] });
    }, `${name} added`);
    if (ok) {
      setOpen(false);
      setName("");
      setEmail("");
    }
  };
  return (
    <section className="space-y-2 rounded-lg border border-border bg-card p-4" data-testid="admin-onboard-form">
      <SectionLabel>Add a person</SectionLabel>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Full name">{(f) => <Input {...f} value={name} onChange={(e) => setName(e.target.value)} data-testid="onboard-name" />}</Field>
        <Field label="Title" hint="For example: Associate.">{(f) => <Input {...f} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <Field label="Office">{(f) => <Input {...f} value={office} onChange={(e) => setOffice(e.target.value)} />}</Field>
        <Field label="Email">{(f) => <Input {...f} type="email" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        <Field label="Firm role">
          {(f) => (
            <select {...f} className="w-full rounded-md border border-border bg-background px-2 py-2 text-sm" value={role} onChange={(e) => setRole(e.target.value)}>
              {(roles.data ?? []).filter((r) => !PROGRAM_ROLES.has(r.role_key)).map((r) => <option key={r.role_key} value={r.role_key}>{r.name}</option>)}
            </select>
          )}
        </Field>
      </div>
      {passwordsOn && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={sendLink} onChange={(e) => setSendLink(e.target.checked)} disabled={!email} data-testid="onboard-send-link" />
          Send them a link to set their password{email ? "" : " (needs an email)"}
        </label>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      <div className="flex gap-2">
        <Button size="sm" disabled={busy || !name.trim()} onClick={() => void submit()} data-testid="onboard-save">Add</Button>
        <Button size="sm" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </section>
  );
}

function UsersSection({ canEdit }: { canEdit: boolean }) {
  const [limitsFor, setLimitsFor] = useState<AdminUser | null>(null);
  const users = useAdminUsers();
  const roles = useFirmRoles();
  const [q, setQ] = useState("");
  if (users.isPending || roles.isPending) return <TableSkeleton />;
  if (users.isError) return <EmptyState icon="lock" title="You cannot view firm users" />;
  const list = (users.data ?? []).filter((u) => !q || `${u.name} ${u.role} ${u.office ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <SectionLabel>{list.length} people</SectionLabel>
        <Input className="w-64" placeholder="Filter people" aria-label="Filter people" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <DataTable
        testId="admin-users"
        rows={list}
        getRowKey={(u) => u.member_id}
        empty={<EmptyState title="No people match" />}
        columns={[
          {
            key: "person",
            header: "Person",
            render: (u) => (
              <div>
                <Link to={`/people/${u.member_id}`} className="hover:text-wine">{u.name}</Link>{u.active === false && <span className="ml-2 rounded bg-secondary px-1.5 text-xs text-muted-foreground" data-testid="user-deactivated">Deactivated</span>}
                <div className="text-xs text-muted-foreground">{u.role} · {u.matter_count} {u.matter_count === 1 ? "matter" : "matters"}</div>
              </div>
            ),
          },
          { key: "office", secondary: true, header: "Office", render: (u) => <span className="text-muted-foreground">{u.office ?? "—"}</span> },
          { key: "teams", secondary: true, header: "Teams", render: (u) => <span className="text-xs text-muted-foreground">{u.teams.join(", ") || "—"}</span> },
          { key: "roles", header: "Firm roles", render: (u) => <RoleChips user={u} roles={(roles.data ?? []).filter((r) => !PROGRAM_ROLES.has(r.role_key))} canEdit={canEdit} /> },
          ...(canEdit ? [{ key: "limits", secondary: true, header: "Limits", render: (u: AdminUser) => (
            <Button size="sm" variant="ghost" onClick={() => setLimitsFor(u)} data-testid={`user-limits-${u.member_id}`}>Limits…</Button>) }] : []),
        ]}
      />
      {limitsFor && <LimitsDialog person={limitsFor as unknown as import("@/api/types").Person} onClose={() => setLimitsFor(null)} />}
    </section>
  );
}

function RoleChips({ user, roles, canEdit }: { user: AdminUser; roles: FirmRole[]; canEdit: boolean }) {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const { busy, run } = useRun();
  const confirm = useConfirm();
  const toggle = async (role: FirmRole) => {
    const on = user.roles.includes(role.role_key);
    const next = on ? user.roles.filter((r) => r !== role.role_key) : [...user.roles, role.role_key];
    // A role changes what a person may do anywhere in the firm, so say so before it happens.
    const ok = await confirm({
      title: on ? `Take the “${role.name}” role away from ${user.name}?` : `Give ${user.name} the “${role.name}” role?`,
      description: `${role.description ? `${role.description} ` : ""}${on ? "They lose what it allows" : "They gain what it allows"} straight away, in every part of the firm. It is recorded in the audit trail.`,
      confirmLabel: on ? "Take it away" : "Give the role",
      destructive: on,
    });
    if (!ok) return;
    void run(() => setUserRoles(user.member_id, next), `${user.name}: ${on ? "no longer" : "now"} “${role.name}”`).then(() =>
      queryClient.invalidateQueries({ queryKey: [identityKey, "admin-users"] }),
    );
  };
  const [changing, setChanging] = useState(false);
  const held = roles.filter((r) => user.roles.includes(r.role_key));
  // Most of the time this column is read: the roles a person holds, as words. Changing them is a deliberate step.
  if (!canEdit || !changing) {
    return (
      <div className="flex flex-wrap items-center gap-1" data-testid={`roles-of-${user.member_id}`}>
        {held.length ? held.map((r) => (
          <span key={r.role_key} title={r.description} className="rounded-full bg-secondary px-2 py-0.5 text-xs text-foreground">{r.name}</span>
        )) : <span className="text-xs text-muted-foreground">No roles</span>}
        {canEdit && (
          <button type="button" onClick={() => setChanging(true)} className="ml-1 rounded px-1.5 py-0.5 text-xs font-semibold text-wine hover:bg-secondary"
            data-testid={`roles-change-${user.member_id}`} aria-label={`Change ${user.name}'s roles`}>
            Change…
          </button>
        )}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-1">
      {roles.map((r) => {
        const on = user.roles.includes(r.role_key);
        return (
          <button
            key={r.role_key}
            type="button"
            title={r.description}
            aria-pressed={on}
            disabled={!canEdit || busy}
            onClick={() => void toggle(r)}
            data-testid={`role-${user.member_id}-${r.role_key}`}
            className={cn(
              "rounded-full border px-2 py-0.5 text-xs",
              on ? "border-wine bg-wine-soft text-wine" : "border-border text-muted-foreground",
              canEdit && "hover:border-wine/50",
            )}
          >
            {r.name}
          </button>
        );
      })}
      <button type="button" onClick={() => setChanging(false)} className="ml-1 rounded px-1.5 py-0.5 text-xs font-semibold text-wine hover:bg-secondary">Done</button>
    </div>
  );
}

function TeamsSection() {
  const teams = useTeams();
  const roles = useFirmRoles();
  const myAccess = useMyAccess();
  const canGiveRoles = can(myAccess.data, "roles.manage");
  const people = usePeople();
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const { busy, run } = useRun();
  const confirm = useConfirm();
  const [name, setName] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: [identityKey, "admin-teams"] });

  if (teams.isPending) return <TableSkeleton />;
  return (
    <section className="space-y-6">
      <div className="flex items-end gap-2">
        <Input className="w-72" placeholder="New team name (e.g. Delhi energy disputes)" value={name} onChange={(e) => setName(e.target.value)} />
        <Button
          disabled={busy || name.trim().length < 2}
          data-testid="team-create"
          onClick={() => void run(() => createTeam({ name: name.trim(), kind: "custom" }), "Team created").then((ok) => { if (ok) { setName(""); void refresh(); } })}
        >
          Create team
        </Button>
      </div>
      <div className="grid gap-4 md:grid-cols-2" data-testid="admin-teams">
        {(teams.data ?? []).map((t) => (
          <div key={t.team_id} className="rounded-lg border border-border bg-card p-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-semibold text-ink">{t.name}</div>
                <div className="text-xs text-muted-foreground">
                  {t.kind} · {t.member_count} members
                  {t.external_group_id && <span className="ml-2 rounded bg-secondary px-1.5" data-testid="team-from-directory">From directory</span>}
                </div>
              </div>
              {t.kind === "custom" && (
                <Button size="sm" variant="ghost" disabled={busy} onClick={async () => {
                  if (await confirm({ title: `Delete the team “${t.name}”?`, description: "Members keep their access through other teams and roles.", confirmLabel: "Delete team" }))
                    void run(() => deleteTeam(t.team_id), "Team deleted").then(refresh);
                }}>
                  Delete
                </Button>
              )}
            </div>
            {canGiveRoles && (
              <div className="mt-3">
                <TeamRolesPicker teamId={t.team_id} roles={(roles.data ?? []).filter((r) => !PROGRAM_ROLES.has(r.role_key))} current={t.granted_roles ?? []} fromDirectory={!!t.external_group_id} />
              </div>
            )}
            <ul className="mt-3 flex flex-wrap gap-1.5">
              {t.members.map((m) => (
                <li key={m.member_id} className="flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-xs">
                  {m.name}
                  <button type="button" aria-label={`Remove ${m.name}`} className="text-muted-foreground hover:text-wine" disabled={busy}
                    onClick={() => void run(() => setTeamMember(t.team_id, m.member_id, false)).then(refresh)}>
                    ×
                  </button>
                </li>
              ))}
            </ul>
            <select
              className="mt-3 h-8 w-full rounded-md border border-input bg-transparent px-2 text-xs"
              value=""
              disabled={busy}
              aria-label={`Add to ${t.name}`}
              onChange={(e) => e.target.value && void run(() => setTeamMember(t.team_id, e.target.value, true)).then(refresh)}
            >
              <option value="">Add a person…</option>
              {(people.data ?? []).filter((p) => !t.members.some((m) => m.member_id === p.member_id)).map((p) => (
                <option key={p.member_id} value={p.member_id}>{p.name} · {p.role}</option>
              ))}
            </select>
          </div>
        ))}
      </div>
    </section>
  );
}

function WallsSection() {
  const walls = useWalls();
  if (walls.isPending) return <TableSkeleton />;
  if (walls.isError) return <EmptyState icon="lock" title="You cannot view ethical walls" />;
  if (!walls.data?.length) return <EmptyState icon="shield" title="No restricted or team-only matters, and no screens" />;
  return (
    <table className="w-full text-sm" data-testid="admin-walls">
      <thead className="text-left text-xs text-muted-foreground">
        <tr>
          <th className="py-2 pr-4">Matter</th>
          <th className="hidden pr-4 md:table-cell">Client</th>
          <th className="pr-4">Who can open it</th>
          <th className="hidden pl-4 text-right sm:table-cell">People</th>
          <th className="hidden pl-4 text-right sm:table-cell">Screened</th>
          <th className="hidden pl-4 text-right sm:table-cell">Requests</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {walls.data.map((w) => (
          <tr key={w.matter_id}>
            <td className="py-2">
              <Link to={`/matters/${w.matter_id}`} className="hover:text-wine">{w.title}</Link>
              <div className="text-xs text-muted-foreground md:hidden">{w.client_name}</div>
            </td>
            <td className="hidden text-muted-foreground md:table-cell">{w.client_name}</td>
            <td>
              <span className="text-sm">{w.mode === "restricted" ? "Named people only" : w.mode === "team" ? "The team" : "Everyone in the firm"}</span>
              {w.hide_existence && <span className="block text-xs text-muted-foreground">Others cannot see it exists</span>}
              <span className="block text-xs text-muted-foreground sm:hidden">
                {[w.mode === "open" ? null : `${w.allowed} people`, w.screened ? `${w.screened} screened` : null, w.pending_requests ? `${w.pending_requests} asking` : null].filter(Boolean).join(" · ")}
              </span>
            </td>
            <td className="hidden pl-4 text-right tabular-nums sm:table-cell">{w.mode === "open" ? "All" : w.allowed}</td>
            <td className="hidden pl-4 text-right tabular-nums sm:table-cell">{w.screened}</td>
            <td className="hidden pl-4 text-right tabular-nums sm:table-cell">{w.pending_requests}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RequestsSection() {
  const requests = useAccessRequests("to_decide");
  const confirm = useConfirm();
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  const { busy, run } = useRun();
  if (requests.isPending) return <TableSkeleton />;
  if (!requests.data?.length) return <EmptyState icon="inbox" title="No pending access requests" />;
  const decide = async (r: { request_id: string; requester_name?: string | null; matter_title?: string | null; level: string }, approve: boolean) => {
    const who = r.requester_name ?? "this person";
    const ok = await confirm({
      title: approve ? `Let ${who} ${r.level === "edit" ? "edit" : "read"} ${r.matter_title ?? "this matter"}?` : `Decline ${who}'s request?`,
      description: approve ? "They can open the matter straight away. The decision is recorded with your name." : "They are told the request was declined. The decision is recorded with your name.",
      confirmLabel: approve ? "Approve" : "Decline",
      destructive: !approve,
    });
    if (!ok) return;
    await run(() => decideRequest(r.request_id, { approve }), approve ? `${who} can now open ${r.matter_title ?? "the matter"}` : `${who}'s request declined`);
    await queryClient.invalidateQueries({ queryKey: [identityKey, "access-requests"] });
  };
  return (
    <ul className="divide-y divide-border rounded-lg border border-border" data-testid="admin-requests">
      {requests.data.map((r) => (
        <li key={r.request_id} className="flex flex-wrap items-center justify-between gap-3 p-3">
          <div>
            <div className="text-sm font-medium">{r.requester_name} → <Link to={`/matters/${r.matter_id}`} className="hover:text-wine">{r.matter_title}</Link></div>
            <div className="text-xs text-muted-foreground">
              {r.level === "edit" ? "Wants to edit" : "Wants to read"}{r.created_at ? ` · asked ${formatDate(r.created_at)}` : ""}
            </div>
            {r.reason && <p className="mt-1 text-sm">“{r.reason}”</p>}
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide(r, true)}>Approve…</Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide(r, false)}>Decline…</Button>
          </div>
        </li>
      ))}
    </ul>
  );
}

const IMPORTS: { key: ImportEntity; label: string; hint: string; permission: string }[] = [
  { key: "clients", label: "Clients", hint: "Each new client name is checked for conflicts first. Names with possible conflicts are left for the conflict queue.", permission: "clients.create" },
  { key: "people", label: "People", hint: "Name is required. Roles are separated by semicolons, for example fee_earner; knowledge_manager.", permission: "users.manage" },
  { key: "matters", label: "Matters", hint: "The client must already exist and be active. The lead is found by email; if left empty, you lead the matter.", permission: "matters.create" },
];

/** Bring clients, people or matters in from a CSV file: check it first, then import what passes. */
function ImportSection() {
  const me = useMyAccess();
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const allowed = IMPORTS.filter((i) => can(me.data, i.permission));
  const [entity, setEntity] = useState<ImportEntity | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const current = allowed.find((i) => i.key === (entity ?? allowed[0]?.key));
  if (!current) return <EmptyState icon="lock" title="You cannot import data" />;

  const pick = (key: ImportEntity) => { setEntity(key); setFile(null); setReport(null); setError(null); };
  const go = async (dry: boolean) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const out = await importFile(current.key, file, dry);
      setReport(out);
      if (!dry) {
        toast(`${out.created} ${out.created === 1 ? "row" : "rows"} imported`);
        queryClient.invalidateQueries();
      }
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const applied = report !== null && report.created > 0;
  const pending = report !== null && !applied;

  return (
    <section className="space-y-5" data-testid="admin-import">
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="What to import">
        {allowed.map((i) => (
          <Button key={i.key} size="sm" variant={i.key === current.key ? "default" : "outline"} role="tab" aria-selected={i.key === current.key}
            onClick={() => pick(i.key)} data-testid={`import-entity-${i.key}`}>{i.label}</Button>
        ))}
      </div>
      <p className="max-w-[65ch] text-sm text-muted-foreground">{current.hint}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" size="sm" onClick={() => downloadFile(`/api/imports/${current.key}/template`, `${current.key}-template.csv`)} data-testid="import-template">
          Download the template
        </Button>
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" data-testid="import-file"
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); setReport(null); setError(null); }}
          className="text-sm file:mr-3 file:rounded-md file:border file:border-border file:bg-card file:px-3 file:py-1.5 file:text-sm" />
        <Button size="sm" disabled={!file || busy} onClick={() => go(true)} data-testid="import-check">Check the file</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive" data-testid="import-error">{error}</p>}
      {report && (
        <div className="space-y-3" data-testid="import-report">
          <p className="text-sm" aria-live="polite">
            {applied
              ? <>{report.created} imported. {report.errors + report.review} not imported.</>
              : <>{report.total} rows: <strong>{report.ok}</strong> can be imported{report.review > 0 && <>, {report.review} need conflict review</>}{report.errors > 0 && <>, {report.errors} have problems</>}. Nothing is saved yet.</>}
          </p>
          {pending && report.ok > 0 && (
            <Button size="sm" disabled={busy} onClick={() => go(false)} data-testid="import-apply">
              Import {report.ok} {report.ok === 1 ? "row" : "rows"}
            </Button>
          )}
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-muted-foreground"><tr><th className="px-3 py-2">Row</th><th className="px-3 py-2">Name</th><th className="px-3 py-2">Result</th></tr></thead>
              <tbody>
                {report.rows.map((r) => (
                  <tr key={r.row} className="border-t border-border" data-testid={`import-row-${r.status}`}>
                    <td className="px-3 py-2 tabular-nums">{r.row}</td>
                    <td className="px-3 py-2">{r.label}</td>
                    <td className={cn("px-3 py-2", r.status === "error" ? "text-destructive" : r.status === "review" ? "text-warning-ink" : "text-success-ink")}>
                      {r.status === "ok" ? "Ready" : r.status === "created" ? "Imported" : r.message}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}

/** Archived documents: hidden everywhere until an administrator restores them. */
function ArchiveSection() {
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const archived = useQuery({ queryKey: ["archived-documents"], queryFn: fetchArchived });
  if (archived.isPending) return <TableSkeleton />;
  const items = archived.data ?? [];
  if (!items.length) return <EmptyState icon="archive" title="Trash is empty" />;
  const restore = async (id: string) => {
    try {
      await restoreDocument(id);
      toast("Document restored");
      queryClient.invalidateQueries();
    } catch (err) {
      toast(firmError(err));
    }
  };
  return (
    <ul className="divide-y divide-border rounded-md border border-border" data-testid="admin-archive">
      {items.map((d) => (
        <li key={d.document_id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium">{d.title}</div>
            <div className="text-xs text-muted-foreground">
              {d.matter_title} · archived {d.archived_by_name ? `by ${d.archived_by_name}` : ""}{d.archive_reason ? `: ${d.archive_reason}` : ""}
            </div>
          </div>
          <Button size="sm" variant="outline" onClick={() => restore(d.document_id)} data-testid="archive-restore">Restore</Button>
        </li>
      ))}
    </ul>
  );
}
