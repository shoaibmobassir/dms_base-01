import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { addInvoiceLine, invoiceAction, money, recordPayment, removeInvoiceLine, toMinor, updateInvoice, updateInvoiceLine, useInvoice, useKyc, type Invoice, type InvoiceLine } from "@/api/ops";
import { useConfirm } from "@/components/common/Confirm";
import { Field, fieldControl } from "@/components/common/Field";
import { Action, Icon } from "@/components/common/primitives";
import { Facts, Page, PageBar, Panel, Pill, stageTone, Steps } from "@/components/ops/kit";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { matterPath, OpsMessage, QuietState, useOpsMutation } from "@/components/ops/shared";
import { dateKey, duration } from "@/components/ops/TimeEntryDialog";
import { useApp } from "@/context/AppContext";
import { formatDate, formatDateTime } from "@/lib/format";

type InvoiceCommand = "submit" | "approve" | "send_back" | "send" | "cancel" | "write_off" | "record_payment" | "edit" | "adjust";
const commandLabels: Record<InvoiceCommand, string> = {
  submit: "Submit for review", approve: "Approve", send_back: "Return to draft",
  send: "Mark as sent", cancel: "Cancel invoice", write_off: "Write off balance",
  record_payment: "Record payment", edit: "Edit prebill", adjust: "Add adjustment",
};

const PATH = ["Draft", "Partner review", "Finance review", "Approved", "Sent", "Paid"];
const AT: Record<string, number> = { draft: 0, partner_review: 1, finance_review: 2, approved: 3, sent: 4, part_paid: 4, paid: 6 };

