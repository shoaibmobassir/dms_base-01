import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { KIND_LABEL, connectAgent, registerAgent, setMatterAgentPolicy, updateAgent, useAgents, useMatterAgentPolicy, type Agent } from "@/api/agents";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { Field, fieldControl } from "@/components/common/Field";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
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
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-sm font-medium">{a.name}
          <span className={cn("rounded-full px-2 py-0.5 text-xs", a.status === "active" ? "bg-secondary" : "bg-destructive/10 text-destructive")}>{STATUS[a.status]}</span>
        </div>
        {a.description && <p className="text-sm text-muted-foreground">{a.description}</p>}
        <p className="mt-1 text-xs text-muted-foreground">
          May propose: {a.allowed_actions.map((k) => KIND_LABEL[k] ?? k).join(", ") || "nothing"} · {a.matter_ids ? `${a.matter_ids.length} matters only` : "any matter its person may change"} · registered {formatDate(a.created_at)}
          {a.status_reason ? ` · ${a.status_reason}` : ""}
        </p>
      </div>
      {a.status !== "retired" && (
        <div className="flex flex-wrap gap-2">
          {a.status === "active" && <Button size="sm" variant="outline" onClick={onEdit}>Change what it may propose…</Button>}
          {a.status === "active" ? <Button size="sm" variant="outline" onClick={() => void suspend()} data-testid="agent-suspend">Switch off…</Button>
            : <Button size="sm" variant="outline" onClick={() => void resume()}>Switch on…</Button>}
          <Button size="sm" variant="ghost" onClick={() => void retire()}>Retire…</Button>
        </div>
      )}
    </li>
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
          <li key={a.agent_id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
            <span className="min-w-0"><span className="font-medium">{a.name}</span>{a.description ? <span className="block truncate text-muted-foreground">{a.description}</span> : null}</span>
            <Button size="sm" variant="outline" onClick={() => void connect(a)} data-testid={`agent-connect-${a.agent_id}`}>{a.connected ? "Connect again…" : "Connect…"}</Button>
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
