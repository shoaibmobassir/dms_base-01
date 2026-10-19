import { formatDate } from "@/lib/format";
import { useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  clearAuthenticator,
  endAllSessions,
  saveOrganizationProfile,
  sendPasswordLink,
  setTeamRoles,
  useOrganization,
  usePersonSignIn,
} from "@/api/auth";
import { can, useMyAccess } from "@/api/access";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { EmptyState, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";

const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "never");

function Fact({ label, children, testId }: { label: string; children: React.ReactNode; testId?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-border py-2 text-sm last:border-0" data-testid={testId}>
      <span className="shrink-0 whitespace-nowrap text-muted-foreground">{label}</span>
      <span className="text-right text-ink">{children}</span>
    </div>
  );
}

/** Admin → Organization: who the firm is, how its people sign in, the directory, and what only the operator changes. */
export function OrganizationSection() {
  const org = useOrganization();
  const access = useMyAccess();
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [descriptor, setDescriptor] = useState("");
  const [office, setOffice] = useState("");
  const [busy, setBusy] = useState(false);
  const canEdit = can(access.data, "settings.manage");

  useEffect(() => {
    if (!org.data) return;
    setName(org.data.profile.name ?? org.data.firm.name);
    setDescriptor(org.data.profile.descriptor ?? "");
    setOffice(org.data.profile.office ?? "");
  }, [org.data]);

  if (org.isPending) return <TableSkeleton />;
  if (org.isError || !org.data) return <EmptyState icon="lock" title="You cannot view the organization" />;
  const o = org.data;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await saveOrganizationProfile({ name: name.trim(), descriptor: descriptor.trim() || null, office: office.trim() || null });
      toast("Saved");
      await queryClient.invalidateQueries({ queryKey: [identityKey] });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Not saved");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-10 lg:grid-cols-2" data-testid="admin-organization">
      <section className="space-y-3">
        <SectionLabel>The firm</SectionLabel>
        <form onSubmit={save} className="space-y-2" data-testid="organization-profile">
          <label className="block space-y-1 text-sm"><span className="font-medium">Firm name</span>
            <Input value={name} onChange={(e) => setName(e.target.value)} disabled={!canEdit} /></label>
          <label className="block space-y-1 text-sm"><span className="font-medium">What the firm does</span>
            <Input placeholder="e.g. International disputes and regulatory work" value={descriptor} onChange={(e) => setDescriptor(e.target.value)} disabled={!canEdit} /></label>
          <label className="block space-y-1 text-sm"><span className="font-medium">Main office</span>
            <Input value={office} onChange={(e) => setOffice(e.target.value)} disabled={!canEdit} /></label>
          {canEdit && <Button type="submit" size="sm" disabled={busy || name.trim().length < 2}>Save</Button>}
        </form>
        <div className="rounded-lg border border-border bg-card px-4 py-1">
          <Fact label="Short name (in addresses)">{o.firm.slug}</Fact>
          <Fact label="Sign-in domains" testId="organization-domains">{o.domains.length ? o.domains.join(", ") : "none yet"}</Fact>
          <Fact label="Status">{o.firm.status}</Fact>
        </div>
        <p className="text-xs text-muted-foreground">
          The short name, sign-in domains and status are set by whoever runs this Precentis service (they confirm a firm owns a domain before
          adding it).
        </p>
      </section>

      <section className="space-y-3">
        <SectionLabel>Sign-in and people</SectionLabel>
        <div className="rounded-lg border border-border bg-card px-4 py-1">
          <Fact label="Single sign-on" testId="organization-sso">
            {o.sign_in.sso ? `${o.sign_in.sso_is_firms_own ? "Your provider" : "The service's provider"} · ${o.sign_in.sso_issuer}` : "Not set up"}
          </Fact>
          <Fact label="Email and password">{o.sign_in.password ? (o.sign_in.require_code ? "On, with an authenticator code" : "On, without a code") : "Off"}</Fact>
          <Fact label="Signed out after">{o.sign_in.idle_minutes} minutes idle</Fact>
          <Fact label="Directory provisioning">
            {o.directory.connected ? `Connected · last used ${when(o.directory.last_used_at)}` : "Not connected"}
          </Fact>
          <Fact label="Directory address (SCIM)"><code className="font-mono text-xs">{o.directory.scim_url}</code></Fact>
        </div>
        <div className="grid grid-cols-3 gap-2 text-center" data-testid="organization-counts">
          {(
            [
              ["People", `${o.counts.active} of ${o.counts.people} active`],
              ["Signed in today", String(o.counts.signed_in_24h)],
              ["Keys in use", o.counts.service_accounts ? `${o.counts.live_keys}, ${o.counts.service_accounts} for programs` : String(o.counts.live_keys)],
            ] as const
          ).map(([label, value]) => (
            <div key={label} className="rounded-lg border border-border bg-card px-2 py-3">
              <div className="font-display text-xl text-ink">{value}</div>
              <div className="text-xs text-muted-foreground">{label}</div>
            </div>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">Change how people sign in under Sign-in; keys and the directory account under Keys.</p>
      </section>
    </div>
  );
}

/** On a person's page, for administrators: how they sign in, and the help an administrator can give. */
export function PersonSignInCard({ memberId }: { memberId: string }) {
  const s = usePersonSignIn(memberId);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [link, setLink] = useState<string | null>(null);
  if (s.isPending) return <TableSkeleton rows={3} />;
  if (s.isError || !s.data) return null;
  const p = s.data;
  const refresh = () => queryClient.invalidateQueries({ queryKey: [identityKey, "person-sign-in", memberId] });
  const act = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      toast(done);
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Not done");
    }
  };
  const locked = p.password.locked_until && new Date(p.password.locked_until) > new Date();
  return (
    <section className="max-w-2xl space-y-3" data-testid="person-sign-in">
      <SectionLabel>Sign-in</SectionLabel>
      <div className="rounded-lg border border-border bg-card px-4 py-1">
        <Fact label="Password">
          {p.password.set ? `Set ${when(p.password.set_at)}${locked ? " · locked for a few minutes" : ""}` : p.pending_link ? `Link sent, open until ${when(p.pending_link.expires_at)}` : "None"}
        </Fact>
        <Fact label="Authenticator">{p.authenticator.set_up ? `Set up ${when(p.authenticator.since)} · ${p.authenticator.recovery_codes_left} recovery codes left` : "Not set up"}</Fact>
        <Fact label="Single sign-on">{p.sso.length ? p.sso.map((i) => `${new URL(i.issuer).host} (linked ${formatDate(i.linked_at)})`).join(", ") : "Not linked yet"}</Fact>
        <Fact label="Last sign-in">{when(p.sessions.last_sign_in)}</Fact>
        <Fact label="Signed in now">{p.sessions.live} session{p.sessions.live === 1 ? "" : "s"}{p.sessions.addin ? ` (${p.sessions.addin} in Office)` : ""}</Fact>
        <Fact label="Keys">{p.keys.live}</Fact>
      </div>
      {link && <OneTimeSecret title={`Password link for ${p.name}`} value={link} onDone={() => setLink(null)}
        note="This server cannot send email, so pass the link on yourself. It works once, for 7 days." />}
      {p.active && !p.is_service && (
        <div className="flex flex-wrap gap-2">
          {!p.password.set && p.email && (
            <Button size="sm" variant="outline" onClick={() => void act(async () => {
              const r = await sendPasswordLink(memberId);
              if (r.link) setLink(r.link);
            }, "Password link sent")}>Send password link</Button>
          )}
          {p.authenticator.set_up && (
            <Button size="sm" variant="outline" onClick={async () => {
              if (await confirm({ title: `Clear ${p.name}'s authenticator?`, description: "They set up a new one at their next sign-in, and are signed out now.", confirmLabel: "Clear" }))
                void act(() => clearAuthenticator(memberId), "Authenticator cleared");
            }}>Reset authenticator</Button>
          )}
          {p.sessions.live > 0 && (
            <Button size="sm" variant="outline" onClick={async () => {
              if (await confirm({ title: `Sign ${p.name} out everywhere?`, confirmLabel: "Sign out", destructive: true }))
                void act(() => endAllSessions(memberId), "Signed out everywhere");
            }}>Sign out everywhere</Button>
          )}
        </div>
      )}
    </section>
  );
}

