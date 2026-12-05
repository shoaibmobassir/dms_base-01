import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { addMilestone, convertPending, reachMilestone, draftInvoice, money, setBilling, toMinor, useBilling, useEconomics, useInvoices, useMatterTime, usePendingSuggestions, type BillingTerms } from "@/api/ops";
import { relatedSuggestions } from "@/api/firm";
import { useMatterRelated, useScopedQuery } from "@/api/resources";
import { useSurface } from "@/api/surface";
import type { Matter } from "@/api/types";
import { useConfirm } from "@/components/common/Confirm";
import { Field, fieldControl } from "@/components/common/Field";
import { Action, Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { invoicePath, matterPath, OpsMessage, QuietState, RecordLink, Section, Status, useOpsMutation } from "@/components/ops/shared";
import { duration } from "@/components/ops/TimeEntryDialog";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";
import { InvoiceTable } from "@/components/ops/InvoiceTable";

const models = {
  hourly: "Hourly", fixed: "Fixed fee", retainer: "Retainer", capped: "Capped", milestone: "Milestones", success: "Success fee",
} as const;
const fees = {
  fixed: "fixed_fee_minor", retainer: "retainer_minor", capped: "cap_minor", success: "success_fee_minor",
} as const;

export function PreviousWork({ matter }: { matter: Matter }) {
  const surface = useSurface();
  const suggested = useScopedQuery(["matter", matter.matter_id, "related-suggestions"], () => relatedSuggestions(matter.matter_id), true, { fresh: true });
  const linked = useMatterRelated(matter.matter_id);
  const [question, setQuestion] = useState("");
  const navigate = useNavigate();
  const linkedRows = linked.isError ? [] : linked.data ?? [];
  const seen = new Set(linkedRows.map((row) => row.matter_id));
  const related = [
    ...linkedRows.map((row) => ({ ...row, why: "Linked matter" })),
    ...(suggested.isError ? [] : suggested.data ?? []).filter((row) => !seen.has(row.matter_id)),
  ];
  const scope = matter.client_name ?? matter.matter_number ?? matter.matter_code;
  const scopeType = matter.client_name ? "client" : "matter";

  return (
    <div data-testid="matter-previous-work">
      <Section title="Previous work" action={<Icon name="history_edu" className="text-wine" style={{ fontSize: 20 }} />}>
        <div className="space-y-3 border-b border-border px-4 py-3">
          <p className="text-sm text-muted-foreground">Find work from related matters you can access.</p>
          {surface.ask && (
            <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
              e.preventDefault();
              if (!question.trim()) return;
              navigate(`/ask?${new URLSearchParams({ q: question.trim(), scope, scopeType })}`);
            }}>
              <Field label={matter.client_name ? `Ask about prior work for ${matter.client_name}` : "Ask about this matter"} className="min-w-0 flex-1 basis-36">
                {(f) => <input {...f} className={fieldControl} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Find a precedent or argument…" />}
              </Field>
              <Button type="submit" disabled={!question.trim()}>Ask the Firm</Button>
            </form>
          )}
        </div>
        <OpsMessage error={suggested.error || linked.error} onRetry={() => { void suggested.refetch(); void linked.refetch(); }} />
        {related.length ? (
          <div className="divide-y divide-border">
            {related.slice(0, 4).map((row) => (
              <RecordLink key={row.matter_id} to={`${matterPath(row.matter_id)}?tab=documents`} title={row.title}
                detail={[row.matter_number || row.matter_code, row.why].filter(Boolean).join(" · ")} />
            ))}
            {related.length > 4 && <div className="p-3"><Action to={`${matterPath(matter.matter_id)}?tab=related`}>See related matters</Action></div>}
          </div>
        ) : !suggested.isError && !linked.isError && (
          suggested.isPending || linked.isPending ? <QuietState loading>Looking for related matters…</QuietState> :
            <QuietState>No related matters were found in your access scope.</QuietState>
        )}
      </Section>
    </div>
  );
}

