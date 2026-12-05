/** The MatterOps design kit: one compact vocabulary for every operations screen. */
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { money } from "@/api/ops";
import { Icon } from "@/components/common/primitives";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";
import { TabList, Tab } from "@astryxdesign/core/TabList";
import { Badge } from "@astryxdesign/core/Badge";

export function Page({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return <div className={cn("mx-auto space-y-5", wide ? "max-w-none" : "max-w-[1240px]")}>{children}</div>;
}

export function PageBar({ title, sub, actions, children }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-[22px] font-semibold leading-7 tracking-[-0.015em] text-ink">{title}</h1>
          {sub && <p className="mt-0.5 text-[13px] text-muted-foreground">{sub}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  );
}

export function useTab<T extends string>(all: readonly T[], key = "tab"): [T, (t: T) => void] {
  const [params, setParams] = useSearchParams();
  const raw = params.get(key) as T | null;
  const value = raw && all.includes(raw) ? raw : all[0];
  return [value, (t: T) => setParams((p) => { p.set(key, t); return p; }, { replace: true })];
}

export function Tabs<T extends string>({ items, value, onChange, label }: {
  items: { key: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void; label: string;
}) {
  return (
    <nav aria-label={label}>
      <TabList value={value} onChange={(v) => onChange(v as T)} hasDivider size="sm">
        {items.map((t) => (
          <Tab key={t.key} value={t.key} label={t.label} data-testid={`tab-${t.key}`}
            endContent={t.count ? <Badge variant="neutral" label={String(t.count)} /> : undefined} />
        ))}
      </TabList>
    </nav>
  );
}

export function Panel({ title, hint, action, children, className, testId }: {
  title?: ReactNode; hint?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; testId?: string;
}) {
  return (
    <section data-testid={testId} className={cn("min-w-0 overflow-hidden rounded-[var(--radius-container)] border border-border bg-card", className)}>
      {title && (
        <div className="flex min-h-11 flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2">
          <div className="min-w-0">
            <h2 className="text-[14px] font-semibold text-ink">{title}</h2>
            {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export type Tone = "neutral" | "wine" | "success" | "warning" | "danger" | "info";
const PILL: Record<Tone, string> = {
  neutral: "bg-secondary text-secondary-foreground", wine: "bg-wine-soft text-wine", success: "bg-success-soft text-success-ink",
  warning: "bg-warning-soft text-warning-ink", danger: "bg-destructive/10 text-destructive", info: "bg-info-soft text-info",
};
const BADGE: Record<Tone, "neutral" | "info" | "success" | "warning" | "error" | "pink"> = {
  neutral: "neutral", wine: "pink", success: "success", warning: "warning", danger: "error", info: "info",
};
export function Pill({ tone = "neutral", children, testId }: { tone?: Tone; children: ReactNode; testId?: string }) {
  return <span data-testid={testId} className="inline-flex"><Badge variant={BADGE[tone]} label={children} /></span>;
}

const STAGE_TONE: Record<string, Tone> = {
  draft: "neutral", partner_review: "warning", finance_review: "warning", approved: "info", sent: "wine", part_paid: "info",
  paid: "success", written_off: "danger", cancelled: "neutral", Open: "success", Pending: "warning", "On hold": "neutral", Closed: "neutral",
};
export const stageTone = (s: string): Tone => STAGE_TONE[s] ?? "neutral";

/** One band of figures divided by hairlines; each figure opens the records behind it. */
export function Figures({ items }: { items: { label: string; value: ReactNode; note?: ReactNode; to?: string; tone?: "danger" | "warning" }[] }) {
  return (
    <div className="grid grid-cols-2 overflow-hidden rounded-[var(--radius-container)] border border-border bg-border [gap:1px] max-md:[&>*:last-child:nth-child(odd)]:col-span-2 md:grid-cols-[repeat(auto-fit,minmax(180px,1fr))]">
      {items.map((f) => {
        const body = (
          <>
            <span className="flex items-center justify-between gap-2 text-xs font-semibold text-muted-foreground">
              {f.label}{f.to && <Icon name="chevron_right" className="opacity-0 transition-opacity group-hover:opacity-100" style={{ fontSize: 16 }} />}
            </span>
            <span className={cn("mt-1 block break-words text-[19px] font-semibold leading-7 tabular-nums text-ink",
              f.tone === "danger" && "text-destructive", f.tone === "warning" && "text-warning-ink")}>{f.value}</span>
            {f.note && <span className="mt-0.5 block text-xs text-muted-foreground">{f.note}</span>}
          </>
        );
        return f.to
          ? <Link key={f.label} to={f.to} className="group bg-card px-4 py-3 transition-colors hover:bg-[var(--color-background-muted)]">{body}</Link>
          : <div key={f.label} className="bg-card px-4 py-3">{body}</div>;
      })}
    </div>
  );
}

/** Says which of the four different nothings this is. */
export function Empty({ icon = "inbox", title, children, action }: { icon?: string; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-8 text-center">
      <Icon name={icon} className="text-wine/50" style={{ fontSize: 26 }} />
      <p className="mt-2 text-[13px] font-semibold text-ink">{title}</p>
      {children && <p className="mt-1 max-w-sm text-xs text-muted-foreground">{children}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-3.5" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => <div key={i} className="h-8 animate-pulse rounded bg-secondary/70" />)}
    </div>
  );
}

/** A row of a work queue: what it is, why it matters, and the one thing to do. */
export function QueueRow({ icon, tone = "wine", title, detail, meta, to, onClick, action }: {
  icon: string; tone?: Tone; title: ReactNode; detail?: ReactNode; meta?: ReactNode; to?: string; onClick?: () => void; action?: ReactNode;
}) {
  const body = (
    <>
      <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded", PILL[tone])}><Icon name={icon} style={{ fontSize: 17 }} /></span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-semibold text-ink">{title}</span>
        {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
      </span>
      {meta && <span className="shrink-0 text-right text-xs font-semibold tabular-nums text-foreground">{meta}</span>}
    </>
  );
  const cls = "flex w-full min-w-0 items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-[var(--color-background-muted)]";
  return (
    <li className="flex items-center border-b border-border/60 last:border-0">
      {to ? <Link to={to} className={cls}>{body}</Link> : onClick ? <button type="button" onClick={onClick} className={cls}>{body}</button> : <div className={cls}>{body}</div>}
      {action && <span className="shrink-0 pr-3">{action}</span>}
    </li>
  );
}

export function Drawer({ open, onClose, title, sub, children, footer }: {
  open: boolean; onClose: () => void; title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode;
}) {
  return (
    <Sheet open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 bg-card p-0 sm:max-w-[460px]">
        <div className="border-b border-border px-5 py-3.5 pr-12">
          <SheetTitle className="text-[15px] font-bold text-ink">{title}</SheetTitle>
          <SheetDescription className="text-xs text-muted-foreground">{sub ?? ""}</SheetDescription>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border px-5 py-3">{footer}</div>}
      </SheetContent>
    </Sheet>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(90px,auto)_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {items.map(([k, v]) => (
        <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="min-w-0 break-words font-medium">{v}</dd></div>
      ))}
    </dl>
  );
}

export function Meter({ pct, tone }: { pct: number; tone?: "danger" | "warning" }) {
  return (
    <div className="h-1.5 overflow-hidden rounded-full bg-secondary" role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className={cn("h-full rounded-full", tone === "danger" ? "bg-destructive" : tone === "warning" ? "bg-warning" : "bg-wine-fill")} style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
    </div>
  );
}

/** Where something is in its lifecycle. */
export function Steps({ steps, at }: { steps: string[]; at: number }) {
  return (
    <ol className="flex flex-wrap items-center gap-y-1 text-xs font-semibold">
      {steps.map((s, i) => (
        <li key={s} aria-current={i === at ? "step" : undefined} className="flex items-center">
          {i > 0 && <span className={cn("mx-2 h-px w-5", i <= at ? "bg-wine" : "bg-border")} />}
          <span className={cn("flex items-center gap-1.5", i === at ? "text-wine" : i < at ? "text-foreground" : "text-muted-foreground")}>
            <span className={cn("flex h-4 w-4 items-center justify-center rounded-full border text-[10px]",
              i < at ? "border-wine-fill bg-wine-fill text-white" : i === at ? "border-wine ring-2 ring-wine/20" : "border-border")}>{i < at ? "✓" : ""}</span>
            {s}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** Money by currency, never added across currencies. */
export function totals(values?: Record<string, number>): string {
  const e = Object.entries(values ?? {});
  return e.length ? e.map(([c, v]) => money(v, c)).join(" + ") : money(0);
}

export function Bars({ items }: { items: { label: string; value: number; shown: string; tone?: "danger" | "warning" }[] }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-2 p-3.5">
      {items.map((i) => (
        <li key={i.label} className="grid grid-cols-[110px_1fr_auto] items-center gap-3 text-xs">
          <span className="text-muted-foreground">{i.label}</span>
          <Meter pct={(i.value / max) * 100} tone={i.tone} />
          <span className="min-w-20 text-right font-semibold tabular-nums">{i.shown}</span>
        </li>
      ))}
    </ul>
  );
}
