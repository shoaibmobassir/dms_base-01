/** Billing: prebills moving through approval, and the revenue still sitting as unbilled work. */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { can, useMyAccess } from "@/api/access";
import { draftInvoice, money, useInvoices, useUnbilled, type Unbilled } from "@/api/ops";
import { PaymentsPage } from "@/pages/PaymentsPage";
import { Bars, Empty, Figures, Loading, Page, PageBar, Panel, Pill, stageTone, Tabs, totals, useTab } from "@/components/ops/kit";
import { InvoiceTable } from "@/components/ops/InvoiceTable";
import { invoicePath, matterPath, OpsMessage, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

const PIPE = [["draft", "Draft"], ["partner_review", "Partner review"], ["finance_review", "Finance review"], ["approved", "Ready to send"]] as const;
const ageDays = (d: string) => Math.max(0, Math.round((Date.now() - new Date(`${d}T00:00:00`).getTime()) / 86_400_000));

export function BillingPage() {
  const access = useMyAccess();
  const [tab, setTab] = useTab(["queue", "unbilled", "all", "payments"] as const);
  const invoices = useInvoices();
  const unbilled = useUnbilled(!can(access.data, "ops.firm_view"));
  const inProgress = (invoices.data ?? []).filter((i) => PIPE.some(([s]) => s === i.stage));
  return (
    <Page>
      <PageBar title="Billing" sub="Bills to approve, work not yet billed, and money owed to the firm">
        <div className="mt-3"><Tabs label="Billing views" value={tab} onChange={setTab} items={[
          { key: "queue", label: "In approval", count: inProgress.length },
          { key: "unbilled", label: "Unbilled work", count: unbilled.data?.items.length },
          { key: "all", label: "All bills" },
          { key: "payments", label: "Payments" },
        ]} /></div>
      </PageBar>
      <OpsMessage error={invoices.error || unbilled.error} onRetry={() => { void invoices.refetch(); void unbilled.refetch(); }} />
      {tab === "queue" && (invoices.isPending ? <Panel><Loading /></Panel> : (
        <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-4">
          {PIPE.map(([stage, label]) => {
            const mine = inProgress.filter((i) => i.stage === stage);
            const sum = mine.reduce<Record<string, number>>((a, i) => ({ ...a, [i.currency]: (a[i.currency] ?? 0) + i.total_minor }), {});
            return (
              <section key={stage} aria-label={label} className="rounded-lg border border-border bg-paper p-2">
                <div className="flex items-baseline justify-between px-1.5 pb-2 pt-1">
                  <h2 className="text-[13px] font-bold text-ink">{label} <span className="text-muted-foreground">{mine.length}</span></h2>
                  <span className="text-xs font-semibold tabular-nums text-muted-foreground">{mine.length ? totals(sum) : ""}</span>
                </div>
                <div className="space-y-2">
                  {mine.map((i) => (
                    <Link key={i.invoice_id} to={invoicePath(i.invoice_id)} className="block rounded-md border border-border bg-card p-3 hover:border-wine/40">
                      <span className="block text-[13px] font-semibold text-ink">{i.client_name}</span>
                      <span className="block truncate text-xs text-muted-foreground">{i.matter_title}</span>
                      <span className="mt-2 flex items-center justify-between gap-2"><strong className="text-sm tabular-nums">{money(i.total_minor, i.currency)}</strong>
                        <Pill tone={stageTone(i.stage)}>{i.stage_owner_name ?? "Unassigned"}</Pill></span>
                    </Link>
                  ))}
                  {!mine.length && <p className="rounded-md border border-dashed border-border px-3 py-6 text-center text-xs text-muted-foreground">Empty</p>}
                </div>
              </section>
            );
          })}
        </div>
      ))}
      {tab === "unbilled" && (unbilled.isPending ? <Panel><Loading /></Panel> : unbilled.data && <Recovery data={unbilled.data} canDraft={can(access.data, "billing.manage")} />)}
      {tab === "payments" && <PaymentsPage embedded />}
      {tab === "all" && <Panel>{invoices.isPending ? <Loading /> : <InvoiceTable rows={invoices.data ?? []} empty="No invoices have been drafted yet." />}</Panel>}
    </Page>
  );
}

function Recovery({ data, canDraft }: { data: Unbilled; canDraft: boolean }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState("");
  const draft = useOpsMutation((matterId: string) => draftInvoice(matterId));
  if (!data.items.length) return <Panel><Empty icon="savings" title="No unbilled work on hourly or capped matters">Fixed fee, retainer and milestone matters bill from their own terms, on the matter’s Billing tab.</Empty></Panel>;
  const bucket = (d: number) => d <= 30 ? 0 : d <= 60 ? 1 : d <= 90 ? 2 : 3;
  const main = Object.keys(data.total_by_currency)[0];
  const sums = [0, 0, 0, 0];
  data.items.filter((i) => i.currency === main).forEach((i) => { sums[bucket(ageDays(i.oldest))] += i.value_minor; });
  return (
    <>
      <Figures items={[
        { label: "Unbilled value", value: totals(data.total_by_currency), note: "At the rates recorded; not yet agreed or invoiced" },
        { label: `Older than ${data.older_than_days} days`, value: totals(data.stale_by_currency), tone: "warning" },
        { label: "Matters", value: data.items.length },
      ]} />
      <Panel title="By age of the oldest entry" hint={Object.keys(data.total_by_currency).length > 1 ? `${main} only` : undefined}>
        <Bars items={["0–30 days", "31–60 days", "61–90 days", "Over 90 days"].map((label, i) => ({ label, value: sums[i], shown: money(sums[i], main), tone: i >= 2 ? "danger" as const : i === 1 ? "warning" as const : undefined }))} />
      </Panel>
      <OpsMessage error={draft.error} />
      <Panel title="Matters to bill">
        <div className="overflow-x-auto"><table className="ledger">
          <thead><tr><th>Matter</th><th>Terms</th><th>Oldest</th><th className="num">Hours</th><th className="num">Value</th><th /></tr></thead>
          <tbody>{data.items.map((m) => (
            <tr key={m.matter_id}>
              <td><Link to={`${matterPath(m.matter_id)}?tab=billing`} className="font-semibold hover:text-wine">{m.client_name ?? m.title}</Link><span className="block text-xs text-muted-foreground">{m.title}</span></td>
              <td className="capitalize">{m.arrangement}</td>
              <td className="whitespace-nowrap">{formatDate(m.oldest)} <Pill tone={ageDays(m.oldest) > 60 ? "danger" : ageDays(m.oldest) > 30 ? "warning" : "neutral"}>{ageDays(m.oldest)}d</Pill></td>
              <td className="num">{m.hours}</td>
              <td className="num font-bold">{money(m.value_minor, m.currency)}</td>
              <td className="num">{canDraft && <Button size="sm" disabled={!!busy} onClick={async () => {
                setBusy(m.matter_id);
                const inv = await draft.mutateAsync(m.matter_id).catch(() => null);
                setBusy("");
                if (inv) navigate(invoicePath(inv.invoice_id));
              }}>{busy === m.matter_id ? "Drafting…" : "Draft prebill"}</Button>}</td>
            </tr>))}</tbody>
        </table></div>
      </Panel>
    </>
  );
}
