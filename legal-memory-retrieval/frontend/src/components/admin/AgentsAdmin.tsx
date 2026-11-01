import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  KIND_LABEL, connectAgent, createOAuthClient, grantOAuthClient, registerAgent, revokeOAuthClient, setIdpApps, setRedirects, setMatterAgentPolicy, updateAgent,
  useAgents, useMatterAgentPolicy, useOAuthClients, withdrawOAuthGrant, type Agent, type OAuthClient,
} from "@/api/agents";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { Field, fieldControl } from "@/components/common/Field";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
import { useSurface } from "@/api/surface";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

const KINDS: { kind: string; risk: string }[] = [
  { kind: "matter.note", risk: "Low risk: can be approved several at a time." },
  { kind: "matter.timeline_event", risk: "Low risk: can be approved several at a time." },
  { kind: "matter.deadline", risk: "High risk: approved one at a time by a lawyer, then confirmed by a second lawyer." },
  { kind: "document.draft", risk: "High risk: approved one at a time by a lawyer. Filed as a new draft; never replaces a document." },
];
const STATUS = { active: "Active", suspended: "Switched off", retired: "Retired" } as const;

function useRefresh() {
  const { identityKey } = useApp();
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: [identityKey, "agents"] });
}

/** Admin → AI agents (plan 34): the firm's register. Registering and changing an agent are done in steps, with a review. */
export function AgentsSection() {
  const agents = useAgents();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Agent | null>(null);
  return (
    <section className="space-y-4" data-testid="agents-admin">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-2xl text-sm text-muted-foreground">
          An agent reads only what the person it acts for may read, and changes nothing by itself: what it proposes waits under Approvals until a
          person decides. Switch one off here and every key it holds stops at once.
        </p>
        <Button onClick={() => setAdding(true)} data-testid="agents-register">Register an agent…</Button>
      </div>
      {agents.isPending ? <TableSkeleton /> : agents.isError ? <EmptyState icon="error" title="Agents could not be loaded" description={firmError(agents.error)} />
        : agents.data.length === 0 ? <EmptyState icon="smart_toy" title="No agents registered" description="Register an agent before anyone can connect it." />
        : (
          <ul className="divide-y divide-border rounded-lg border border-border bg-card">
            {agents.data.map((a) => <AgentRow key={a.agent_id} a={a} onEdit={() => setEditing(a)} />)}
          </ul>
        )}
      {adding && <AgentDialog onClose={() => setAdding(false)} />}
      {editing && <AgentDialog agent={editing} onClose={() => setEditing(null)} />}
    </section>
  );
}