export function InvoicePage() {
  const { id = "" } = useParams();
  const query = useInvoice(id);
  const { identityKey, toast } = useApp();
  const cache = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [line, setLine] = useState<{ row: InvoiceLine; version: number } | null>(null);
  const [selected, setSelected] = useState<{ action: InvoiceCommand; invoice: Invoice } | null>(null);

  if (query.isPending) return <QuietState loading>Loading invoice…</QuietState>;
  if (query.isError) return <OpsMessage error={query.error} onRetry={() => void query.refetch()} />;
  const invoice = query.data;
  const actions = invoice.actions ?? [];
  const mayEdit = actions.includes("edit");
  const paying = params.get("pay") === "1" && actions.includes("record_payment") && !selected;
  const shut = () => { setSelected(null); if (params.get("pay")) setParams((p) => { p.delete("pay"); return p; }, { replace: true }); };
  const apply = (next: Invoice) => {
    cache.setQueryData([identityKey, "ops", "invoice", id], next);
    shut();
    setLine(null);
    toast("Invoice updated");
  };
  const groups = new Map<string, InvoiceLine[]>();
  for (const l of invoice.lines ?? []) {
    const key = l.member_name || (l.kind === "expense" ? "Expenses" : "Fees and adjustments");
    groups.set(key, [...(groups.get(key) ?? []), l]);
  }
  const at = AT[invoice.stage];
  return (
    <Page>
      <div data-testid="invoice-page" className="space-y-4">
        <PageBar title={invoice.invoice_number}
          sub={[invoice.matter?.client_name ?? invoice.client_name, invoice.matter?.title].filter(Boolean).join(" · ")}
          actions={<>
            <Action icon="arrow_back" to="/billing">Billing</Action>
            {(["adjust", "edit", "send_back", "cancel", "write_off", "submit", "approve", "send", "record_payment"] as const)
              .filter((a) => actions.includes(a === "adjust" ? "edit" : a))
              .map((a) => (
                <Button key={a} variant={["record_payment", "submit", "approve", "send"].includes(a) ? "default" : "outline"}
                  onClick={() => setSelected({ action: a, invoice })}>{commandLabels[a]}</Button>
              ))}
          </>} />
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3">
          {at === undefined ? <Pill tone={stageTone(invoice.stage)}>{invoice.stage_label}</Pill> : <Steps steps={PATH} at={at} />}
          <span className="text-[13px] text-muted-foreground">
            {invoice.stage_owner_name && <>With <strong className="text-foreground">{invoice.stage_owner_name}</strong></>}
            {invoice.stage === "part_paid" && <> <Pill tone="info">Part paid</Pill></>}
          </span>
        </div>
        <BillRisks invoice={invoice} />
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_19rem]">
          <div className="min-w-0 space-y-4">
            <Panel title="Prebill" hint={invoice.period_end ? `Work through ${formatDate(invoice.period_end)}` : undefined}>
              {!groups.size ? <QuietState>No invoice lines.</QuietState> : (
                <div className="overflow-x-auto"><table className="ledger">
                  <thead><tr><th>Work</th><th>Date</th><th className="num">Time</th><th className="num">Rate</th><th className="num">Amount</th>{mayEdit && <th aria-label="Line actions" />}</tr></thead>
                  {[...groups].map(([who, rows]) => (
                    <tbody key={who}>
                      <tr><td colSpan={2} className="!bg-paper font-bold">{who}</td>
                        <td className="num !bg-paper font-bold">{rows.some((r) => r.minutes) ? duration(rows.reduce((a, r) => a + (r.minutes ?? 0), 0)) : ""}</td><td className="!bg-paper" />
                        <td className="num !bg-paper font-bold">{money(rows.reduce((a, r) => a + r.amount_minor, 0), invoice.currency)}</td>{mayEdit && <td className="!bg-paper" />}</tr>
                      {rows.map((l) => (
                        <tr key={l.line_id}>
                          <td>{l.description}</td>
                          <td className="whitespace-nowrap">{l.work_date ? formatDate(l.work_date) : "—"}</td>
                          <td className="num">{l.minutes ? duration(l.minutes) : "—"}</td>
                          <td className="num">{l.rate_minor ? money(l.rate_minor, invoice.currency) : "—"}</td>
                          <td className="num">{money(l.amount_minor, invoice.currency)}</td>
                          {mayEdit && <td className="num"><Button size="sm" variant="ghost" aria-label={`Edit line: ${l.description}`} onClick={() => setLine({ row: l, version: invoice.row_version })}><Icon name="edit" style={{ fontSize: 16 }} /></Button></td>}
                        </tr>
                      ))}
                    </tbody>
                  ))}
                </table></div>
              )}
              {invoice.notes && <p className="whitespace-pre-wrap border-t border-border px-3.5 py-3 text-[13px] text-muted-foreground">{invoice.notes}</p>}
            </Panel>
            <Panel title="Approval history">
              {invoice.history?.length ? <ol>{invoice.history.map((h, i) => (
                <li className="flex gap-3 border-b border-border/60 px-3.5 py-2.5 text-[13px] last:border-0" key={i}>
                  <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-wine-fill" />
                  <span className="min-w-0 flex-1"><strong className="capitalize">{h.to_stage.replaceAll("_", " ")}</strong> · {h.actor_name || "System"}{h.note && <span className="block break-words text-muted-foreground">{h.note}</span>}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{formatDateTime(h.at)}</span>
                </li>
              ))}</ol> : <QuietState>No approval activity yet.</QuietState>}
            </Panel>
          </div>
          <aside className="space-y-4">
            <Panel title="Totals">
              <dl className="space-y-1.5 px-3.5 py-3 text-[13px] tabular-nums">
                {([["Professional fees", invoice.fees_minor], ["Expenses", invoice.expenses_minor], ["Discount", -invoice.discount_minor], [`Tax ${invoice.tax_bps / 100}%`, invoice.tax_minor]] as const).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3"><dt className="text-muted-foreground">{k}</dt><dd>{money(v, invoice.currency)}</dd></div>
                ))}
                <div className="flex justify-between gap-3 border-t border-border pt-2 text-base font-bold"><dt>Total</dt><dd>{money(invoice.total_minor, invoice.currency)}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Paid</dt><dd>{money(invoice.paid_minor, invoice.currency)}</dd></div>
                <div className="flex justify-between gap-3 font-bold text-wine"><dt>Balance</dt><dd>{money(invoice.balance_minor, invoice.currency)}</dd></div>
              </dl>
            </Panel>
            <Panel title="Payment">
              <div className="px-3.5 py-3">
                <Facts items={[["Issued", invoice.issued_on ? formatDate(invoice.issued_on) : "Not yet"], ["Due", invoice.due_on ? formatDate(invoice.due_on) : "—"], ["Received", invoice.payments?.length ? `${invoice.payments.length} payment(s)` : "None recorded"]]} />
              </div>
              {invoice.payments?.map((p) => (
                <div className="flex justify-between gap-2 border-t border-border/60 px-3.5 py-2 text-[13px]" key={p.payment_id}>
                  <span className="min-w-0 break-words">{[formatDate(p.received_on), p.method.replaceAll("_", " "), p.reference].filter(Boolean).join(" · ")}</span>
                  <strong className="shrink-0">{money(p.amount_minor, invoice.currency)}</strong>
                </div>
              ))}
              <div className="border-t border-border/60 px-3.5 py-2"><Action to={`${matterPath(invoice.matter_id)}?tab=billing`}>Matter billing</Action></div>
            </Panel>
          </aside>
        </div>
      </div>
      {(selected || paying) && (
        <InvoiceDialog invoice={selected?.invoice ?? invoice} command={selected?.action ?? "record_payment"}
          stale={!!selected && selected.invoice.row_version !== invoice.row_version} close={shut} refresh={() => void query.refetch()} saved={apply} />
      )}
      {line && <InvoiceLineDialog invoice={invoice} line={line.row} version={line.version}
        close={() => setLine(null)} saved={apply} refresh={() => void query.refetch()} />}
    </Page>
  );
}

