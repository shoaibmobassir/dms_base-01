/**
 * React renderers for the MatterOps OpenUI library (schema in ./schema.ts). Components only display; buttons raise a
 * "precentis" action with {op, target}, which OpsCanvas confirms and performs through the normal API.
 */
import { createLibrary, defineComponent, useIsStreaming, useTriggerAction, type ComponentRenderProps } from "@openuidev/react-lang";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Icon } from "@/components/common/primitives";
import { specs, ROOT } from "./schema";

type P<K extends keyof typeof specs> = ComponentRenderProps<Record<string, any>> & { __k?: K };

const TONE: Record<string, string> = {
  neutral: "text-[var(--color-text-primary)]", muted: "text-[var(--color-text-secondary)]", success: "text-[var(--color-text-success)]",
  warning: "text-[var(--color-text-warning)]", danger: "text-[var(--color-text-error)]",
};

function Box({ children, className, testId }: { children: ReactNode; className?: string; testId?: string }) {
  return <div data-testid={testId} className={cn("rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)] p-4", className)}>{children}</div>;
}

function Chips({ items, tone }: { items?: string[]; tone?: string }) {
  if (!items?.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map((t) => (
        <span key={t} className={cn("rounded-full border border-border bg-secondary px-2 py-0.5 text-xs", tone)}>{t}</span>
      ))}
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-sm">{children}</div>
    </div>
  );
}

function ActionButtonView({ props }: P<"ActionButton">) {
  const trigger = useTriggerAction();
  const streaming = useIsStreaming();
  return (
    <button
      type="button"
      disabled={streaming}
      data-testid={`ops-action-${props.op}`}
      onClick={() => trigger(props.label, undefined, { type: "precentis", params: { op: props.op, target: props.target, label: props.label } })}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-semibold transition disabled:opacity-50",
        props.primary ? "bg-primary text-primary-foreground hover:opacity-90" : "border border-border bg-card hover:bg-secondary",
      )}
    >
      {props.label}
    </button>
  );
}