export function PendingTime({ matterId, canManage }: { matterId: string; canManage: boolean }) {
  const query = usePendingSuggestions(matterId);
  const { me, toast } = useApp();
  const confirm = useConfirm();
  const move = useOpsMutation((id: string) => convertPending(id, matterId), ["matter"]);
  const rows = query.data?.filter((item) => item.minutes > 0 && (canManage || item.created_by === me?.member_id)) ?? [];
  if (query.isError) return <OpsMessage error={query.error} onRetry={() => void query.refetch()} />;
  if (!rows.length) return null;
  return (
    <Section title="Pending time ready to transfer">
      <OpsMessage error={move.error} />
      <ul className="divide-y divide-border">
        {rows.map((item) => <li key={item.pending_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <span className="min-w-0 text-sm"><strong className="block break-words">{item.label}</strong><span className="text-muted-foreground">{duration(item.minutes)} recorded</span></span>
          <Button variant="outline" size="sm" disabled={move.isPending} onClick={async () => {
            if (!await confirm({ title: "Transfer pending time?", description: `Move the entries for ${item.label} to this matter and apply its billing terms.`, confirmLabel: "Transfer time" })) return;
            const result = await move.mutateAsync(item.pending_id).catch(() => null);
            if (result) toast("Pending time transferred");
          }}>Transfer time</Button>
        </li>)}
      </ul>
    </Section>
  );
}

export function MatterBilling({ matter, canSeeMoney, canEdit }: { matter: Matter; canSeeMoney: boolean; canEdit: boolean }) {
  const terms = useBilling(matter.matter_id);
  const economics = useEconomics(matter.matter_id, canSeeMoney);
  const invoices = useInvoices({ matter_id: matter.matter_id }, canSeeMoney);
  const time = useMatterTime(matter.matter_id);
  const [editing, setEditing] = useState<BillingTerms | null>(null);
  const write = useOpsMutation(() => draftInvoice(matter.matter_id));
  const confirm = useConfirm();
  const navigate = useNavigate();
  const editable = !!terms.data?.can_edit && !terms.isError;
  return (
    <div className="space-y-4" data-testid="matter-billing">
      <OpsMessage error={write.error} />
      {canSeeMoney && economics.data && !economics.isError && (
        <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {([
            ["Unbilled work", economics.data.wip_minor], ["Billed", economics.data.billed_minor],
            ["Collected", economics.data.collected_minor], ["Outstanding", economics.data.outstanding_minor],
          ] as const).map(([label, value]) => <div key={label} className="rounded-lg border border-border bg-card px-4 py-3">
            <dt className="text-xs font-semibold text-muted-foreground">{label}</dt>
            <dd className="mt-1 break-words font-display text-xl">{money(value, economics.data.currency)}</dd>
          </div>)}
        </dl>
      )}
      <OpsMessage error={economics.error} onRetry={() => void economics.refetch()} />
      <Section title="Billing terms" action={editable ? <Button variant="outline" size="sm" onClick={() => setEditing(terms.data!)}>Edit billing terms</Button> : undefined}>
        <OpsMessage error={terms.error} onRetry={() => void terms.refetch()} />
        {terms.isPending ? <QuietState loading>Loading billing terms…</QuietState> : terms.data && !terms.isError && (
          <div className="space-y-3 px-4 py-3 text-sm">
            <div className="flex flex-wrap gap-2"><Status>{models[terms.data.arrangement]}</Status><Status>{terms.data.currency}</Status><Status>{terms.data.billing_active ? "Billing active" : "Billing paused"}</Status></div>
            <p className="text-muted-foreground">{terms.data.payment_terms_days} day payment terms</p>
            {terms.data.arrangement === "milestone" && <Milestones terms={terms.data} canAdd={editable} canMark={canEdit} />}
          </div>
        )}
      </Section>
      <Section title={canSeeMoney ? "Recorded time" : "Your recorded time"}>
        <OpsMessage error={time.error} onRetry={() => void time.refetch()} />
        {time.isPending ? <QuietState loading>Loading time…</QuietState> : time.data?.items.length && !time.isError ? (
          <ul className="divide-y divide-border">{time.data.items.slice(0, 10).map((row) => (
            <li key={row.entry_id} className="flex flex-wrap justify-between gap-2 px-4 py-3 text-sm">
              <span><strong>{row.narrative || "Time entry"}</strong><span className="ml-2 text-xs text-muted-foreground">{[row.member_name, formatDate(row.work_date)].filter(Boolean).join(" · ")}</span></span>
              <span>{row.timer_started_at ? "Running" : duration(row.minutes)}</span>
            </li>
          ))}</ul>
        ) : !time.isError && <QuietState>No time recorded on this matter.</QuietState>}
      </Section>
      {canSeeMoney && (
        <Section title="Matter invoices" action={editable && (
          <Button size="sm" disabled={write.isPending} onClick={async () => {
            if (!await confirm({ title: "Draft an invoice?", description: "Eligible time and expenses through today will be reserved for this invoice.", confirmLabel: "Create draft" })) return;
            const invoice = await write.mutateAsync().catch(() => null);
            if (invoice) navigate(invoicePath(invoice.invoice_id));
          }}>{write.isPending ? "Creating…" : "Draft invoice"}</Button>
        )}>
          <OpsMessage error={invoices.error} onRetry={() => void invoices.refetch()} />
          {invoices.isPending ? <QuietState loading>Loading invoices…</QuietState> : invoices.data && !invoices.isError && <InvoiceTable rows={invoices.data} />}
        </Section>
      )}
      {editing && <TermsDialog terms={editing} current={terms.data} close={() => setEditing(null)} />}
    </div>
  );
}

function TermsDialog({ terms, current, close }: { terms: BillingTerms; current?: BillingTerms; close: () => void }) {
  const [arrangement, setArrangement] = useState(terms.arrangement);
  const [currency, setCurrency] = useState(terms.currency);
  const [tax, setTax] = useState(String(terms.tax_bps / 100));
  const [days, setDays] = useState(String(terms.payment_terms_days));
  const [active, setActive] = useState(terms.billing_active);
  const [amounts, setAmounts] = useState<Partial<Record<keyof typeof fees, string>>>(() => Object.fromEntries(
    Object.entries(fees).map(([model, key]) => {
      const amount = terms[key as (typeof fees)[keyof typeof fees]];
      return [model, amount == null ? "" : String(amount / 100)];
    }),
  ));
  const fee = arrangement in fees ? arrangement as keyof typeof fees : null;
  const stale = current && (current.row_version !== terms.row_version || current.is_default !== terms.is_default);
  const write = useOpsMutation((patch: Partial<BillingTerms>) => setBilling(terms.matter_id, patch, terms.row_version));

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !write.isPending) close(); }}>
      <DialogContent>
        <div className="pr-8"><DialogTitle>Billing terms</DialogTitle><DialogDescription className="mt-1">These terms apply to new invoices for this matter.</DialogDescription></div>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (stale || write.isPending) return;
          const result = await write.mutateAsync({
            arrangement, currency: currency.trim().toUpperCase(), tax_bps: toMinor(tax), payment_terms_days: Number(days), billing_active: active,
            ...(fee ? { [fees[fee]]: amounts[fee] ? toMinor(amounts[fee]!) : null } : {}),
          }).catch(() => null);
          if (result) close();
        }}>
          <Field label="Arrangement">{(f) => <select {...f} className={fieldControl} value={arrangement} onChange={(e) => setArrangement(e.target.value as BillingTerms["arrangement"])}>
            {Object.entries(models).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>}</Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Currency">{(f) => <input {...f} required pattern="[A-Za-z]{3}" maxLength={3} className={fieldControl} value={currency} onChange={(e) => setCurrency(e.target.value)} />}</Field>
            {fee && <Field label={`${models[fee]} amount`}>{(f) => <input {...f} type="number" min="0" step="0.01" className={fieldControl} value={amounts[fee] ?? ""}
              onChange={(e) => setAmounts({ ...amounts, [fee]: e.target.value })} />}</Field>}
            <Field label="Tax (%)">{(f) => <input {...f} required type="number" min="0" max="100" step="0.01" className={fieldControl} value={tax} onChange={(e) => setTax(e.target.value)} />}</Field>
            <Field label="Payment terms (days)">{(f) => <input {...f} required type="number" min="0" step="1" className={fieldControl} value={days} onChange={(e) => setDays(e.target.value)} />}</Field>
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Billing active</label>
          {stale && <p role="alert" className="text-sm text-destructive">Billing terms changed. Reopen this form to review the latest terms.</p>}
          <OpsMessage error={write.error} />
          <div className="flex justify-end gap-2"><Button type="button" variant="ghost" disabled={write.isPending} onClick={close}>Cancel</Button>
            <Button disabled={stale || write.isPending}>{write.isPending ? "Saving…" : "Save terms"}</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}