function AgentRow({ a, onEdit }: { a: Agent; onEdit: () => void }) {
  const { toast } = useApp();
  const [limits, setLimits] = useState(false);
  const [clients, setClients] = useState(false);
  const oauthOn = useSurface().agent_oauth;
  const confirm = useConfirm();
  const askReason = useAskReason();
  const refresh = useRefresh();
  const act = async (changes: Record<string, unknown>, done: string) => {
    try {
      await updateAgent(a, changes);
      toast(done);
    } catch (err) {
      toast(firmError(err));
    }
    await refresh();
  };
  const suspend = async () => {
    const reason = await askReason({ title: `Switch off ${a.name}?`, description: "Every key it holds stops at once. What it proposed stays waiting, and cannot be approved until it is switched back on.", confirmLabel: "Switch off", destructive: true });
    if (reason) await act({ status: "suspended", reason }, `${a.name} is switched off`);
  };
  const resume = async () => {
    if (await confirm({ title: `Switch ${a.name} back on?`, description: "Its keys work again, and what it proposed can be approved.", confirmLabel: "Switch on" })) await act({ status: "active" }, `${a.name} is on again`);
  };
  const retire = async () => {
    const reason = await askReason({ title: `Retire ${a.name}?`, description: "This cannot be undone. Its keys are revoked and what it proposed is withdrawn. Register a new agent to replace it.", confirmLabel: "Retire", destructive: true });
    if (reason) await act({ status: "retired", reason }, `${a.name} is retired`);
  };
  return (
    <li className="flex flex-wrap items-start gap-3 px-4 py-3" data-testid={`agent-${a.agent_id}`}>
      <div className="min-w-[16rem] flex-1 basis-80">
        <div className="flex items-center gap-2 text-sm font-medium">{a.name}
          <span className={cn("rounded-full px-2 py-0.5 text-xs", a.status === "active" ? "bg-secondary" : "bg-destructive/10 text-destructive")}>{STATUS[a.status]}</span>
        </div>
        {a.description && <p className="text-sm text-muted-foreground">{a.description}</p>}
        <p className="mt-1 text-xs text-muted-foreground">
          May propose: {a.allowed_actions.map((k) => KIND_LABEL[k] ?? k).join(", ") || "nothing"} · {a.matter_ids ? `${a.matter_ids.length} matters only` : "any matter its person may change"} · registered {formatDate(a.created_at)}
          {a.status_reason ? ` · ${a.status_reason}` : ""}
        </p>
        {a.daily_proposals !== undefined && (
          <p className="text-xs text-muted-foreground" data-testid="agent-limits">
            Each day (UTC): up to {a.daily_proposals} proposals, {a.daily_proposals_per_person} for any one person, {a.daily_calls?.toLocaleString()} requests.
          </p>
        )}
      </div>
      {a.status !== "retired" && (
        <div className="flex flex-wrap gap-2">
          {a.status === "active" && <Button size="sm" variant="outline" onClick={onEdit}>Change what it may propose…</Button>}
          <Button size="sm" variant="outline" onClick={() => setLimits(true)} data-testid="agent-limits-edit">Daily limits…</Button>
          {oauthOn && (
            <Button size="sm" variant="ghost" onClick={() => setClients((v) => !v)} aria-expanded={clients} data-testid="agent-oauth-toggle">
              {clients ? "Hide sign-in clients" : "Sign-in clients"}
            </Button>
          )}
          {a.status === "active" ? <Button size="sm" variant="outline" onClick={() => void suspend()} data-testid="agent-suspend">Switch off…</Button>
            : <Button size="sm" variant="outline" onClick={() => void resume()}>Switch on…</Button>}
          <Button size="sm" variant="ghost" onClick={() => void retire()}>Retire…</Button>
        </div>
      )}
      {clients && <div className="w-full"><OAuthClients agent={a} /></div>}
      {limits && <LimitsDialog agent={a} onClose={() => setLimits(false)} />}
    </li>
  );
}

const LIMITS = [
  { key: "daily_proposals", label: "Proposals a day", min: 1, max: 5000, hint: "Across everyone the agent acts for." },
  { key: "daily_proposals_per_person", label: "Proposals a day for one person", min: 1, max: 5000, hint: "So one person's runaway script cannot use up the agent for the firm." },
  { key: "daily_calls", label: "Requests a day", min: 100, max: 100000, hint: "Every read and proposal counts. Past the limit it is refused until midnight UTC." },
] as const;