/** Teams: which firm roles membership gives (directory groups arrive as teams). */
export function TeamRolesPicker({ teamId, roles, current, fromDirectory }: { teamId: string; roles: { role_key: string; name: string }[]; current: string[]; fromDirectory: boolean }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState<string[]>(current);
  const [busy, setBusy] = useState(false);
  useEffect(() => setChosen(current), [current]);
  const toggle = async (role: string) => {
    const next = chosen.includes(role) ? chosen.filter((r) => r !== role) : [...chosen, role];
    setBusy(true);
    try {
      await setTeamRoles(teamId, next);
      setChosen(next);
      await queryClient.invalidateQueries({ queryKey: [identityKey] });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Not saved");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-1" data-testid={`team-roles-${teamId}`}>
      <div className="text-xs text-muted-foreground">
        {fromDirectory ? "From the firm's directory. " : ""}Membership gives these roles:
      </div>
      <div className="flex flex-wrap gap-1">
        {roles.filter((r) => r.role_key !== "firm_admin").map((r) => {
          const on = chosen.includes(r.role_key);
          return (
            <button key={r.role_key} type="button" disabled={busy} aria-pressed={on} onClick={() => void toggle(r.role_key)}
              className={cn("rounded-full border px-2 py-0.5 text-xs", on ? "border-wine bg-wine-soft text-wine" : "border-border text-muted-foreground hover:border-wine/50")}>
              {r.name}
            </button>
          );
        })}
      </div>
    </div>
  );
}
