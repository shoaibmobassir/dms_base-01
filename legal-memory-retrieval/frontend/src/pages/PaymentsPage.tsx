/** Payments: what is owed, how old it is, who to chase, and reminders waiting for approval. */
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { can, useMyAccess } from "@/api/access";
import { decideReminder, money, useReceivables, useReminderDrafts, type ReminderDraft } from "@/api/ops";
import { fieldControl } from "@/components/common/Field";
import { Bars, Drawer, Empty, Figures, Loading, Page, PageBar, Panel, Pill, Tabs, totals, useTab } from "@/components/ops/kit";
import { invoicePath, OpsMessage, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

const BUCKET: Record<string, string> = { current: "Not yet due", "1-30": "1–30 days over", "31-60": "31–60 days over", "61-90": "61–90 days over", "90+": "Over 90 days" };

export function PaymentsPage({ embedded = false }: { embedded?: boolean } = {}) {
  const access = useMyAccess();
  const finance = can(access.data, "finance.manage");
  const rec = useReceivables(false);
  const reminders = useReminderDrafts(finance);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const overdueOnly = params.get("show") === "overdue";
  const [tab, setTab] = useTab(["collect", "reminders"] as const, embedded ? "view" : "tab");
  const [open, setOpen] = useState<ReminderDraft | null>(null);
  const rows = (rec.data?.items ?? []).filter((i) => !overdueOnly || i.overdue).sort((a, b) => (b.days_overdue ?? -999) - (a.days_overdue ?? -999));
  const currencies = Object.keys(rec.data?.aging ?? {});
  const soon = (rec.data?.items ?? []).filter((i) => i.due_in_days != null && i.due_in_days <= 7)
    .reduce<Record<string, number>>((a, i) => ({ ...a, [i.currency]: (a[i.currency] ?? 0) + i.balance_minor }), {});

  return (
    <Page>
      {embedded ? (finance && <div className="mb-3"><Tabs label="Payment views" value={tab} onChange={setTab} items={finance
          ? [{ key: "collect", label: "Collections" }, { key: "reminders", label: "Reminders to approve", count: reminders.data?.length }]
          : [{ key: "collect", label: "Collections" }]} /></div>) : (
      <PageBar title="Payments" sub={rec.data ? (rec.data.scope === "firm" ? "Receivables across the firm" : "Receivables on matters you lead") : "Receivables"}>
        <div className="mt-3"><Tabs label="Payment views" value={tab} onChange={setTab} items={finance
          ? [{ key: "collect", label: "Collections" }, { key: "reminders", label: "Reminders to approve", count: reminders.data?.length }]
          : [{ key: "collect", label: "Collections" }]} /></div>
      </PageBar>
      )}
      <OpsMessage error={rec.error} onRetry={() => void rec.refetch()} />
      {tab === "reminders" && finance ? (
        <Panel title="Client reminders" hint="Drafted by the escalation rules. Nothing reaches a client until you approve it.">
          {reminders.isPending ? <Loading /> : !reminders.data?.length ? <Empty icon="mark_email_read" title="No reminder is waiting" /> : (
            <ul>{reminders.data.map((d) => (
              <li key={d.draft_id} className="border-b border-border/60 last:border-0">
                <button type="button" className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left hover:bg-wine-soft/40" onClick={() => setOpen(d)}>
                  <span className="min-w-0"><span className="block truncate text-[13px] font-semibold">{d.subject}</span><span className="block text-xs text-muted-foreground">{d.to_email || "No billing email on the client"}</span></span>
                  <Pill tone="warning">Review</Pill>
                </button>
              </li>))}</ul>
          )}
        </Panel>
      ) : rec.isPending ? <Panel><Loading rows={6} /></Panel> : rec.data && (
        <>
          <Figures items={[
            { label: "Outstanding", value: totals(rec.data.outstanding_by_currency) },
            { label: "Overdue", value: totals(rec.data.overdue_by_currency), tone: Object.keys(rec.data.overdue_by_currency).length ? "danger" : undefined },
            { label: "Due within 7 days", value: totals(soon) },
            { label: "Open invoices", value: rec.data.items.length },
          ]} />
          {currencies.map((c) => (
            <Panel key={c} title={`Ageing (${c})`}>
              <Bars items={Object.keys(BUCKET).map((k) => ({ label: BUCKET[k], value: rec.data.aging[c][k] ?? 0, shown: money(rec.data.aging[c][k] ?? 0, c), tone: k === "61-90" || k === "90+" ? "danger" as const : k === "31-60" ? "warning" as const : undefined }))} />
            </Panel>
          ))}
          <Panel title="Collection priorities" hint="Most overdue first. Recording a payment needs an amount, date and reference."
            action={<label className="flex items-center gap-2 text-xs font-semibold"><input type="checkbox" checked={overdueOnly} onChange={(e) => setParams((p) => { if (e.target.checked) p.set("show", "overdue"); else p.delete("show"); return p; }, { replace: true })} />Overdue only</label>}>
            {!rows.length ? <Empty icon="payments" title={overdueOnly ? "No invoice is overdue" : "No invoice is outstanding"} /> : (
              <div className="overflow-x-auto"><table className="ledger">
                <thead><tr><th>Client</th><th>Invoice</th><th>Due</th><th>Status</th><th className="num">Balance</th><th /></tr></thead>
                <tbody>{rows.map((i) => (
                  <tr key={i.invoice_id} data-click onClick={() => navigate(invoicePath(i.invoice_id))}>
                    <td><span className="font-semibold">{i.client_name}</span><span className="block text-xs text-muted-foreground">{i.matter_title}</span></td>
                    <td><Link onClick={(e) => e.stopPropagation()} to={invoicePath(i.invoice_id)} className="font-mono-id text-wine hover:underline">{i.invoice_number}</Link></td>
                    <td className="whitespace-nowrap">{formatDate(i.due_on)}</td>
                    <td>{i.overdue ? <Pill tone="danger">{i.days_overdue}d overdue</Pill> : <Pill>{i.due_in_days === 0 ? "Due today" : `Due in ${i.due_in_days}d`}</Pill>}{i.paid_minor > 0 && <> <Pill tone="info">Part paid</Pill></>}</td>
                    <td className="num font-bold">{money(i.balance_minor, i.currency)}</td>
                    <td className="num">{finance && <Button size="sm" variant="outline" onClick={(e) => { e.stopPropagation(); navigate(`${invoicePath(i.invoice_id)}?pay=1`); }}>Record payment</Button>}</td>
                  </tr>))}</tbody>
              </table></div>
            )}
          </Panel>
        </>
      )}
      {open && <Reminder draft={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

function Reminder({ draft, onClose }: { draft: ReminderDraft; onClose: () => void }) {
  const [to, setTo] = useState(draft.to_email);
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const { toast } = useApp();
  const decide = useOpsMutation((d: "approve" | "discard") => decideReminder(draft.draft_id, d, subject, body, to));
  const act = (d: "approve" | "discard") => decide.mutate(d, { onSuccess: () => { toast(d === "approve" ? "Reminder approved" : "Reminder discarded"); onClose(); } });
  return (
    <Drawer open onClose={onClose} title="Review reminder" sub="Edit before approving" footer={<>
      <Button variant="ghost" disabled={decide.isPending} onClick={() => act("discard")}>Discard</Button>
      <Button disabled={decide.isPending || !to.includes("@")} onClick={() => act("approve")}>Approve</Button>
    </>}>
      <div className="space-y-3 text-xs font-semibold text-muted-foreground">
        <label className="block">To<input type="email" className={`${fieldControl} mt-1 font-normal`} value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <label className="block">Subject<input className={`${fieldControl} mt-1 font-normal`} value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
        <label className="block">Message<textarea className={`${fieldControl} mt-1 min-h-64 font-normal`} value={body} onChange={(e) => setBody(e.target.value)} /></label>
        <OpsMessage error={decide.error} />
      </div>
    </Drawer>
  );
}