function Milestones({ terms, canAdd, canMark }: { terms: BillingTerms; canAdd: boolean; canMark: boolean }) {
  const [adding, setAdding] = useState(false);
  const [label, setLabel] = useState("");
  const [amount, setAmount] = useState("");
  const create = useOpsMutation(() => addMilestone(terms.matter_id, label.trim(), toMinor(amount)));
  const mark = useOpsMutation((id: string) => reachMilestone(terms.matter_id, id));
  return (
    <div className="space-y-3 border-t border-border pt-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">Milestones</h3>
        {canAdd && <Button size="sm" variant="outline" onClick={() => setAdding((open) => !open)}>{adding ? "Cancel" : "Add milestone"}</Button>}
      </div>
      <OpsMessage error={create.error || mark.error} />
      {adding && <form className="grid items-end gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]" onSubmit={async (e) => {
        e.preventDefault();
        if (create.isPending || !label.trim()) return;
        if (await create.mutateAsync().catch(() => null)) { setAdding(false); setLabel(""); setAmount(""); }
      }}>
        <Field label="Milestone name">{(f) => <input {...f} required maxLength={200} className={fieldControl} value={label} onChange={(e) => setLabel(e.target.value)} />}</Field>
        <Field label={`Amount (${terms.currency})`}>{(f) => <input {...f} required type="number" min="0" step="0.01" className={fieldControl} value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
        <Button size="sm" disabled={create.isPending || !label.trim()}>Save milestone</Button>
      </form>}
      {terms.milestones.length ? <ul className="divide-y divide-border">
        {terms.milestones.map((item) => <li key={item.milestone_id} className="flex flex-wrap items-center gap-2 py-2">
          <strong className="min-w-0 flex-1 break-words">{item.label}</strong>
          {item.amount_minor != null && <span>{money(item.amount_minor, terms.currency)}</span>}
          <Status>{item.status === "invoiced" ? "Invoiced" : item.status === "reached" ? "Reached" : "Pending"}</Status>
          {canMark && item.status === "pending" && <Button size="sm" variant="ghost" disabled={mark.isPending} onClick={() => mark.mutate(item.milestone_id)}>Mark reached</Button>}
        </li>)}
      </ul> : !adding && <p className="text-sm text-muted-foreground">No milestones configured.</p>}
    </div>
  );
}
