import { useState } from "react";
import { Button } from "@/components/ui/button";

/** A secret that is shown once (a new key, a set-up link). It is not stored anywhere the app can show it again. */
export function OneTimeSecret({ title, value, note, onDone }: { title: string; value: string; note?: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-3 rounded-lg border border-wine/40 bg-wine-soft p-4" data-testid="one-time-secret" role="status">
      <div className="text-sm font-semibold text-ink">{title}</div>
      <code className="block break-all rounded-md border border-border bg-card px-3 py-2 font-mono text-sm" data-testid="one-time-secret-value">
        {value}
      </code>
      <p className="text-xs text-muted-foreground">{note ?? "Copy it now. It cannot be shown again; if it is lost, make a new one."}</p>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            void navigator.clipboard?.writeText(value);
            setCopied(true);
          }}
        >
          {copied ? "Copied" : "Copy"}
        </Button>
        <Button size="sm" variant="outline" onClick={onDone}>
          I have saved it
        </Button>
      </div>
    </div>
  );
}
