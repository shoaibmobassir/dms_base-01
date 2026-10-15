import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { makeOwnKey, revokeOwnKey, useOwnKeys } from "@/api/connectors";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

/**
 * Settings → Keys for your AI client. An MCP key lets your own AI client (Claude, Copilot…) search and fetch what you can
 * open, and nothing else: it cannot change, file or delete anything, and it stops on the day it ends.
 */
export function OwnKeys() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const keys = useOwnKeys();
  const [label, setLabel] = useState("");
  const [days, setDays] = useState(30);
  const [shown, setShown] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("keys") });
  const make = async () => {
    try {
      const k = await makeOwnKey({ label: label.trim(), scope: "mcp", days });
      setShown(k.key);
      setLabel("");
      void refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "The key was not made");
    }
  };
  const live = (keys.data ?? []).filter((k) => k.live);
  return (
    <section className="max-w-2xl" id="keys" data-testid="settings-keys">
      <SectionLabel>Keys for your AI client</SectionLabel>
      <p className="mb-4 text-sm text-muted-foreground">
        An MCP key lets your own AI client search and read what you can open in Precentis, under the same walls. It cannot change,
        file or delete anything. Make one per device, and revoke it when you stop using it.
      </p>
      {shown && (
        <div className="mb-4 space-y-2 rounded-md border border-warning/60 bg-warning-soft p-3 text-sm" data-testid="own-key-once">
          <p className="font-medium">Copy the key now. It is not shown again.</p>
          <Input readOnly value={shown} className="h-9 font-mono text-xs" aria-label="New key" onFocus={(e) => e.target.select()} />
          <Button size="sm" onClick={() => setShown(null)}>I have copied it</Button>
        </div>
      )}
      <ul className="divide-y divide-border rounded-lg border border-border">
        {live.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">No live keys.</li>}
        {live.map((k) => (
          <li key={k.key_id} className="flex items-center gap-3 px-4 py-2.5 text-sm" data-testid="own-key-row">
            <div className="min-w-0 flex-1">
              <div className="truncate font-medium">{k.label}</div>
              <div className="text-xs text-muted-foreground">
                {k.scope.toUpperCase()} · {k.expires_at ? `ends ${formatDate(k.expires_at)}` : "no end date"} ·{" "}
                {k.last_used_at ? `last used ${formatDate(k.last_used_at)}` : "never used"}
              </div>
            </div>
            <Button size="sm" variant="ghost" onClick={() => void revokeOwnKey(k.key_id).then(refresh, (e) => toast(e instanceof Error ? e.message : "Not revoked"))}>
              Revoke
            </Button>
          </li>
        ))}
      </ul>
      <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void make(); }}>
        <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="What is it for, e.g. Claude on my laptop" className="h-9 min-w-56 flex-1" aria-label="Key label" />
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="h-9 rounded-md border border-border bg-card px-2 text-sm" aria-label="Lasts">
          {[7, 30, 90].map((d) => <option key={d} value={d}>{d} days</option>)}
        </select>
        <Button size="sm" type="submit" disabled={!label.trim()} data-testid="own-key-make">Make an MCP key</Button>
      </form>
    </section>
  );
}
