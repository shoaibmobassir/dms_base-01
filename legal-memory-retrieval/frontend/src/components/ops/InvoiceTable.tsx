import { useNavigate, Link } from "react-router-dom";
import { money, type Invoice } from "@/api/ops";
import { Empty, Pill, stageTone } from "@/components/ops/kit";
import { invoicePath } from "@/components/ops/shared";
import { formatDate } from "@/lib/format";

export function InvoiceTable({ rows, empty = "No invoices match this view." }: { rows: Invoice[]; empty?: string }) {
  const navigate = useNavigate();
  if (!rows.length) return <Empty icon="receipt_long" title={empty} />;
  return (
    <div className="relative max-w-full overflow-x-auto">
      <table className="ledger">
        <thead><tr><th scope="col">Invoice</th><th scope="col">Client and matter</th><th scope="col">Stage</th><th scope="col">With</th><th scope="col">Due</th><th scope="col" className="num">Total</th><th scope="col" className="num">Balance</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.invoice_id} data-click onClick={() => navigate(invoicePath(r.invoice_id))}>
              <td className="whitespace-nowrap"><Link onClick={(e) => e.stopPropagation()} to={invoicePath(r.invoice_id)} className="font-mono-id font-semibold text-wine hover:underline">{r.invoice_number}</Link></td>
              <td><span className="font-semibold">{r.client_name ?? "—"}</span><span className="block text-xs text-muted-foreground">{r.matter_title}</span></td>
              <td><Pill tone={stageTone(r.stage)}>{r.stage_label}</Pill></td>
              <td>{r.stage_owner_name || "—"}</td>
              <td className="whitespace-nowrap">{r.due_on ? formatDate(r.due_on) : "—"}{!!r.days_overdue && r.days_overdue > 0 && <span className="block text-xs font-semibold text-destructive">{r.days_overdue}d overdue</span>}</td>
              <td className="num">{money(r.total_minor, r.currency)}</td>
              <td className="num font-semibold">{money(r.balance_minor, r.currency)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
