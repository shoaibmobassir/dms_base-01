import { useQuery } from "@tanstack/react-query";
import { getMyUsage } from "@/api/firm";
import { SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

/** Settings → today's use against the person's daily limits, and when their access ends (plan 36). Hidden when nothing is limited. */
export function MyUsage() {
  const { identityKey } = useApp();
  const usage = useQuery({ queryKey: [identityKey, "my-usage"], queryFn: getMyUsage, enabled: Boolean(identityKey) });
  const data = usage.data;
  if (!data || (!data.expires_at && data.kinds.every((k) => !k.limit))) return null;
  return (
    <section className="max-w-2xl scroll-mt-8" id="usage" data-testid="my-usage">
      <SectionLabel>Your usage today</SectionLabel>
      <ul className="divide-y divide-border rounded-lg border border-border text-sm">
        {data.kinds.filter((k) => k.limit).map((k) => (
          <li key={k.kind} className="flex items-center justify-between gap-3 px-3 py-2">
            <span>{k.label}</span>
            <span className={k.used >= k.limit ? "font-medium text-destructive" : "text-muted-foreground"}>{k.used.toLocaleString()} of {k.limit.toLocaleString()}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted-foreground">
        Limits start again at midnight UTC.{data.expires_at ? ` Your access ends on ${formatDate(data.expires_at)}.` : ""}
      </p>
    </section>
  );
}
