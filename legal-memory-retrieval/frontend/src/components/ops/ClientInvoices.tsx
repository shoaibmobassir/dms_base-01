/** The commercial side of a client record: money owed, how they pay, KYC and invoices. */
import { useState } from "react";
import { money, setKyc, useInvoices, useKyc, usePaymentBehaviour } from "@/api/ops";
import { fieldControl } from "@/components/common/Field";
import { Icon } from "@/components/common/primitives";
import { Figures, Panel, Pill } from "@/components/ops/kit";
import { OpsMessage, QuietState, useOpsMutation } from "@/components/ops/shared";
import { InvoiceTable } from "@/components/ops/InvoiceTable";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

export function ClientInvoices({ id }: { id: string }) {
  const invoices = useInvoices({ client_id: id });
  const pay = usePaymentBehaviour(id);
  const p = pay.data;
  const cur = p?.currency ?? "INR";
  return (
    <div className="space-y-4" data-testid="client-commercial">
      {p && (
        <Figures items={[
          { label: "Billed this year", value: money(p.billed_this_year_minor, cur) },
          { label: "Outstanding", value: money(p.outstanding_minor, cur) },
          { label: "Overdue", value: money(p.overdue_minor, cur), tone: p.overdue_minor ? "danger" : undefined },
          { label: "Average days to pay", value: p.avg_days_to_pay ?? "—", note: p.avg_delay_days ? `${p.avg_delay_days} days past due on average` : `${p.paid} of ${p.raised} invoices paid` },
        ]} />
      )}
      <Kyc id={id} />
      <Panel title="Invoices">
        <OpsMessage error={invoices.error} onRetry={() => void invoices.refetch()} />
        {invoices.isPending ? <QuietState loading>Loading invoices…</QuietState> : !invoices.isError && invoices.data && <InvoiceTable rows={invoices.data} empty="No invoices for this client yet." />}
      </Panel>
    </div>
  );
}

function Kyc({ id }: { id: string }) {
  const q = useKyc(id);
  const [kind, setKind] = useState("");
  const [value, setValue] = useState("");
  const save = useOpsMutation(() => setKyc(id, { kind, value: value.trim(), verified: true }));
  if (!q.data) return null;   // not this person's to see, or still loading
  return (
    <Panel title="KYC" action={<Pill tone={q.data.complete ? "success" : "warning"}>{q.data.complete ? "Complete" : `${q.data.missing.length} missing`}</Pill>}>
      <ul>
        {q.data.required.map((r) => {
          const item = q.data.items.find((i) => i.kind === r.kind);
          return (
            <li key={r.kind} className="border-b border-border/60 px-3.5 py-2 text-[13px] last:border-0">
              <div className="flex items-center gap-2">
                <Icon name={r.done ? "check_circle" : "radio_button_unchecked"} className={r.done ? "text-success" : "text-muted-foreground"} style={{ fontSize: 17 }} />
                <span className="font-semibold">{r.label}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground">{item?.value}{item?.expires_on ? ` · expires ${formatDate(item.expires_on)}` : ""}</span>
                {!r.done && <Button size="sm" variant="ghost" onClick={() => { setKind(r.kind); setValue(item?.value ?? ""); }}>Add</Button>}
              </div>
              {kind === r.kind && (
                <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (value.trim()) save.mutate(undefined, { onSuccess: () => setKind("") }); }}>
                  <input autoFocus aria-label={`${r.label} reference`} className={fieldControl} value={value} onChange={(e) => setValue(e.target.value)} placeholder="Number or reference you have checked" />
                  <Button size="sm" disabled={!value.trim() || save.isPending}>Save as verified</Button>
                </form>
              )}
            </li>
          );
        })}
      </ul>
      <OpsMessage error={save.error} />
    </Panel>
  );
}
