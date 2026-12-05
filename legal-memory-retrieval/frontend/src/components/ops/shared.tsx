import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ApiError } from "@/api/client";
import { firmError } from "@/api/firm";
import { money } from "@/api/ops";
import { Icon } from "@/components/common/primitives";
import { Panel, Pill } from "@/components/ops/kit";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";

export function useOpsMutation<T, V>(write: (values: V) => Promise<T>, refresh: string[] = []) {
  const client = useQueryClient();
  const { identityKey } = useApp();
  return useMutation({
    mutationFn: write,
    onSuccess: () => {
      for (const key of ["ops", ...refresh]) void client.invalidateQueries({ queryKey: [identityKey, key] });
    },
  });
}

export function OpsMessage({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  const message = error instanceof ApiError
    ? error.status === 403 ? "You don’t have permission to access this information or make this change." : firmError(error)
    : navigator.onLine ? "The request could not be completed. Check the latest state before retrying." : "You’re offline. Reconnect and try again.";
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-[13px]" role="alert">
      <span>{message}</span>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}>Refresh</Button>}
    </div>
  );
}

export function Section({ title, action, children, className }: { title: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <Panel title={title} action={action} className={className}>{children}</Panel>;
}

export function QuietState({ children, loading = false }: { children: ReactNode; loading?: boolean }) {
  return <p className="px-3.5 py-5 text-[13px] text-muted-foreground" role={loading ? "status" : undefined}>{children}</p>;
}

export function RecordLink({ to, title, detail }: { to: string; title: string; detail?: ReactNode }) {
  return (
    <Link className="group flex min-w-0 items-center justify-between gap-3 border-b border-border/60 px-3.5 py-2.5 last:border-0 hover:bg-wine-soft/40" to={to}>
      <span className="min-w-0">
        <span className="block break-words text-[13px] font-semibold group-hover:text-wine">{title}</span>
        {detail && <span className="block break-words text-xs text-muted-foreground">{detail}</span>}
      </span>
      <Icon name="arrow_forward" className="shrink-0 text-muted-foreground" style={{ fontSize: 16 }} />
    </Link>
  );
}

export function Status({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "warning" | "success" }) {
  return <Pill tone={tone}>{children}</Pill>;
}

export function Totals({ values }: { values?: Record<string, number> }) {
  const entries = Object.entries(values ?? {});
  if (!entries.length) return <span>—</span>;
  return <>{entries.map(([code, value]) => <span className="block" key={code}>{money(value, code)}</span>)}</>;
}

export const matterPath = (id: string) => `/matters/${encodeURIComponent(id)}`;
export const invoicePath = (id: string) => `/billing/invoices/${encodeURIComponent(id)}`;

export const dataTable = "ledger";
export const tableHead = "";
