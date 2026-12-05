/** Why a matter needs attention, and what still stands between it and billing. */
import { useHealth, useReadiness } from "@/api/ops";
import { Icon } from "@/components/common/primitives";
import { Meter, Panel, Pill } from "@/components/ops/kit";

export function MatterReadiness({ matterId }: { matterId: string }) {
  const ready = useReadiness(matterId);
  const health = useHealth(matterId);
  return (
    <>
      {!!health.data?.reasons.length && (
        <Panel title="Attention" testId="matter-attention" action={<Pill tone={health.data.rag === "red" ? "danger" : "warning"}>{health.data.reasons.length} open</Pill>}>
          <ul>{health.data.reasons.map((r) => (
            <li key={r} className="flex items-center gap-2 border-b border-border/60 px-3.5 py-2 text-[13px] last:border-0">
              <Icon name="warning" className="text-warning-ink" style={{ fontSize: 17 }} /><span className="first-letter:uppercase">{r}</span>
            </li>))}</ul>
        </Panel>
      )}
      {ready.data && (
        <Panel title="Readiness" testId="matter-readiness" action={<span className="text-xs font-semibold text-muted-foreground">{ready.data.done} of {ready.data.total}</span>}>
          <div className="px-3.5 pt-3"><Meter pct={(ready.data.done / ready.data.total) * 100} /></div>
          <ul className="py-1.5">{ready.data.steps.map((s) => (
            <li key={s.key} className="flex items-start gap-2 px-3.5 py-1 text-[13px]">
              <Icon name={s.done ? "check_circle" : "radio_button_unchecked"} className={s.done ? "text-success" : "text-muted-foreground"} style={{ fontSize: 17 }} />
              <span className="min-w-0"><span className={s.done ? "" : "font-semibold"}>{s.label}</span>{s.detail && <span className="block break-words text-xs text-muted-foreground">{s.detail}</span>}</span>
            </li>))}</ul>
        </Panel>
      )}
    </>
  );
}
