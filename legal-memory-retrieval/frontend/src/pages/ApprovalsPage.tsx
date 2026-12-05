import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  downloadProvenance, openSupervisionRecord,
  KIND_LABEL,
  REASONS,
  approveProposal,
  bulkApprove,
  clearStandIn,
  rejectProposal,
  setStandIn,
  useStandIn,
  sendBackProposal,
  useApprovals,
  type Grounding,
  type Proposal,
} from "@/api/agents";
import { firmError } from "@/api/firm";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState, Icon, PageHeader, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { Field, fieldControl } from "@/components/common/Field";
import { PersonPicker } from "@/components/common/PersonPicker";
import { useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

type Tab = "mine" | "waiting" | "decided";
const TABS: { key: Tab; label: string }[] = [
  { key: "mine", label: "Waiting for me" },
  { key: "waiting", label: "All waiting" },
  { key: "decided", label: "Decided" },
];
const CONFIRM_KINDS = ["hearing", "filing", "limitation"];
const STATUS_TEXT: Record<string, string> = {
  pending: "Waiting", applying: "Being made", applied: "Approved and made", failed: "Approved, not made", rejected: "Rejected",
  changes_requested: "Sent back", withdrawn: "Withdrawn by the agent", expired: "Expired",
};

const s = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : String(v));
const matterName = (p: Proposal) => [p.matter.number, p.matter.title].filter(Boolean).join(" · ") || p.matter.matter_id;

/** What approving will change, in plain words: the first thing the reviewer reads. */
function whatChanges(p: Proposal, payload: Record<string, unknown>): string {
  const where = matterName(p);
  switch (p.kind) {
    case "matter.note":
      return `Adds a note to ${where}. Everyone who can read the matter will see it.`;
    case "matter.deadline":
      return `Adds a ${s(payload.kind) || "filing"} deadline on ${formatDate(s(payload.due_date))} to the firm diary for ${where}.` +
        (CONFIRM_KINDS.includes(s(payload.kind) || "filing") ? " A second lawyer must still confirm the date after you approve." : "");
    case "matter.timeline_event":
      return `Adds “${s(payload.title)}” on ${formatDate(s(payload.occurred_on))} to the chronology of ${where}.`;
    case "document.draft":
      return `Files a new Word document “${s(payload.title)}” as a Draft in ${s(payload.folder) || "the top folder"} of ${where}. Nothing that exists is changed.`;
    default:
      return `Changes ${where}.`;
  }
}

/**
 * Agents' proposals (plan 34): an agent never changes the record; it proposes, and a person decides here. A review is
 * read first, then changed in steps — edit, check the differences, confirm — never on a stray click.
 */
