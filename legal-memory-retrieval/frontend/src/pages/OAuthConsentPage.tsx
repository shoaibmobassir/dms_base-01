import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { OAuthAuthorizationDetails } from "@supabase/supabase-js";
import { Centered } from "@/components/shell/SignIn";
import { browserSupabase } from "@/lib/supabaseBrowser";

const inputClass =
  "w-full rounded-md border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-wine/40";
const primaryClass =
  "flex w-full items-center justify-center gap-2 rounded-md bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50";
const secondaryClass =
  "w-full rounded-md border border-border bg-card px-4 py-2 text-sm font-semibold transition-colors hover:bg-secondary disabled:opacity-50";

const SCOPE_LABELS: Record<string, string> = {
  openid: "Confirm who you are",
  email: "Your email address",
  profile: "Your name and picture",
  phone: "Your phone number",
  offline_access: "Stay signed in",
};

function follow(url: string) {
  const parsed = new URL(url);
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new Error("The identity provider returned an address this page will not open.");
  }
  window.location.assign(parsed.toString());
}

/** Supabase Auth sends the person here to approve a sign-in into Precentis.
 * This session is the Supabase account, separate from the Precentis session that starts after approval. */
export function OAuthConsentPage() {
  const authorizationId = new URLSearchParams(window.location.search).get("authorization_id");
  const supabase = browserSupabase();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [details, setDetails] = useState<OAuthAuthorizationDetails | null>(null);
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!authorizationId) {
      setProblem("This approval link is missing its authorization id.");
      return;
    }
    if (!supabase) {
      setProblem("Sign-in approval is not configured on this server.");
      return;
    }
    setBusy(true);
    setProblem(null);
    const { data: userData, error: userError } = await supabase.auth.getUser();
    if (userError || !userData.user) {
      setNeedsSignIn(true);
      setBusy(false);
      return;
    }
    const { data, error } = await supabase.auth.oauth.getAuthorizationDetails(authorizationId);
    setBusy(false);
    if (error || !data) {
      setProblem(error?.message || "This approval request is no longer valid.");
      return;
    }
    if (!("authorization_id" in data)) {
      try {
        follow(data.redirect_url);
      } catch (err) {
        setProblem(err instanceof Error ? err.message : "Could not return to the application.");
      }
      return;
    }
    setNeedsSignIn(false);
    setDetails(data);
  }, [authorizationId, supabase]);

  useEffect(() => {
    void load();
  }, [load]);

  async function signIn(event: FormEvent) {
    event.preventDefault();
    if (!supabase) return;
    setBusy(true);
    setProblem(null);
    const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
    setBusy(false);
    if (error) {
      setProblem(error.message);
      return;
    }
    await load();
  }

  async function decide(approve: boolean) {
    if (!supabase || !authorizationId) return;
    setBusy(true);
    setProblem(null);
    const result = approve
      ? await supabase.auth.oauth.approveAuthorization(authorizationId, { skipBrowserRedirect: true })
      : await supabase.auth.oauth.denyAuthorization(authorizationId, { skipBrowserRedirect: true });
    if (result.error || !result.data) {
      setBusy(false);
      setProblem(result.error?.message || "The decision could not be recorded.");
      return;
    }
    try {
      follow(result.data.redirect_url);
    } catch (err) {
      setBusy(false);
      setProblem(err instanceof Error ? err.message : "Could not return to the application.");
    }
  }

  const scopes = (details?.scope || "").split(" ").filter(Boolean);

  return (
    <Centered>
      <div className="w-full max-w-sm space-y-6" data-testid="oauth-consent">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-wine-fill text-primary-foreground">
              <span className="font-display text-lg leading-none">P</span>
            </div>
            <span className="font-display text-lg text-ink">Precentis</span>
          </div>
          <h1 className="mt-6 font-display text-3xl text-ink">
            {details ? `Allow ${details.client.name}` : "Approve sign-in"}
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {details
              ? `${details.client.name} is asking to sign you in. Precentis receives the permissions you allow below.`
              : "Sign in with the account that should be used, then approve or refuse the request."}
          </p>
        </div>

        {problem && (
          <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">
            {problem}
          </p>
        )}

        {needsSignIn && (
          <form onSubmit={signIn} className="space-y-3">
            <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)}
              placeholder="Email" aria-label="Email" className={inputClass} />
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)}
              placeholder="Password" aria-label="Password" className={inputClass} />
            <button type="submit" disabled={busy} className={primaryClass}>{busy ? "Signing in…" : "Continue"}</button>
          </form>
        )}

        {details && (
          <div className="space-y-4">
            <p className="text-sm text-muted-foreground">Signed in as {details.user.email}</p>
            {scopes.length > 0 && (
              <ul className="space-y-1 text-sm">
                {scopes.map((scope) => (
                  <li key={scope}>{SCOPE_LABELS[scope] ?? scope}</li>
                ))}
              </ul>
            )}
            <button type="button" disabled={busy} className={primaryClass} onClick={() => void decide(true)}>
              {busy ? "Working…" : "Allow"}
            </button>
            <button type="button" disabled={busy} className={secondaryClass} onClick={() => void decide(false)}>
              Refuse
            </button>
          </div>
        )}

        {!needsSignIn && !details && !problem && (
          <p className="text-sm text-muted-foreground">{busy ? "Checking the request…" : ""}</p>
        )}
      </div>
    </Centered>
  );
}