function InvoiceDialog({ invoice, command, stale, close, refresh, saved }: {
  invoice: Invoice; command: InvoiceCommand; stale: boolean; close: () => void; refresh: () => void; saved: (next: Invoice) => void
}) {
  const [note, setNote] = useState(command === "edit" ? invoice.notes : "");
  const [amount, setAmount] = useState(command === "edit" ? String(invoice.discount_minor / 100) : "");
  const [tax, setTax] = useState(String(invoice.tax_bps / 100));
  const [date, setDate] = useState(dateKey);
  const [method, setMethod] = useState("bank_transfer");
  const [reference, setReference] = useState("");
  const write = useOpsMutation(async () => {
    const id = invoice.invoice_id;
    if (command === "record_payment") return recordPayment(id, { amount_minor: toMinor(amount), received_on: date, method, reference: reference.trim() });
    if (command === "edit") return updateInvoice(id, { discount_minor: toMinor(amount), tax_bps: toMinor(tax), notes: note.trim() }, invoice.row_version);
    if (command === "adjust") return addInvoiceLine(id, note.trim(), toMinor(amount), invoice.row_version);
    return invoiceAction(id, command, note.trim(), invoice.row_version);
  });
  const isPayment = command === "record_payment";
  const isEdit = command === "edit";
  const isAdjustment = command === "adjust";
  const noteRequired = isAdjustment || command === "send_back" || command === "write_off";
  const description = isPayment ? `Outstanding balance is ${money(invoice.balance_minor, invoice.currency)}.` :
    command === "send" ? "Confirm after sending the invoice to the client. This records the issue and due dates." :
    command === "cancel" ? "Time and costs reserved on the invoice will be released." :
    `${invoice.invoice_number} · ${invoice.stage_label}`;

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !write.isPending) close(); }}>
      <DialogContent>
        <div className="pr-8">
          <DialogTitle>{commandLabels[command]}</DialogTitle>
          <DialogDescription className="mt-1">{description}</DialogDescription>
        </div>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (stale || write.isPending || (noteRequired && !note.trim())) return;
          if (isPayment && (toMinor(amount) <= 0 || toMinor(amount) > invoice.balance_minor)) return;
          const next = await write.mutateAsync().catch(() => null);
          if (next) saved(next);
        }}>
          {(isPayment || isEdit || isAdjustment) && (
            <Field label={`${isEdit ? "Discount" : "Amount"} (${invoice.currency})`} hint={isAdjustment ? "Use a negative amount for a credit." : undefined}>
              {(f) => <input {...f} required type="number" step="0.01" min={isAdjustment ? undefined : isPayment ? "0.01" : "0"}
                max={isPayment ? invoice.balance_minor / 100 : undefined} className={fieldControl} value={amount} onChange={(e) => setAmount(e.target.value)} />}
            </Field>
          )}
          {isPayment ? (
            <>
              <Field label="Received on">{(f) => <input {...f} required type="date" className={fieldControl} value={date} onChange={(e) => setDate(e.target.value)} />}</Field>
              <Field label="Payment method">{(f) => <select {...f} className={fieldControl} value={method} onChange={(e) => setMethod(e.target.value)}>
                <option value="bank_transfer">Bank transfer</option><option value="cheque">Cheque</option>
                <option value="upi">UPI</option><option value="card">Card</option><option value="cash">Cash</option>
                <option value="tds_adjustment">TDS adjustment</option><option value="other">Other</option>
              </select>}</Field>
              <Field label="Reference">{(f) => <input {...f} className={fieldControl} value={reference} onChange={(e) => setReference(e.target.value)} />}</Field>
            </>
          ) : (
            <>
              {isEdit && <Field label="Tax (%)">{(f) => <input {...f} required type="number" min="0" max="100" step="0.01" className={fieldControl} value={tax} onChange={(e) => setTax(e.target.value)} />}</Field>}
              <Field label={noteRequired ? isAdjustment ? "Description" : "Reason" : "Notes"}>
                {(f) => <textarea {...f} className={fieldControl} required={noteRequired} value={note} onChange={(e) => setNote(e.target.value)} />}
              </Field>
            </>
          )}
          {stale && <p role="alert" className="text-sm text-destructive">This invoice changed while you were editing. Close this dialog and review the latest invoice.</p>}
          <OpsMessage error={write.error} onRetry={refresh} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close} disabled={write.isPending}>Close</Button>
            <Button disabled={stale || write.isPending} variant={command === "cancel" || command === "write_off" ? "destructive" : "default"}>
              {write.isPending ? "Saving…" : commandLabels[command]}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}