export function ApprovalsPage({ embedded = false }: { embedded?: boolean } = {}) {
  const [tab, setTab] = useState<Tab>("mine");
  const list = useApprovals(tab === "decided" ? "all" : "pending", tab === "mine");
  const [open, setOpen] = useState<Proposal | null>(null);
  const rows = useMemo(() => (list.data?.proposals ?? []).filter((p) => (tab === "decided" ? p.status !== "pending" : true)), [list.data, tab]);
  const groups = useMemo(() => {
    const by = new Map<string, Proposal[]>();
    for (const p of rows) {
      const key = p.run_id ? `run:${p.run_id}` : `one:${p.proposal_id}`;
      by.set(key, [...(by.get(key) ?? []), p]);
    }
    return [...by.entries()];
  }, [rows]);

  return (
    <div className="space-y-6" data-testid="approvals-page">
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13px] text-muted-foreground">What the firm's AI agents propose on your matters. Nothing changes until a person approves it, and the change is then made in your name.</p>
          <StandInControl />
        </div>
      ) : (
        <PageHeader compact title="Approvals"
          subtitle="What the firm's AI agents propose on your matters. Nothing changes until a person approves it, and the change is then made in your name."
          actions={<StandInControl />} />
      )}
      <div role="tablist" aria-label="Which proposals" className="flex gap-1 border-b border-border">
        {TABS.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={tab === t.key} data-testid={`approvals-tab-${t.key}`} onClick={() => setTab(t.key)}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", tab === t.key ? "border-wine font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {t.label}
            {t.key === "mine" && list.data && tab === "mine" ? <span className="ml-1.5 rounded-full bg-wine-soft px-1.5 text-xs text-wine">{list.data.waiting_for_me}</span> : null}
          </button>
        ))}
      </div>
      {list.isPending ? (
        <TableSkeleton />
      ) : list.isError ? (
        <EmptyState icon="error" title="Proposals could not be loaded" description={firmError(list.error)} />
      ) : rows.length === 0 ? (
        <EmptyState icon="task_alt" title={tab === "decided" ? "Nothing decided yet" : "Nothing waiting"}
          description={tab === "mine" ? "When an agent proposes something you should decide, it shows here." : "Proposals on matters you can change show here."} />
      ) : (
        <div className="space-y-5">
          {groups.map(([key, items]) => <Group key={key} items={items} onOpen={setOpen} />)}
        </div>
      )}
      {open && <Review proposal={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function Group({ items, onOpen }: { items: Proposal[]; onOpen: (p: Proposal) => void }) {
  const { toast } = useApp();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const lowRisk = items.filter((p) => p.status === "pending" && p.may_decide && p.risk === "low");
  const run = items[0].run_id;
  const approveAll = async () => {
    const ok = await confirm({
      title: `Approve ${lowRisk.length} notes and chronology entries?`,
      description: "You confirm you have read each of them. Each is made in your name; deadlines and drafts are never approved this way.",
      confirmLabel: `Approve ${lowRisk.length}`,
    });
    if (!ok) return;
    try {
      const out = await bulkApprove(lowRisk);
      const failed = out.results.filter((r) => r.status !== "applied");
      toast(failed.length ? `${out.results.length - failed.length} approved; ${failed.length} not: ${failed[0].error?.message ?? ""}` : `${out.results.length} approved`);
    } catch (err) {
      toast(firmError(err));
    }
    await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.some((k) => typeof k === "string" && k.startsWith("approvals")) });
  };
  return (
    <section data-testid="approvals-group">
      {run && items.length > 1 && (
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <SectionLabel>One run of {items[0].agent.name ?? "an agent"} · {items.length} proposals</SectionLabel>
          {lowRisk.length > 1 && <Button size="sm" variant="outline" onClick={() => void approveAll()} data-testid="approvals-bulk">Approve the {lowRisk.length} notes and entries…</Button>}
        </div>
      )}
      <ul className="divide-y divide-border rounded-lg border border-border bg-card">
        {items.map((p) => (
          <li key={p.proposal_id}>
            <button type="button" onClick={() => onOpen(p)} data-testid={`proposal-${p.proposal_id}`}
              className="flex w-full flex-col gap-1.5 px-4 py-3 text-left hover:bg-secondary/60 sm:flex-row sm:items-start sm:gap-4">
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium text-foreground">{p.summary}</span>
                <span className="mt-0.5 block text-xs text-muted-foreground">
                  {KIND_LABEL[p.kind] ?? p.kind} · {matterName(p)} · {p.agent.name ?? "Agent"} for {p.on_behalf_of?.name ?? "—"}
                </span>
              </span>
              <span className="flex shrink-0 flex-wrap items-center gap-2 text-xs">
                {p.risk === "high" && p.status === "pending" && <span className="rounded-full bg-wine-soft px-2 py-0.5 text-wine">Needs a lawyer</span>}
                {p.warnings.some((w) => w.code === "urgent" || w.code === "past_due") && <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-destructive">Urgent</span>}
                {p.status === "pending" && p.approvals_needed === 2 && p.approvals.length === 1 && <span className="rounded-full bg-wine-soft px-2 py-0.5 text-wine">Second approval</span>}
                {p.status === "pending" && p.escalated_at && <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-destructive">Escalated</span>}
                {p.standing_in_for && p.status === "pending" && <span className="rounded-full border border-border px-2 py-0.5">For {p.standing_in_for.name} (you stand in)</span>}
                {p.assigned_to_me && !p.standing_in_for && p.status === "pending" && <span className="rounded-full border border-border px-2 py-0.5">For you</span>}
                <span className="text-muted-foreground">{p.status === "pending" ? `Until ${formatDate(p.expires_at)}` : STATUS_TEXT[p.status] ?? p.status}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

// ── the review ───────────────────────────────────────────────────────────────

type Step = "read" | "edit" | "check" | "confirm" | "send-back" | "reject";

function Review({ proposal, onClose }: { proposal: Proposal; onClose: () => void }) {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [p, setP] = useState(proposal);
  const [step, setStep] = useState<Step>("read");
  const [draft, setDraft] = useState<Record<string, unknown>>({ ...proposal.payload });
  const [opened, setOpened] = useState<string[]>([]);
  const [attest, setAttest] = useState(false);
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const changed = Object.keys({ ...p.payload, ...draft }).filter((k) => JSON.stringify(draft[k] ?? null) !== JSON.stringify(p.payload[k] ?? null));
  const edits = changed.length ? Object.fromEntries(changed.map((k) => [k, draft[k]])) : null;
  const go = (next: Step) => { setError(null); setStep(next); };
  const done = async (out: Proposal, message: string) => {
    setP(out);
    toast(message);
    await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.some((k) => typeof k === "string" && k.startsWith("approvals")) });
    setStep("read");
  };
  const run = async (fn: () => Promise<Proposal>, message: (out: Proposal) => string) => {
    setBusy(true);
    setError(null);
    try {
      const out = await fn();
      await done(out, message(out));
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  const title = step === "edit" ? "Edit before approving" : step === "check" ? "Check your changes" : step === "confirm" ? "Approve and make the change"
    : step === "send-back" ? "Send back to the agent" : step === "reject" ? "Reject" : p.summary;

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92vh] max-w-3xl overflow-y-auto" data-testid="proposal-review">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">{title}</DialogTitle>
          <DialogDescription>{KIND_LABEL[p.kind] ?? p.kind} · {matterName(p)} · <span data-testid="proposal-status">{STATUS_TEXT[p.status] ?? p.status}</span></DialogDescription>
        </DialogHeader>

        {step === "read" && <ReadView p={p} opened={opened} onOpen={(id) => setOpened((o) => (o.includes(id) ? o : [...o, id]))} />}
        {step === "edit" && <EditForm kind={p.kind} value={draft} onChange={setDraft} />}
        {step === "check" && (
          <div className="space-y-3" data-testid="proposal-diff">
            {changed.length === 0 ? <p className="text-sm text-muted-foreground">You have not changed anything.</p> : changed.map((k) => (
              <div key={k} className="rounded-md border border-border p-3 text-sm">
                <div className="meta-label mb-1 text-xs">{k.replace(/_/g, " ")}</div>
                <div className="text-muted-foreground line-through">{display(p.payload[k])}</div>
                <div className="text-foreground">{display(draft[k])}</div>
              </div>
            ))}
          </div>
        )}
        {step === "confirm" && (
          <div className="space-y-4" data-testid="proposal-confirm">
            <p className="rounded-md bg-secondary px-3 py-2 text-sm text-foreground">{whatChanges(p, { ...p.payload, ...(edits ?? {}) })}</p>
            {p.approvals_needed === 2 && p.approvals.length === 0 && (
              <p className="text-sm text-muted-foreground" data-testid="proposal-first-of-two">This is the first of two approvals. Nothing changes until a second lawyer approves it.</p>
            )}
            {p.approvals_needed === 2 && p.approvals.length === 1 && (
              <p className="text-sm text-muted-foreground">Second approval: {p.approvals[0].by?.name ?? "another lawyer"} approved it first. The change is made when you approve.</p>
            )}
            {edits && <p className="text-sm text-muted-foreground">With your changes to: {changed.map((k) => k.replace(/_/g, " ")).join(", ")}.</p>}
            <Field label="Note for the record (optional)">
              {(f) => <textarea {...f} className={cn(fieldControl, "min-h-16")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />}
            </Field>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={attest} onChange={(e) => setAttest(e.target.checked)} data-testid="proposal-attest" />
              <span>I have reviewed this proposal and the sources it relies on. The change will be made in my name.</span>
            </label>
          </div>
        )}
        {(step === "send-back" || step === "reject") && (
          <div className="space-y-4" data-testid="proposal-reason">
            <fieldset className="space-y-1.5">
              <legend className="mb-1 text-xs font-medium text-muted-foreground">Why</legend>
              {REASONS.map((r) => (
                <label key={r.value} className="flex items-center gap-2 text-sm">
                  <input type="radio" name="reason" value={r.value} checked={reason === r.value} onChange={() => setReason(r.value)} data-testid={`reason-${r.value}`} />
                  {r.label}
                </label>
              ))}
            </fieldset>
            <Field label={step === "send-back" ? "What should the agent change?" : "Comment (needed for 'Something else')"}
              hint="The agent and the person it acts for will read this.">
              {(f) => <textarea {...f} className={cn(fieldControl, "min-h-20")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} data-testid="proposal-note" />}
            </Field>
          </div>
        )}

        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
          {step === "read" ? (
            <>
              <Button variant="outline" onClick={onClose} className="mr-auto">Close</Button>
              {p.status === "pending" && p.may_decide && (
                <>
                  <Button variant="outline" onClick={() => go("send-back")} data-testid="proposal-send-back">Send back…</Button>
                  <Button variant="outline" onClick={() => go("reject")} data-testid="proposal-reject">Reject…</Button>
                  {!(p.approvals_needed === 2 && p.approvals.length === 1) && (
                    <Button variant="outline" onClick={() => go("edit")} data-testid="proposal-edit">Edit before approving…</Button>
                  )}
                  <Button onClick={() => go("confirm")} disabled={!p.grounding_complete} data-testid="proposal-approve">Approve…</Button>
                </>
              )}
            </>
          ) : (
            <>
              <Button variant="outline" onClick={() => go("read")} disabled={busy} className="mr-auto">Cancel</Button>
              {step === "edit" && <Button onClick={() => go("check")} data-testid="proposal-next">Next: check changes</Button>}
              {step === "check" && <><Button variant="outline" onClick={() => go("edit")}>Back</Button><Button onClick={() => go("confirm")} data-testid="proposal-next">Next</Button></>}
              {step === "confirm" && (
                <Button disabled={!attest || busy} data-testid="proposal-confirm-approve"
                  onClick={() => void run(() => approveProposal(p, edits, opened, note), (o) => o.status === "applied" ? "Approved and made"
                    : o.status === "pending" ? "First approval given; waiting for a second lawyer" : `Approved, but not made: ${o.error?.message ?? ""}`)}>
                  {busy ? "Saving…" : p.approvals_needed === 2 && p.approvals.length === 0 ? "Give the first approval" : "Approve and make the change"}
                </Button>
              )}
              {step === "send-back" && (
                <Button disabled={!reason || note.trim().length < 3 || busy} data-testid="proposal-confirm-send-back"
                  onClick={() => void run(() => sendBackProposal(p, reason, note), () => "Sent back to the agent")}>Send back</Button>
              )}
              {step === "reject" && (
                <Button variant="destructive" disabled={!reason || (reason === "other" && note.trim().length < 3) || busy} data-testid="proposal-confirm-reject"
                  onClick={() => void run(() => rejectProposal(p, reason, note), () => "Rejected")}>Reject</Button>
              )}
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function display(v: unknown): string {
  if (v == null || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k.replace(/_/g, " ")}: ${display(x)}`).join("; ");
  return String(v);
}

function Block({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <section className="space-y-1.5" data-testid={testId}>
      <div className="meta-label text-xs">{label}</div>
      {children}
    </section>
  );
}

function ReadView({ p, opened, onOpen }: { p: Proposal; opened: string[]; onOpen: (id: string) => void }) {
  const payload = p.decision?.applied_payload ?? p.payload;
  const basis = (p.payload.basis ?? null) as Record<string, string> | null;
  return (
    <div className="space-y-5 text-sm">
      <Block label="What changes" testId="proposal-what">
        <p className="text-foreground">{whatChanges(p, payload)}</p>
        {p.status === "pending" && <p className="text-xs text-muted-foreground">Waiting until {formatDateTime(p.expires_at)}.</p>}
      </Block>
      <Block label="Who">
        <p>Proposed by <strong>{p.agent.name ?? "an agent"}</strong>{p.agent.status && p.agent.status !== "active" ? ` (${p.agent.status})` : ""}, acting for {p.on_behalf_of?.name ?? "—"}.
          {" "}{p.assigned_to_me ? "It is waiting for you." : p.reviewer ? `It is waiting for ${p.reviewer.name}; anyone who manages the matter may also decide.` : "Anyone who manages the matter may decide."}
          </p>
        <p data-testid="proposal-rule"><span className="text-muted-foreground">Who must approve:</span> {p.approval_rule}
          {p.approvals.length > 0 && p.status === "pending" ? ` · first approval by ${p.approvals[0].by?.name ?? "—"} on ${formatDateTime(p.approvals[0].at)}; waiting for a second lawyer` : ""}
          {p.escalated_at && p.status === "pending" ? " · escalated to the matter's managers" : ""}</p>
      </Block>
      <Block label="As it will appear" testId="proposal-content">
        {p.kind === "document.draft" ? (
          <div className="max-h-72 overflow-y-auto whitespace-pre-wrap rounded-md border border-border bg-paper p-3 font-serif">{s(payload.title)}{"\n\n"}{s(payload.text)}</div>
        ) : (
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 rounded-md border border-border p-3">
            {Object.entries(payload).filter(([k, v]) => k !== "basis" && v != null && v !== "").map(([k, v]) => (
              <FragmentRow key={k} k={k} v={display(v)} />
            ))}
          </dl>
        )}
        {basis && (
          <div className="rounded-md border border-border p-3" data-testid="proposal-basis">
            <div className="mb-1 font-medium">How the date was worked out</div>
            <p>{basis.trigger_event} on {formatDate(basis.trigger_date)} · {basis.rule} · {basis.calculation}</p>
          </div>
        )}
      </Block>
      <Block label="Sources it relies on" testId="proposal-sources">
        {!p.grounding_complete && (
          <p className="rounded-md bg-destructive/10 px-3 py-2 text-destructive">It cites at least one item you cannot open, so you cannot approve it. Ask someone who can.</p>
        )}
        {p.grounding.length === 0 ? <p className="text-muted-foreground">No sources cited.</p> : (
          <ul className="space-y-2">{p.grounding.map((g, i) => <Source key={`${g.item_id}-${i}`} g={g} opened={opened.includes(g.item_id)} onOpen={onOpen} />)}</ul>
        )}
      </Block>
      {p.rationale && <Block label="The agent's reasoning"><p className="whitespace-pre-wrap text-foreground">{p.rationale}</p></Block>}
      {p.warnings.length > 0 && (
        <Block label="Checks" testId="proposal-warnings">
          <ul className="space-y-1">{p.warnings.map((w, i) => <li key={i} className="flex gap-2"><Icon name="warning" style={{ fontSize: 16 }} className="text-wine" />{w.text}</li>)}</ul>
        </Block>
      )}
      {p.decision && (
        <Block label="Decision" testId="proposal-decision">
          <p>{STATUS_TEXT[p.status]} by {p.decision.by?.name ?? "—"} on {formatDateTime(p.decision.at)}
            {p.decision.reason_code ? ` — ${REASONS.find((r) => r.value === p.decision?.reason_code)?.label ?? p.decision.reason_code}` : ""}
            {p.decision.edited_fields.length ? `, after changing ${p.decision.edited_fields.join(", ")}` : ""}.</p>
          {p.decision.note && <p className="text-muted-foreground">“{p.decision.note}”</p>}
          {p.error && <p className="text-destructive">{p.error.message}</p>}
          {p.result && "document_id" in p.result && <Link className="text-wine underline" to={`/documents/${encodeURIComponent(s(p.result.document_id))}`}>Open the draft</Link>}
        </Block>
      )}
      {p.status !== "pending" && (
        <Block label="Supervision record" testId="proposal-supervision">
          <SupervisionRecord proposalId={p.proposal_id} />
        </Block>
      )}
    </div>
  );
}

/** Who supervised this AI-made change (plan 35 C2): a printable record, and the same facts as W3C PROV-JSON. */
function SupervisionRecord({ proposalId }: { proposalId: string }) {
  const { toast } = useApp();
  const run = (fn: (id: string) => Promise<void>) => fn(proposalId).catch((err) => toast(firmError(err)));
  return (
    <p className="flex flex-wrap gap-3 text-xs">
      <button type="button" className="text-wine underline" onClick={() => void run(openSupervisionRecord)} data-testid="supervision-record">
        Supervision record
      </button>
      <button type="button" className="text-muted-foreground underline" onClick={() => void run(downloadProvenance)} data-testid="provenance-download">
        Download provenance (PROV-JSON)
      </button>
    </p>
  );
}

function FragmentRow({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt className="text-muted-foreground">{k.replace(/_/g, " ")}</dt>
      <dd className="whitespace-pre-wrap text-foreground">{v}</dd>
    </>
  );
}

function Source({ g, opened, onOpen }: { g: Grounding; opened: boolean; onOpen: (id: string) => void }) {
  const flags = [
    g.authority && g.authority !== "unspecified" ? g.authority : null,
    g.stale ? `a newer version exists (v${g.current_version_number})` : null,
    g.other_client ? "another client's matter" : g.other_matter ? "another matter" : null,
    g.quote_found === false ? "quote not found in the text" : null,
    g.origin === "received" ? "from outside the firm" : null,
  ].filter(Boolean) as string[];
  return (
    <li className="rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link to={`/documents/${encodeURIComponent(g.item_id)}`} target="_blank" rel="noreferrer" onClick={() => onOpen(g.item_id)}
          className="font-medium text-wine underline-offset-2 hover:underline" data-testid="proposal-source-link">{g.title}</Link>
        {g.version_number != null && <span className="text-xs text-muted-foreground">v{g.version_number}{g.page ? ` · p.${g.page}` : ""}</span>}
        {opened && <span className="text-xs text-muted-foreground">· opened</span>}
        {flags.map((f) => (
          <span key={f} className={cn("rounded-full px-2 py-0.5 text-xs", /draft|superseded|newer|another|not found|outside/.test(f) ? "bg-destructive/10 text-destructive" : "bg-secondary")}>{f}</span>
        ))}
      </div>
      {g.quote && <blockquote className="mt-2 border-l-2 border-border pl-3 text-muted-foreground">“{g.quote}”</blockquote>}
      {g.supports && <p className="mt-1 text-xs text-muted-foreground">Supports: {g.supports.replace(/_/g, " ")}</p>}
    </li>
  );
}

function EditForm({ kind, value, onChange }: { kind: string; value: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void }) {
  const set = (k: string, v: unknown) => onChange({ ...value, [k]: v });
  const text = (k: string, label: string, multiline = false, type = "text") => (
    <Field key={k} label={label}>
      {(f) => multiline
        ? <textarea {...f} className={cn(fieldControl, k === "text" && kind === "document.draft" ? "min-h-72 font-serif" : "min-h-24")} value={s(value[k])} onChange={(e) => set(k, e.target.value)} data-testid={`edit-${k}`} />
        : <input {...f} type={type} className={fieldControl} value={s(value[k])} onChange={(e) => set(k, e.target.value || null)} data-testid={`edit-${k}`} />}
    </Field>
  );
  return (
    <div className="space-y-3" data-testid="proposal-edit-form">
      {kind === "matter.note" && (
        <>
          {text("text", "Note", true)}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={Boolean(value.pinned)} onChange={(e) => set("pinned", e.target.checked)} /> Pin it to the top</label>
        </>
      )}
      {kind === "matter.deadline" && <>{text("title", "Title")}{text("due_date", "Due date", false, "date")}{text("court", "Court")}{text("notes", "Notes", true)}</>}
      {kind === "matter.timeline_event" && <>{text("title", "Title")}{text("occurred_on", "Date", false, "date")}{text("detail", "Detail", true)}</>}
      {kind === "document.draft" && <>{text("title", "Title")}{text("text", "Text", true)}</>}
    </div>
  );
}

/** Away? Name a colleague to decide what waits for you; see whom you stand in for. */
function StandInControl() {
  const { toast, me } = useApp();
  const queryClient = useQueryClient();
  const standIn = useStandIn();
  const [open, setOpen] = useState(false);
  const [who, setWho] = useState<string | null>(null);
  const [until, setUntil] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.some((k) => typeof k === "string" && k.startsWith("approvals")) });
  const current = standIn.data?.stand_in;
  const save = async () => {
    if (!who || !until) return;
    setBusy(true);
    try {
      await setStandIn(who, new Date(`${until}T23:59:00`).toISOString(), reason);
      toast("Your stand-in is set");
      setOpen(false);
      await refresh();
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const end = async () => {
    try {
      await clearStandIn();
      toast("Stand-in ended");
      await refresh();
    } catch (err) {
      toast(firmError(err));
    }
  };
  const covering = standIn.data?.standing_in_for ?? [];
  return (
    <div className="flex flex-col items-end gap-1 text-sm" data-testid="stand-in">
      {current ? (
        <span>{current.name} stands in for you until {formatDate(current.ends_at)} · <button type="button" className="text-wine underline" onClick={() => void end()}>End</button></span>
      ) : (
        <Button size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="stand-in-open">Away? Name a stand-in…</Button>
      )}
      {covering.length > 0 && <span className="text-xs text-muted-foreground">You stand in for {covering.map((c) => c.name).join(", ")}</span>}
      {open && (
        <Dialog open onOpenChange={(o) => !o && !busy && setOpen(false)}>
          <DialogContent className="max-w-md" data-testid="stand-in-dialog">
            <DialogHeader>
              <DialogTitle className="font-display text-2xl">Name a stand-in</DialogTitle>
              <DialogDescription>While you are away they can decide the agents' proposals waiting for you, where they qualify themselves (a lawyer for drafts and deadlines). It gives them no other access.</DialogDescription>
            </DialogHeader>
            <div className="space-y-3">
              <PersonPicker value={who} onChange={(id) => setWho(id)} exclude={new Set(me?.member_id ? [me.member_id] : [])} label="Stand-in" testId="stand-in-person" />
              <Field label="Until (at most 60 days)">{(f) => <input {...f} type="date" className={fieldControl} value={until} onChange={(e) => setUntil(e.target.value)} data-testid="stand-in-until" />}</Field>
              <Field label="Reason (optional)">{(f) => <input {...f} className={fieldControl} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />}</Field>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setOpen(false)} disabled={busy} className="mr-auto">Cancel</Button>
              <Button disabled={!who || !until || busy} onClick={() => void save()} data-testid="stand-in-save">{busy ? "Saving…" : "Set stand-in"}</Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
