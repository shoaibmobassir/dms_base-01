import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

type Options = {
  title: string;
  description?: string;
  /** Button label; say what happens ("Delete argument"), not "OK". */
  confirmLabel?: string;
  destructive?: boolean;
  /** Ask for a reason (recorded in the audit trail): the dialog then answers with the text, or null. */
  reason?: { label: string; placeholder?: string; min?: number };
};

const ConfirmContext = createContext<((o: Options) => Promise<boolean | string>) | null>(null);

/** Ask before something that cannot be undone: `if (await confirm({ title: "Delete this argument?" })) …`. */
export function useConfirm() {
  const ctx = useContext(ConfirmContext);
  if (!ctx) throw new Error("useConfirm must be used within ConfirmProvider");
  return useCallback((o: Omit<Options, "reason">) => ctx(o).then(Boolean), [ctx]);
}

/** Ask for the reason an action needs (it goes into the audit trail): the text, or null if cancelled. */
export function useAskReason() {
  const ctx = useContext(ConfirmContext);
  if (!ctx) throw new Error("useAskReason must be used within ConfirmProvider");
  return useCallback(
    (o: Omit<Options, "reason"> & { label?: string; placeholder?: string; min?: number }) =>
      ctx({ ...o, reason: { label: o.label ?? "Reason (recorded)", placeholder: o.placeholder, min: o.min ?? 3 } })
        .then((r) => (typeof r === "string" ? r : null)),
    [ctx],
  );
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [options, setOptions] = useState<Options | null>(null);
  const [text, setText] = useState("");
  const resolver = useRef<((ok: boolean | string) => void) | null>(null);

  const confirm = useCallback((o: Options) => {
    setOptions(o);
    setText("");
    return new Promise<boolean | string>((resolve) => {
      resolver.current = resolve;
    });
  }, []);
  const settle = (ok: boolean) => {
    resolver.current?.(ok && options?.reason ? text.trim() : ok);
    resolver.current = null;
    setOptions(null);
  };
  const short = !!options?.reason && text.trim().length < (options.reason.min ?? 3);
  const value = useMemo(() => confirm, [confirm]);

  return (
    <ConfirmContext.Provider value={value}>
      {children}
      <Dialog open={!!options} onOpenChange={(open) => !open && settle(false)}>
        <DialogContent className="max-w-sm" data-testid="confirm-dialog">
          <DialogHeader>
            <DialogTitle>{options?.title}</DialogTitle>
            {options?.description && <DialogDescription>{options.description}</DialogDescription>}
          </DialogHeader>
          {options?.reason && (
            <label className="block space-y-1 text-sm font-medium">
              <span>{options.reason.label}</span>
              <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} autoFocus maxLength={1000}
                placeholder={options.reason.placeholder} data-testid="reason-input"
                className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-sm font-normal focus:border-wine/50 focus:outline-none" />
            </label>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => settle(false)}>
              Cancel
            </Button>
            <Button
              variant={options?.destructive === false ? "default" : "destructive"}
              onClick={() => settle(true)}
              disabled={short}
              data-testid="confirm-accept"
            >
              {options?.confirmLabel ?? "Confirm"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </ConfirmContext.Provider>
  );
}