function InvoiceLineDialog({ invoice, line, version, close, saved, refresh }: {
  invoice: Invoice; line: InvoiceLine; version: number; close: () => void; saved: (next: Invoice) => void; refresh: () => void
}) {
  const [description, setDescription] = useState(line.description);
  const [minutes, setMinutes] = useState(String(line.minutes ?? 0));
  const [amount, setAmount] = useState(String(line.amount_minor / 100));
  const confirm = useConfirm();
  const canSetAmount = ["adjustment", "fixed", "success"].includes(line.kind);
  const stale = invoice.row_version !== version || !invoice.actions?.includes("edit");
  const write = useOpsMutation((remove: boolean) =>
    remove ? removeInvoiceLine(invoice.invoice_id, line.line_id, version) : updateInvoiceLine(invoice.invoice_id, line.line_id, {
      description: description.trim(),
      ...(line.kind === "time" ? { minutes: Number(minutes) } : {}),
      ...(canSetAmount ? { amount_minor: toMinor(amount) } : {}),
      row_version: version,
    }),
  );
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !write.isPending) close(); }}>
      <DialogContent>
        <div className="pr-8"><DialogTitle>Edit invoice line</DialogTitle><DialogDescription className="mt-1">{invoice.invoice_number}</DialogDescription></div>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (stale || write.isPending || !description.trim()) return;
          const next = await write.mutateAsync(false).catch(() => null);
          if (next) saved(next);
        }}>
          <Field label="Description">{(f) => <textarea {...f} required className={fieldControl} value={description} onChange={(e) => setDescription(e.target.value)} />}</Field>
          {line.kind === "time" && <Field label="Billable minutes" hint="The invoice uses the rate recorded on this time entry.">
            {(f) => <input {...f} required className={fieldControl} type="number" min="0" max="1440" step="1" value={minutes} onChange={(e) => setMinutes(e.target.value)} />}
          </Field>}
          {canSetAmount && <Field label={`Amount (${invoice.currency})`}>
            {(f) => <input {...f} required className={fieldControl} type="number" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />}
          </Field>}
          {stale && <p role="alert" className="text-sm text-destructive">This invoice changed. Close the form to review the latest lines.</p>}
          <OpsMessage error={write.error} onRetry={refresh} />
          <div className="flex flex-wrap justify-between gap-2">
            <Button type="button" variant="outline" disabled={stale || write.isPending} onClick={async () => {
              if (!await confirm({ title: "Remove this invoice line?", description: "Any time, expense or milestone reserved on this line will be available for billing again.", confirmLabel: "Remove line", destructive: true })) return;
              const next = await write.mutateAsync(true).catch(() => null);
              if (next) saved(next);
            }}>Remove line</Button>
            <div className="flex gap-2">
              <Button type="button" variant="ghost" disabled={write.isPending} onClick={close}>Close</Button>
              <Button disabled={stale || write.isPending}>{write.isPending ? "Saving…" : "Save line"}</Button>
            </div>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** What a partner or finance reviewer must know before this bill goes further: an unopened matter, missing KYC. */
function BillRisks({ invoice }: { invoice: Invoice }) {
  const kyc = useKyc(invoice.client_id ?? "");
  const sentOrLater = ["sent", "part_paid", "paid", "written_off", "cancelled"].includes(invoice.stage);
  const pending = invoice.matter?.status && invoice.matter.status.toLowerCase() === "pending";
  const missing = kyc.data && !kyc.data.complete
    ? (kyc.data.required?.filter((r) => !r.done).map((r) => r.label) ?? kyc.data.missing)
    : [];
  if (sentOrLater || (!pending && !missing.length)) return null;
  return (
    <div className="space-y-2" data-testid="bill-risks">
      {pending && (
        <Banner status="warning" collapsible={false} title="This matter has not opened yet"
          description="Its conflict check or other opening steps are not finished. Bills on a pending matter should wait until it opens."
          endContent={<Link to={`/matters/${invoice.matter_id}`} className="text-[13px] font-medium underline">Open the matter</Link>} />
      )}
      {missing.length > 0 && (
        <Banner status="warning" collapsible={false} title={`Client KYC is incomplete (${missing.length} missing)`}
          description={`Missing: ${missing.join(", ")}. Complete it before the bill is sent.`}
          endContent={invoice.client_id ? <Link to={`/clients/${invoice.client_id}`} className="text-[13px] font-medium underline">Open the client</Link> : undefined} />
      )}
    </div>
  );
}
