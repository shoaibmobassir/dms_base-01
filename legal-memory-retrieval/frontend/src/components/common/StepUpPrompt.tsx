import { useEffect, useRef, useState } from "react";
import { apiFetch, ApiError, setStepUpHandler, type StepUpDetail } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

type Ask = { detail: StepUpDetail; resolve: (ok: boolean) => void };

/**
 * Asks the person to confirm it is them before a sensitive action (plan 38, R8.3). Mounted once; the API client calls
 * it when the server answers ``step_up_required`` and sends the same request again once this resolves true.
 */
export function StepUpPrompt() {
  const [ask, setAsk] = useState<Ask | null>(null);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [waitingSso, setWaitingSso] = useState(false);
  const popup = useRef<Window | null>(null);

  useEffect(() => {
    setStepUpHandler((detail) => new Promise<boolean>((resolve) => {
      setValue("");
      setError(null);
      setWaitingSso(false);
      setAsk({ detail, resolve });
    }));
    return () => setStepUpHandler(null);
  }, []);

  const finish = (ok: boolean) => {
    popup.current?.close();
    popup.current = null;
    ask?.resolve(ok);
    setAsk(null);
    setBusy(false);
    setWaitingSso(false);
  };

  // Single sign-on happens in a small window; it tells us when it is done, and we also check in case it cannot.
  useEffect(() => {
    if (!waitingSso) return;
    const onMessage = (e: MessageEvent) => {
      if (e.origin !== window.location.origin || (e.data as { type?: string })?.type !== "precentis:step-up") return;
      if ((e.data as { ok?: boolean }).ok) finish(true);
      else { setWaitingSso(false); setError("Single sign-on did not confirm. Try again."); }
    };
    window.addEventListener("message", onMessage);
    const timer = window.setInterval(async () => {
      try {
        const s = await apiFetch<{ fresh: boolean }>("/api/auth/step-up");
        if (s.fresh) finish(true);
      } catch { /* keep waiting */ }
      if (popup.current?.closed) setWaitingSso(false);
    }, 1500);
    return () => { window.removeEventListener("message", onMessage); window.clearInterval(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waitingSso]);

  if (!ask) return null;
  const methods = ask.detail.methods ?? [];
  const usesCode = methods.includes("authenticator");
  const usesPassword = !usesCode && methods.includes("password");
  const usesSso = methods.includes("sso");

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/api/auth/step-up", { method: "POST", body: JSON.stringify(usesCode ? { code: value } : { password: value }) });
      finish(true);
    } catch (e) {
      setBusy(false);
      setError(e instanceof ApiError ? e.message.replace(/ \(HTTP \d+\)$/, "") : "That did not work. Try again.");
    }
  };

  const openSso = () => {
    setError(null);
    popup.current = window.open("/api/auth/step-up/sso", "precentis-step-up", "width=520,height=640");
    if (!popup.current) { setError("Your browser blocked the sign-in window. Allow pop-ups for this site and try again."); return; }
    setWaitingSso(true);
  };

  return (
    <Dialog open onOpenChange={(open) => { if (!open) finish(false); }}>
      <DialogContent className="max-w-md" data-testid="step-up-dialog">
        <DialogHeader>
          <DialogTitle>Confirm it is you</DialogTitle>
          <DialogDescription>
            This action needs a fresh confirmation. It lasts {ask.detail.minutes || 10} minutes, then we ask again.
          </DialogDescription>
        </DialogHeader>
        {(usesCode || usesPassword) && (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
            <label className="block text-sm font-medium" htmlFor="step-up-value">
              {usesCode ? "Code from your authenticator app (or a recovery code)" : "Your password"}
            </label>
            <Input id="step-up-value" data-testid="step-up-value" autoFocus autoComplete={usesCode ? "one-time-code" : "current-password"}
              type={usesPassword ? "password" : "text"} inputMode={usesCode ? "numeric" : undefined}
              value={value} onChange={(e) => setValue(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => finish(false)}>Cancel</Button>
              <Button type="submit" disabled={busy || value.trim().length < (usesCode ? 6 : 1)} data-testid="step-up-submit">Confirm</Button>
            </div>
          </form>
        )}
        {usesSso && (
          <div className="space-y-2">
            {(usesCode || usesPassword) && <p className="text-sm text-muted-foreground">Or sign in again with your firm’s account.</p>}
            <div className="flex justify-end gap-2">
              {!(usesCode || usesPassword) && <Button type="button" variant="outline" onClick={() => finish(false)}>Cancel</Button>}
              <Button type="button" variant={usesCode || usesPassword ? "outline" : "default"} onClick={openSso} disabled={waitingSso}
                data-testid="step-up-sso">
                {waitingSso ? "Waiting for sign-in…" : "Sign in again with single sign-on"}
              </Button>
            </div>
          </div>
        )}
        {!usesCode && !usesPassword && !usesSso && (
          <div className="space-y-3">
            <p className="text-sm">You have no way to confirm yet. Set up an authenticator app under your profile, or ask an administrator.</p>
            <div className="flex justify-end"><Button variant="outline" onClick={() => finish(false)}>Close</Button></div>
          </div>
        )}
        {error && <p className="text-sm text-destructive" role="alert" data-testid="step-up-error">{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
