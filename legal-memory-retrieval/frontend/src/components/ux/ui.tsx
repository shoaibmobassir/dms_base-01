/**
 * Precentis page vocabulary on Astryx. Every rebuilt screen uses these so a title, a section and a figure look the
 * same everywhere. Components come from Astryx; this file only fixes how they are combined.
 */
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Heading } from "@astryxdesign/core/Heading";
import { Text } from "@astryxdesign/core/Text";
import { Skeleton } from "@astryxdesign/core/Skeleton";
import { cn } from "@/lib/utils";

/** The top of a page: title, one line of context, the page's actions, then optional tabs or filters. */
export function PageTitle({ title, sub, actions, children, testId }: {
  title: ReactNode; sub?: ReactNode; actions?: ReactNode; children?: ReactNode; testId?: string;
}) {
  return (
    <header className="mb-6" data-testid={testId}>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 basis-full sm:basis-auto sm:flex-1">
          <Heading level={1} xstyle={undefined}>
            <span className="text-[22px] font-semibold leading-7 tracking-[-0.015em]">{title}</span>
          </Heading>
          {sub && <div className="mt-1 text-[13px] leading-5 text-[var(--color-text-secondary)]">{sub}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children && <div className="mt-4">{children}</div>}
    </header>
  );
}

/** A section heading inside a page: a name, an optional count, and one link or action on the right. */
export function SectionHead({ title, count, action, hint, id }: {
  title: ReactNode; count?: number; action?: ReactNode; hint?: ReactNode; id?: string;
}) {
  return (
    <div className="mb-2 flex items-end justify-between gap-3">
      <div className="min-w-0">
        <h2 id={id} className="flex items-baseline gap-2 text-[14px] font-semibold leading-5 text-[var(--color-text-primary)]">
          {title}
          {count != null && count > 0 && <span className="text-[13px] font-normal tabular-nums text-[var(--color-text-secondary)]">{count}</span>}
        </h2>
        {hint && <p className="text-[12px] leading-4 text-[var(--color-text-secondary)]">{hint}</p>}
      </div>
      {action}
    </div>
  );
}

/** A quiet "See all" style link used beside section heads. */
export function MoreLink({ to, children, testId }: { to: string; children: ReactNode; testId?: string }) {
  return (
    <Link to={to} data-testid={testId} className="whitespace-nowrap text-[13px] font-medium text-[var(--color-text-accent)] hover:underline">
      {children}
    </Link>
  );
}

/** A bordered block that holds rows (a list or table). Not a card grid: one block per section. */
export function Block({ children, className, testId }: { children: ReactNode; className?: string; testId?: string }) {
  return (
    <div data-testid={testId} className={cn("overflow-hidden rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)]", className)}>
      {children}
    </div>
  );
}

/** Row skeletons while a block loads. */
export function RowsLoading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="space-y-1.5">
          <Skeleton height={12} width={`${60 + ((i * 17) % 30)}%`} index={i} />
          <Skeleton height={10} width={`${30 + ((i * 11) % 25)}%`} index={i} />
        </div>
      ))}
    </div>
  );
}

/** A plain sentence when a block has nothing to show, with what to do next. */
export function Quiet({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-5">
      <Text type="supporting" color="secondary">{children}</Text>
      {action}
    </div>
  );
}

/** A figure that opens its records: label, value, one line of context. Used in a single row, never as a card grid. */
export function Figure({ label, value, note, to, tone, testId }: {
  label: string; value: ReactNode; note?: ReactNode; to?: string; tone?: "danger" | "warning"; testId?: string;
}) {
  const body = (
    <>
      <span className="block text-[12px] font-medium text-[var(--color-text-secondary)]">{label}</span>
      <span className={cn("mt-0.5 block text-[18px] font-semibold tabular-nums leading-6",
        tone === "danger" ? "text-[var(--color-text-error)]" : tone === "warning" ? "text-[var(--color-text-warning)]" : "text-[var(--color-text-primary)]")}>
        {value}
      </span>
      {note && <span className="block truncate text-[12px] text-[var(--color-text-secondary)]">{note}</span>}
    </>
  );
  const cls = "block min-w-0 px-4 py-3";
  return to ? (
    <Link to={to} data-testid={testId} className={cn(cls, "transition-colors hover:bg-[var(--color-background-muted)]")}>{body}</Link>
  ) : (
    <div data-testid={testId} className={cls}>{body}</div>
  );
}

/** Figures side by side in one bordered band, divided by hairlines. */
export function FigureRow({ children }: { children: ReactNode }) {
  return (
    <Block>
      <div className="grid grid-cols-2 divide-x divide-y divide-[var(--color-border)] sm:grid-cols-[repeat(auto-fit,minmax(150px,1fr))] sm:divide-y-0">
        {children}
      </div>
    </Block>
  );
}

/** Fixed pixel width for an Astryx Table column. */
export const px = (value: number) => ({ type: "pixel" as const, value });