/** How much an agent may do in a day (plan 35 C3). */
function LimitsDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { toast } = useApp();
  const refresh = useRefresh();
  const [values, setValues] = useState<Record<string, string>>({
    daily_proposals: String(agent.daily_proposals ?? 200), daily_proposals_per_person: String(agent.daily_proposals_per_person ?? 100),
    daily_calls: String(agent.daily_calls ?? 5000),
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await updateAgent(agent, Object.fromEntries(LIMITS.map((l) => [l.key, Number(values[l.key])])));
      toast(`${agent.name}'s daily limits changed`);
      await refresh();
      onClose();
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-md" data-testid="agent-limits-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Daily limits for {agent.name}</DialogTitle>
          <DialogDescription>The day starts again at midnight UTC.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {LIMITS.map((l) => (
            <Field key={l.key} label={l.label} hint={l.hint}>
              {(f) => <input {...f} type="number" inputMode="numeric" min={l.min} max={l.max} className={fieldControl} value={values[l.key]}
                onChange={(e) => setValues((v) => ({ ...v, [l.key]: e.target.value }))} data-testid={`limit-${l.key}`} />}
            </Field>
          ))}
        </div>
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy} className="mr-auto">Cancel</Button>
          <Button onClick={() => void save()} disabled={busy} data-testid="limits-save">{busy ? "Saving…" : "Save"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** An agent's OAuth clients (plan 35 C5): registered here, never by the client itself. A lawyer still has to allow each
 *  one under Settings before it can act for them. */
function OAuthClients({ agent }: { agent: Agent }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const clients = useOAuthClients(agent.agent_id);
  const confirm = useConfirm();
  const askReason = useAskReason();
  const [made, setMade] = useState<OAuthClient | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<OAuthClient | null>(null);
  const reload = () => queryClient.invalidateQueries({ queryKey: [identityKey, "agents", "oauth", agent.agent_id] });
  const run = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      toast(done);
    } catch (err) {
      toast(firmError(err));
    }
    await reload();
  };
  const created = async (c: OAuthClient) => {
    setAdding(false);
    if (c.client_secret) setMade(c);
    else toast(`Client ${c.client_id} registered. Give the application this client id; it has no secret.`);
    await reload();
  };
  const apps = async (c: OAuthClient) => {
    const value = await askReason({
      title: "Identity-provider apps for this client",
      description: "The app ids, at the firm's identity provider, that this client signs people in with. Separate several with commas. This is sign-in configuration: it needs 'Manage sign-in'.",
      label: "App ids", confirmLabel: "Save",
    });
    if (value) await run(() => setIdpApps(c.client_id, value.split(",").map((x) => x.trim()).filter(Boolean)), "Apps saved");
  };
  const revoke = async (c: OAuthClient) => {
    if (await confirm({ title: "Revoke this client?", description: "Its tokens stop at once and it can get no more. This cannot be undone.", confirmLabel: "Revoke", destructive: true }))
      await run(() => revokeOAuthClient(c.client_id), "Client revoked");
  };
  return (
    <div className="space-y-2 rounded-md border border-border p-3" data-testid="agent-oauth-clients">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">For AI clients that sign people in through the firm's identity provider and exchange that sign-in for a short-lived token.</p>
        <Button size="sm" variant="outline" onClick={() => setAdding(true)} data-testid="oauth-client-add">Add a client…</Button>
      </div>
      {made?.client_secret && (
        <OneTimeSecret title={`Client ${made.client_id}`} value={made.client_secret}
          note={`Client id: ${made.client_id}. Give the id and this secret to the AI client now; the secret cannot be shown again.`} onDone={() => setMade(null)} />
      )}
      {(clients.data ?? []).length === 0 ? <p className="text-xs text-muted-foreground">No clients.</p> : (
        <ul className="divide-y divide-border text-xs">
          {(clients.data ?? []).map((c) => (
            <li key={c.client_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>
                <span className="font-mono">{c.client_id}</span> · {c.label} · {c.public ? "desktop app (no secret)" : "with a secret"}
                {c.revoked_at ? <span className="text-destructive"> · revoked {formatDate(c.revoked_at)}</span>
                  : <> · {c.redirect_uris?.length ? `returns to ${c.redirect_uris.join(", ")}` : c.idp_client_ids?.length ? `apps: ${c.idp_client_ids.join(", ")}` : "no return address or identity-provider app yet"} · allowed by {c.grants ?? 0} people</>}
              </span>
              {!c.revoked_at && (
                <span className="flex gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setEditing(c)} data-testid="oauth-client-redirects">Return addresses…</Button>
                  {!c.public && <Button size="sm" variant="ghost" onClick={() => void apps(c)}>Apps…</Button>}
                  <Button size="sm" variant="ghost" onClick={() => void revoke(c)}>Revoke…</Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {adding && <ClientDialog agent={agent} onDone={(c) => void created(c)} onClose={() => setAdding(false)} />}
      {editing && <ClientDialog agent={agent} client={editing} onDone={() => { setEditing(null); void reload(); }} onClose={() => setEditing(null)} />}
    </div>
  );
}

/** Register a sign-in client, or change where one may return to (plan 35 F1: exact addresses; https, or http on 127.0.0.1 / [::1]). */
function ClientDialog({ agent, client, onDone, onClose }: { agent: Agent; client?: OAuthClient; onDone: (c: OAuthClient) => void; onClose: () => void }) {
  const desktopOn = useSurface().agent_oauth_desktop;
  const [label, setLabel] = useState(client?.label ?? "");
  const [kind, setKind] = useState<"confidential" | "public">(client?.public ? "public" : "confidential");
  const [uris, setUris] = useState((client?.redirect_uris ?? []).join("\n"));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const list = uris.split(/\s+/).map((x) => x.trim()).filter(Boolean);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(client ? await setRedirects(client.client_id, list)
        : await createOAuthClient(agent.agent_id, label.trim() || `${agent.name} client`, { public: kind === "public", redirect_uris: list }));
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-lg" data-testid="oauth-client-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{client ? `Return addresses for ${client.label}` : `A sign-in client for ${agent.name}`}</DialogTitle>
          <DialogDescription>Registered here by the firm; applications never register themselves.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {!client && (
            <>
              <Field label="Name people will see">{(f) => <input {...f} className={fieldControl} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} placeholder="Claude, VS Code…" />}</Field>
              <fieldset className="space-y-1 text-sm">
                <label className="flex items-start gap-2"><input type="radio" className="mt-1" checked={kind === "confidential"} onChange={() => setKind("confidential")} />
                  <span>Has a secret — a service such as Claude (claude.ai) that signs in from its own servers, or an agent using token exchange</span></label>
                <label className={cn("flex items-start gap-2", !desktopOn && "opacity-50")}><input type="radio" className="mt-1" disabled={!desktopOn} checked={kind === "public"} onChange={() => setKind("public")} data-testid="oauth-client-public" />
                  <span>Desktop app — no secret; signs in through the browser with a one-time code{desktopOn ? "" : " (switched off on this server)"}</span></label>
              </fieldset>
            </>
          )}
          <Field label="Return addresses (one per line)" hint="Exactly as the application sends them, port included. https, or http on 127.0.0.1 or [::1]. Custom schemes (cursor://…) are not allowed.">
            {(f) => <textarea {...f} className={cn(fieldControl, "min-h-24 font-mono text-xs")} value={uris} onChange={(e) => setUris(e.target.value)}
              placeholder={"https://claude.ai/api/mcp/auth_callback\nhttp://127.0.0.1:33418/"} data-testid="oauth-client-uris" />}
          </Field>
        </div>
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy} className="mr-auto">Cancel</Button>
          <Button onClick={() => void save()} disabled={busy || (kind === "public" && list.length === 0)} data-testid="oauth-client-save">{busy ? "Saving…" : client ? "Save" : "Register"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Under an agent in Settings: the sign-in clients the person may allow to act for them. */
function MyClientGrants({ agent }: { agent: Agent }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const clients = useOAuthClients(agent.agent_id, useSurface().agent_oauth);
  const confirm = useConfirm();
  if (!clients.data?.length) return null;
  const toggle = async (c: OAuthClient) => {
    try {
      if (c.granted_by_me) {
        if (!(await confirm({ title: `Stop ${c.label}?`, description: "It can no longer act for you, and the tokens it holds stop at once.", confirmLabel: "Stop", destructive: true }))) return;
        await withdrawOAuthGrant(c.client_id);
        toast(`${c.label} can no longer act for you`);
      } else {
        if (!(await confirm({ title: `Allow ${c.label} to act for you?`, description: "When you sign in through it, it gets a token that lasts minutes. It reads what you may read and proposes changes for a person to approve; it can never do more than you.", confirmLabel: "Allow" }))) return;
        await grantOAuthClient(c.client_id);
        toast(`${c.label} may act for you`);
      }
    } catch (err) {
      toast(firmError(err));
    }
    await queryClient.invalidateQueries({ queryKey: [identityKey, "agents", "oauth", agent.agent_id] });
  };
  return (
    <ul className="mt-1 space-y-1">
      {clients.data.map((c) => (
        <li key={c.client_id} className="flex items-center justify-between gap-2 text-xs">
          <span className="text-muted-foreground">Sign-in client {c.label}: {c.granted_by_me ? "allowed" : "not allowed"}</span>
          <Button size="sm" variant="ghost" onClick={() => void toggle(c)} data-testid={`oauth-grant-${c.client_id}`}>{c.granted_by_me ? "Stop…" : "Allow…"}</Button>
        </li>
      ))}
    </ul>
  );
}

/** Register an agent, or change what one may propose: details → what it may propose → review → save. */
function AgentDialog({ agent, onClose }: { agent?: Agent; onClose: () => void }) {
  const { toast } = useApp();
  const refresh = useRefresh();
  const steps = agent ? ["What it may propose", "Review"] : ["Details", "What it may propose", "Review"];
  const [at, setAt] = useState(0);
  const [name, setName] = useState(agent?.name ?? "");
  const [description, setDescription] = useState(agent?.description ?? "");
  const [kinds, setKinds] = useState<string[]>(agent?.allowed_actions ?? ["matter.note", "matter.timeline_event"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const step = steps[at];
  const ready = step === "Details" ? name.trim().length > 0 : true;
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      if (agent) await updateAgent(agent, { allowed_actions: kinds });
      else await registerAgent({ name: name.trim(), description: description.trim(), allowed_actions: kinds });
      toast(agent ? `${agent.name} changed` : `${name.trim()} registered`);
      await refresh();
      onClose();
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-xl" data-testid="agent-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{agent ? `Change ${agent.name}` : "Register an agent"}</DialogTitle>
          <DialogDescription><span className="font-medium text-foreground">Step {at + 1} of {steps.length}</span> · {step}</DialogDescription>
        </DialogHeader>
        {step === "Details" && (
          <div className="space-y-3">
            <Field label="Name">{(f) => <input {...f} className={fieldControl} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} data-testid="agent-name" />}</Field>
            <Field label="What it does" hint="People read this when they connect it.">
              {(f) => <textarea {...f} className={cn(fieldControl, "min-h-20")} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={1000} />}
            </Field>
          </div>
        )}
        {step === "What it may propose" && (
          <fieldset className="space-y-2">
            {KINDS.map((k) => (
              <label key={k.kind} className="flex items-start gap-2 rounded-md border border-border p-3 text-sm">
                <input type="checkbox" className="mt-1" checked={kinds.includes(k.kind)} data-testid={`agent-kind-${k.kind}`}
                  onChange={(e) => setKinds((cur) => (e.target.checked ? [...cur, k.kind] : cur.filter((x) => x !== k.kind)))} />
                <span><span className="font-medium">{KIND_LABEL[k.kind]}</span><span className="block text-muted-foreground">{k.risk}</span></span>
              </label>
            ))}
            <p className="text-xs text-muted-foreground">An agent can never delete anything, change access, send anything outside the firm, or approve its own proposals.</p>
          </fieldset>
        )}
        {step === "Review" && (
          <div className="space-y-2 text-sm" data-testid="agent-review">
            {!agent && <p><strong>{name.trim()}</strong>{description.trim() ? ` — ${description.trim()}` : ""}</p>}
            <p>It may propose: {kinds.map((k) => KIND_LABEL[k]).join(", ") || "nothing (it can only read)"}.</p>
            <p className="text-muted-foreground">Each proposal waits for a person under Approvals. Nothing changes until then.</p>
          </div>
        )}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy} className="mr-auto">Cancel</Button>
          {at > 0 && <Button variant="outline" onClick={() => setAt(at - 1)} disabled={busy}>Back</Button>}
          {at < steps.length - 1 ? <Button disabled={!ready} onClick={() => setAt(at + 1)} data-testid="agent-next">Next</Button>
            : <Button disabled={busy} onClick={() => void save()} data-testid="agent-save">{busy ? "Saving…" : agent ? "Save" : "Register"}</Button>}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Settings → agents acting for you: connect an active agent (a key shown once), see which ones you connected. */
export function MyAgents() {
  const agents = useAgents();
  const { toast } = useApp();
  const confirm = useConfirm();
  const refresh = useRefresh();
  const [made, setMade] = useState<{ name: string; secret: string } | null>(null);
  const usable = (agents.data ?? []).filter((a) => a.status === "active");
  const connect = async (a: Agent) => {
    const ok = await confirm({
      title: `Let ${a.name} act for you?`,
      description: "It will read what you may read and propose changes in your name for a person to approve. It can never do more than you. You can revoke its key under Keys at any time.",
      confirmLabel: "Connect",
    });
    if (!ok) return;
    try {
      const out = await connectAgent(a);
      setMade({ name: out.agent_name, secret: out.secret });
      await refresh();
    } catch (err) {
      toast(firmError(err));
    }
  };
  if (agents.isPending || (agents.data ?? []).length === 0) return null;
  return (
    <section className="max-w-2xl space-y-3" id="agents" data-testid="my-agents">
      <SectionLabel>AI agents acting for you</SectionLabel>
      <p className="text-sm text-muted-foreground">Agents your firm has registered. A connected agent proposes; you or a colleague approve under Approvals.</p>
      {made && <OneTimeSecret title={`Key for ${made.name}`} value={made.secret} note="Give this to the agent now. It cannot be shown again; if it is lost, connect the agent again." onDone={() => setMade(null)} />}
      <ul className="divide-y divide-border rounded-lg border border-border">
        {usable.map((a) => (
          <li key={a.agent_id} className="px-3 py-2 text-sm">
            <div className="flex items-center justify-between gap-3">
              <span className="min-w-0"><span className="font-medium">{a.name}</span>{a.description ? <span className="block truncate text-muted-foreground">{a.description}</span> : null}</span>
              <Button size="sm" variant="outline" onClick={() => void connect(a)} data-testid={`agent-connect-${a.agent_id}`}>{a.connected ? "Connect again…" : "Connect…"}</Button>
            </div>
            <MyClientGrants agent={a} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** On a matter's Access tab: whether the firm's AI agents may use this matter. Shown as it is; changed in one confirmed step. */
export function MatterAgents({ matterId }: { matterId: string }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const policy = useMatterAgentPolicy(matterId, true);
  const askReason = useAskReason();
  const confirm = useConfirm();
  if (!policy.data) return null;
  const p = policy.data;
  const change = async () => {
    try {
      if (p.agents_allowed) {
        const reason = await askReason({
          title: "Close this matter to AI agents?",
          description: `Agents will no longer read or propose anything on it.${p.pending_proposals ? ` The ${p.pending_proposals} proposals waiting on it are withdrawn.` : ""}`,
          label: "Why (for example, the client's guidelines)", confirmLabel: "Close to agents", destructive: true,
        });
        if (!reason) return;
        await setMatterAgentPolicy(matterId, false, reason);
        toast("Agents can no longer use this matter");
      } else {
        if (!(await confirm({ title: "Open this matter to AI agents again?", description: "Agents acting for people on the matter can read it and propose changes for a person to approve.", confirmLabel: "Open to agents" }))) return;
        await setMatterAgentPolicy(matterId, true);
        toast("Agents may use this matter again");
      }
    } catch (err) {
      toast(firmError(err));
    }
    await queryClient.invalidateQueries({ queryKey: [identityKey, "matter-agents", matterId] });
  };
  return (
    <section data-testid="matter-agents">
      <SectionLabel>AI agents</SectionLabel>
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-4 text-sm">
        <p data-testid="matter-agents-state">
          {p.agents_allowed ? "Agents acting for people on this matter may read it and propose changes. Nothing changes until a person approves."
            : "Closed to AI agents: they cannot read this matter or propose anything on it."}
        </p>
        {p.may_change && (
          <Button size="sm" variant="outline" onClick={() => void change()} data-testid="matter-agents-change">
            {p.agents_allowed ? "Close to agents…" : "Open to agents…"}
          </Button>
        )}
      </div>
    </section>
  );
}