/** A table whose rows can open their record (in-app paths only, as an open_link action). */
function TableView({ props }: P<"Table">) {
  const trigger = useTriggerAction();
  const links = (props.rowLinks ?? []) as string[];
  const open = (to?: string) => to && to.startsWith("/") && !to.startsWith("//") && trigger("Open", undefined, { type: "precentis", params: { op: "open_link", target: to } });
  return (
    <div className="overflow-x-auto rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)]">
      <table className="w-full text-[13px]">
        {props.caption && <caption className="px-3 py-2 text-left text-xs text-muted-foreground">{props.caption}</caption>}
        <thead className="border-b border-[var(--color-border)] text-left text-xs text-[var(--color-text-secondary)]">
          <tr>{(props.columns as string[]).map((c) => <th key={c} className="px-3 py-2 font-semibold">{c}</th>)}</tr>
        </thead>
        <tbody>
          {(props.rows as string[][]).map((r, i) => (
            <tr key={i} className={cn("border-t border-[var(--color-border)]", links[i] && "cursor-pointer hover:bg-[var(--color-background-muted)]")}
              onClick={() => open(links[i])}>
              {r.map((c, j) => (
                <td key={j} className="px-3 py-2 tabular-nums">
                  {j === 0 && links[i]
                    ? <button type="button" className="text-left font-medium text-[var(--color-text-accent)] hover:underline" onClick={(e) => { e.stopPropagation(); open(links[i]); }}>{c}</button>
                    : c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DeadlineView({ props }: P<"DeadlineAlert">) {
  const trigger = useTriggerAction();
  const late = props.daysLeft < 0;
  const body = (
    <>
      <span className="min-w-0"><b className="font-medium">{props.label}</b> <span className="text-[var(--color-text-secondary)]">· {props.matter}{props.kind ? ` · ${props.kind}` : ""}</span></span>
      <span className={cn("shrink-0 tabular-nums", late && "font-semibold text-[var(--color-text-error)]")}>
        {props.due} ({late ? `missed, ${-props.daysLeft} days ago` : props.daysLeft === 0 ? "today" : `in ${props.daysLeft} days`})
      </span>
    </>
  );
  const cls = cn("flex w-full items-center justify-between gap-3 rounded-[var(--radius-element)] border px-3 py-2 text-left text-sm",
    late ? "border-[var(--color-border-error)] bg-[var(--color-error-muted)]" : props.daysLeft <= 7 ? "border-[var(--color-border-warning)] bg-[var(--color-warning-muted)]" : "border-[var(--color-border)]");
  return props.matterId ? (
    <button type="button" className={cn(cls, "hover:brightness-[0.98]")} data-testid="openui-deadline"
      onClick={() => trigger("Open matter", undefined, { type: "precentis", params: { op: "open_link", target: `/matters/${props.matterId}?tab=deadlines` } })}>{body}</button>
  ) : <div className={cls} data-testid="openui-deadline">{body}</div>;
}

const renderers: Record<keyof typeof specs, (p: P<any>) => ReactNode> = {
  Stack: ({ props, renderNode }) => <div className="flex flex-col gap-3">{renderNode(props.children)}</div>,
  Heading: ({ props }) => (props.level ?? 2) <= 1
    ? <h2 className="text-[17px] font-semibold tracking-[-0.01em]">{props.text}</h2>
    : <h3 className="text-[15px] font-semibold">{props.text}</h3>,
  Note: ({ props }) => <p className={cn("text-[14px] leading-6", TONE[props.tone ?? "neutral"])}>{props.text}</p>,
  Bullets: ({ props }) => {
    const L = props.ordered ? "ol" : "ul";
    return (
      <L className={cn("space-y-1 pl-5 text-[14px] leading-6", props.ordered ? "list-decimal" : "list-disc")}>
        {(props.items as string[]).map((t, i) => <li key={i}>{t}</li>)}
      </L>
    );
  },
  CheckItem: ({ props }) => (
    <li className="flex gap-3 border-t border-[var(--color-border)] px-3 py-2 first:border-t-0">
      <span aria-hidden className={cn("mt-0.5 grid size-4 shrink-0 place-items-center rounded border text-[10px] font-bold",
        props.done ? "border-[var(--color-accent)] bg-[var(--color-accent)] text-[var(--color-on-accent)]" : "border-[var(--color-border-emphasized)]")}>
        {props.done ? "✓" : ""}
      </span>
      <span className="min-w-0 text-[14px] leading-5">
        <span className={cn(props.done && "text-[var(--color-text-secondary)] line-through")}>{props.text}</span>
        <span className="sr-only">{props.done ? " (done)" : " (to do)"}</span>
        {props.detail && <span className="block text-[12.5px] text-[var(--color-text-secondary)]">{props.detail}</span>}
      </span>
    </li>
  ),
  Checklist: ({ props, renderNode }) => (
    <ul data-testid="openui-checklist" className="overflow-hidden rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)]">
      {renderNode(props.items)}
    </ul>
  ),
  TimelineEvent: ({ props }) => (
    <li className="relative pb-4 pl-5 last:pb-0">
      <span aria-hidden className="absolute left-0 top-1.5 size-2 rounded-full bg-[var(--color-accent)]" />
      <span aria-hidden className="absolute bottom-0 left-[3.5px] top-4 w-px bg-[var(--color-border)] [li:last-child>&]:hidden" />
      <div className="text-[12px] font-semibold tabular-nums text-[var(--color-text-accent)]">{props.date}</div>
      <div className="text-[14px] font-medium leading-5">{props.title}</div>
      {props.detail && <div className="text-[13px] leading-5 text-[var(--color-text-secondary)]">{props.detail}</div>}
    </li>
  ),
  Timeline: ({ props, renderNode }) => <ol data-testid="openui-timeline" className="pl-1">{renderNode(props.events)}</ol>,
  Facts: ({ props }) => (
    <dl data-testid="openui-facts" className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-1.5 rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)] px-4 py-3 text-[14px]">
      {(props.pairs as string[][]).map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-[var(--color-text-secondary)]">{k}</dt>
          <dd className="min-w-0">{v}</dd>
        </div>
      ))}
    </dl>
  ),
  Columns: ({ props, renderNode }) => (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-[repeat(auto-fit,minmax(200px,1fr))]">
      {(props.children as unknown[]).map((c, i) => (
        <div key={i} className="min-w-0 rounded-[var(--radius-container)] border border-[var(--color-border)] bg-[var(--color-background-card)] p-3">{renderNode(c)}</div>
      ))}
    </div>
  ),
  Stat: ({ props }) => (
    <div className="min-w-[8rem] flex-1 rounded-[var(--radius-element)] border border-[var(--color-border)] bg-[var(--color-background-card)] px-3 py-2">
      <div className="text-xs text-muted-foreground">{props.label}</div>
      <div className={cn("mt-0.5 text-lg font-semibold tabular-nums", TONE[props.tone ?? "neutral"])}>{props.value}</div>
      {props.hint && <div className="text-xs text-muted-foreground">{props.hint}</div>}
    </div>
  ),
  StatRow: ({ props, renderNode }) => <div className="flex flex-wrap gap-2">{renderNode(props.stats)}</div>,
  Table: TableView,
  ActionButton: ActionButtonView,
  DraftMatterCard: ({ props, renderNode }) => (
    <Box testId="openui-draft-matter">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Draft matter</div>
          <div className="mt-1 text-lg font-semibold">{props.title}</div>
        </div>
        {props.codePreview && <span className="rounded bg-secondary px-2 py-1 font-mono text-xs" title="Provisional: fixed when opened">{props.codePreview}</span>}
      </div>
      <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Field label="Client">
          {props.client}{" "}
          <span className={cn("ml-1 rounded px-1.5 text-[11px]", props.clientStatus === "existing" ? "bg-[var(--color-success-muted)] text-[var(--color-on-success-muted)]" : "bg-[var(--color-warning-muted)] text-[var(--color-on-warning-muted)]")}>
            {props.clientStatus === "existing" ? "existing client" : props.clientStatus === "new" ? "new client" : "who?"}
          </span>
        </Field>
        <Field label="Practice">{props.practiceArea}</Field>
        <Field label="Type">{props.matterType}</Field>
        <Field label="Lead">{props.lead || "you"}</Field>
        {props.billing && <Field label="Billing">{props.billing}</Field>}
        {props.opposing?.length ? <Field label="Other side"><Chips items={props.opposing} /></Field> : null}
        {props.team?.length ? <Field label="Team"><Chips items={props.team} /></Field> : null}
      </div>
      {props.missing?.length ? (
        <p className="mt-3 text-sm text-[var(--color-text-warning)]">Still needed: {(props.missing as string[]).map((m) => m.replace("_", " ")).join(", ")}</p>
      ) : null}
      {props.actions?.length ? <div className="mt-4 flex flex-wrap gap-2">{renderNode(props.actions)}</div> : null}
    </Box>
  ),
  ClientMatchBanner: ({ props }) => {
    const trigger = useTriggerAction();
    return (
      <Box className="border-[var(--color-border-success)] bg-[var(--color-success-muted)]" testId="openui-client-banner">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-semibold">{props.client} is an existing client</div>
          <button className="text-sm font-semibold text-primary underline-offset-2 hover:underline"
                  onClick={() => trigger("View previous work", undefined, { type: "precentis", params: { op: "ask_memory", target: props.clientId } })}>
            View previous work →
          </button>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {props.activeMatters} active of {props.totalMatters} matters · {props.previousWorkDocuments.toLocaleString()} documents of previous work
          {props.partners?.length ? ` · partners: ${props.partners.join(", ")}` : ""}
        </p>
        <div className="mt-2"><Chips items={props.practiceAreas} /></div>
      </Box>
    );
  },
  ConflictFlag: ({ props }) => (
    <li className="flex gap-2 text-sm">
      <Icon name="flag" className="text-[var(--color-text-warning)]" style={{ fontSize: 18 }} />
      <span><b>{props.query}</b> — {props.detail}{props.reference ? <span className="ml-1 font-mono text-xs text-muted-foreground">{props.reference}</span> : null}</span>
    </li>
  ),
  ConflictList: ({ props, renderNode }) => (
    <Box className="border-[var(--color-border-warning)] bg-[var(--color-warning-muted)]" testId="openui-conflicts">
      <div className="font-semibold">Possible conflicts for the conflict team</div>
      <ul className="mt-2 space-y-1">{renderNode(props.flags)}</ul>
      {props.note && <p className="mt-2 text-xs text-muted-foreground">{props.note}</p>}
    </Box>
  ),
  PendingTimeConvert: ({ props }) => {
    const trigger = useTriggerAction();
    return (
      <Box className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-sm">Move <b>{props.hours}</b> recorded against “{props.label}” to <span className="font-mono">{props.matterCode}</span>?</span>
        <button className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground"
                onClick={() => trigger("Move time", undefined, { type: "precentis", params: { op: "convert_pending", target: props.pendingId, matter: props.matterId } })}>
          Approve move
        </button>
      </Box>
    );
  },
  InvoiceLine: ({ props }) => (
    <tr className="border-t border-border">
      <td className="px-3 py-1.5">{props.description}{props.who ? <span className="text-muted-foreground"> — {props.who}</span> : null}</td>
      <td className="px-3 py-1.5 text-muted-foreground">{props.date}</td>
      <td className="px-3 py-1.5 text-right tabular-nums">{props.hours}</td>
      <td className="px-3 py-1.5 text-right tabular-nums">{props.amount}</td>
    </tr>
  ),
  InvoiceDraft: ({ props, renderNode }) => (
    <Box testId="openui-invoice">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-mono text-xs text-muted-foreground">{props.number}</div>
          <div className="font-semibold">{props.client}</div>
          <div className="text-sm text-muted-foreground">{props.matter}</div>
        </div>
        <span className="rounded-full bg-secondary px-2.5 py-1 text-xs font-semibold">{props.stage} · {props.owner}</span>
      </div>
      <table className="mt-3 w-full text-sm"><tbody>{renderNode(props.lines)}</tbody></table>
      <div className="mt-3 grid grid-cols-2 gap-1 text-sm md:ml-auto md:w-72">
        <span className="text-muted-foreground">Fees</span><span className="text-right tabular-nums">{props.fees}</span>
        <span className="text-muted-foreground">Expenses</span><span className="text-right tabular-nums">{props.expenses}</span>
        <span className="text-muted-foreground">Tax</span><span className="text-right tabular-nums">{props.tax}</span>
        <span className="font-semibold">Total</span><span className="text-right font-semibold tabular-nums">{props.total}</span>
      </div>
      {props.actions?.length ? <div className="mt-3 flex flex-wrap gap-2">{renderNode(props.actions)}</div> : null}
    </Box>
  ),
  ReceivableItem: ({ props }) => {
    const trigger = useTriggerAction();
    return (
      <li className="flex items-center gap-3 border-t border-border px-3 py-2 first:border-t-0">
        <button aria-label={`Record payment for ${props.number}`} title="Record payment"
                onClick={() => trigger("Record payment", undefined, { type: "precentis", params: { op: "record_payment", target: props.invoiceId } })}
                className="grid h-5 w-5 place-items-center rounded border border-border hover:bg-secondary" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{props.client} <span className="font-mono text-xs text-muted-foreground">{props.number}</span></div>
          <div className="text-xs text-muted-foreground">{props.matter}</div>
        </div>
        <div className="text-right">
          <div className="text-sm font-semibold tabular-nums">{props.balance}</div>
          <div className={cn("text-xs", props.overdue ? "text-[var(--color-text-error)]" : "text-muted-foreground")}>{props.due}</div>
        </div>
      </li>
    );
  },
  ReceivablesChecklist: ({ props, renderNode }) => (
    <Box className="p-0" testId="openui-receivables">
      <div className="flex items-center justify-between px-3 py-2 text-sm">
        <span className="font-semibold">Outstanding {props.total}</span>
        {props.overdueTotal && <span className="text-[var(--color-text-error)]">Overdue {props.overdueTotal}</span>}
      </div>
      <ul>{renderNode(props.items)}</ul>
    </Box>
  ),
  DeadlineAlert: DeadlineView,
  MatterEconomicsTile: ({ props }) => (
    <Box>
      <div className="text-sm font-semibold">{props.matter} · {props.arrangement}</div>
      <div className="mt-2 grid grid-cols-3 gap-2 text-sm">
        <Field label="Value">{props.value}</Field><Field label="Billed">{props.billed}</Field><Field label="Cost">{props.cost}</Field>
        <Field label="Margin">{props.margin}</Field>{props.remaining && <Field label="Remaining">{props.remaining}</Field>}
        {props.wip && <Field label="Unbilled">{props.wip}</Field>}
      </div>
    </Box>
  ),
};

const components = (Object.keys(specs) as (keyof typeof specs)[]).map((name) =>
  defineComponent({ name, description: specs[name].description, props: specs[name].props as any, component: renderers[name] as any }),
);

/** Created once at module scope: the renderer memoises parsing by library identity. */
export const opsLibrary = createLibrary({ root: ROOT, components });
