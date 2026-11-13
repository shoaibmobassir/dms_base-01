import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { fetchSignInConfig, forgotPassword, resetPasswordWithCode, sendCode, setPasswordWithLink, signInWithEmailLink, signInWithPassword, type SignInConfig } from "@/api/auth";
import { Icon } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";

const inputClass =
  "w-full rounded-md border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-wine/40";
const primaryClass =
  "flex w-full items-center justify-center gap-2 rounded-md bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50";
const secondaryClass =
  "w-full rounded-md border border-border bg-card px-4 py-2 text-sm font-semibold transition-colors hover:bg-secondary disabled:opacity-50";

function message(err: unknown): string {
  if (err instanceof ApiError) {
    try {
      const detail = (JSON.parse(err.body) as { detail?: unknown }).detail;
      if (typeof detail === "string") return detail;
    } catch {
      // not JSON
    }
  }
  return "Something went wrong. Try again.";
}

function Frame({ title, subtitle, children }: { title: string; subtitle?: string | null; children: ReactNode }) {
  return (
    <div className="w-full max-w-sm space-y-6" data-testid="sign-in">
      <div>
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-wine-fill text-primary-foreground">
            <span className="font-display text-lg leading-none">P</span>
          </div>
          <span className="font-display text-lg text-ink">Precentis</span>
        </div>
        <h1 className="mt-6 font-display text-3xl text-ink">{title}</h1>
        {subtitle && <p className="mt-2 text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

function Alert({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">
      {children}
    </p>
  );
}

/** The key an authenticator app needs, in groups of four so it can be typed. */
function groups(secret: string) {
  return secret.match(/.{1,4}/g)?.join(" ") ?? secret;
}

type Step =
  | { kind: "start" }
  | { kind: "code"; challenge: string; enroll: { secret: string; uri: string } | null; method: "totp" | "email"; sentTo?: string | null; notice?: string | null }
  | { kind: "recovery"; codes: string[] }
  | { kind: "forgot" }
  | { kind: "forgot-sent"; text: string }
  | { kind: "forgot-code"; challenge: string; text: string }
  | { kind: "reset-done" };

/** The emailed sign-in step, remembered so the link in the email (opened in a new tab) can finish it. */
const EMAIL_STEP = "precentis.emailSignIn";
const remember = {
  set(challenge: string) { try { localStorage.setItem(EMAIL_STEP, JSON.stringify({ challenge, at: Date.now() })) } catch { /* private window: the code still works */ } },
  get(): string | null {
    try {
      const v = JSON.parse(localStorage.getItem(EMAIL_STEP) ?? "null") as { challenge: string; at: number } | null;
      return v && Date.now() - v.at < 15 * 60 * 1000 ? v.challenge : null;
    } catch { return null }
  },
  clear() { try { localStorage.removeItem(EMAIL_STEP) } catch { /* nothing to clear */ } },
};

export function SignIn({ error }: { error?: string }) {
  const { signIn, adoptSession, firm, authOptions } = useApp();
  const [step, setStep] = useState<Step>({ kind: "start" });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // The organization the typed email belongs to, and how it signs in (step two of the start screen).
  const [org, setOrg] = useState<SignInConfig | null>(null);
  const [newPassword, setNewPassword] = useState("");

  // Back from the link in the emailed code's message: Supabase put an access token in the address.
  useEffect(() => {
    const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const token = hash.get("access_token");
    const challenge = remember.get();
    if (!token || !challenge) return;
    history.replaceState(null, "", window.location.pathname + window.location.search.replace(/[?&]email_sign_in=1/, ""));
    void attempt(async () => {
      await signInWithEmailLink(challenge, token);
      remember.clear();
      await adoptSession();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sign-in returns to the page the lawyer was trying to open.
  const here = window.location.pathname + window.location.search.replace(/[?&]signin=failed/, "");
  const next = encodeURIComponent(here);
  const firmParam = authOptions.firmSlug ? `&firm=${encodeURIComponent(authOptions.firmSlug)}` : "";

  const attempt = async (fn: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await fn();
    } catch (err) {
      setProblem(message(err));
    } finally {
      setBusy(false);
    }
  };

  const submitEmail = (e: FormEvent) => {
    e.preventDefault();
    void attempt(async () => {
      const cfg = await fetchSignInConfig({ email: email.trim(), firm: authOptions.firmSlug });
      if (!cfg.known || !cfg.firm) {
        setProblem("We don't recognise that email. Check the address, or use the sign-in link your firm gave you.");
        return;
      }
      setOrg(cfg);
    });
  };

  const useAnotherEmail = () => {
    setOrg(null);
    setPassword("");
    setProblem(null);
  };

  const submitPassword = (e: FormEvent) => {
    e.preventDefault();
    void attempt(async () => {
      const out = await signInWithPassword({ email: email.trim(), password, firm: org?.firm?.slug ?? authOptions.firmSlug, next: here });
      setPassword("");
      if (out.signed_in) await adoptSession();
      else {
        if (out.method === "email") remember.set(out.challenge);
        setStep({ kind: "code", challenge: out.challenge, enroll: out.enroll, method: out.method ?? "totp", sentTo: out.sent_to, notice: out.notice });
      }
    });
  };

  const submitCode = (e: FormEvent) => {
    e.preventDefault();
    if (step.kind !== "code") return;
    void attempt(async () => {
      const out = await sendCode(step.challenge, code.replace(/\s/g, ""));
      setCode("");
      remember.clear();
      if (out.recovery_codes.length) setStep({ kind: "recovery", codes: out.recovery_codes });
      else await adoptSession();
    });
  };

  const submitForgot = (e: FormEvent) => {
    e.preventDefault();
    void attempt(async () => {
      const out = await forgotPassword(email.trim(), authOptions.firmSlug);
      if (out.method === "code" && out.challenge) setStep({ kind: "forgot-code", challenge: out.challenge, text: out.sent });
      else setStep({ kind: "forgot-sent", text: out.sent });
    });
  };

  const submitReset = (e: FormEvent) => {
    e.preventDefault();
    if (step.kind !== "forgot-code") return;
    void attempt(async () => {
      await resetPasswordWithCode(step.challenge, code.replace(/\s/g, ""), newPassword);
      setCode("");
      setNewPassword("");
      setStep({ kind: "reset-done" });
    });
  };

  const submitKey = (e: FormEvent) => {
    e.preventDefault();
    if (!key.trim()) return;
    void attempt(() => signIn(key.trim()));
  };

  if (step.kind === "code") {
    return (
      <Centered>
        <Frame title={step.method === "email" ? "Check your email" : step.enroll ? "Set up your authenticator" : "Enter your code"} subtitle={email.trim() || firm?.name}>
          {problem && <Alert>{problem}</Alert>}
          {step.notice && <p className="rounded-md border border-border bg-secondary/40 px-3 py-2 text-sm" data-testid="sign-in-notice">{step.notice}</p>}
          {step.method === "email" ? (
            <p className="text-sm text-muted-foreground" data-testid="sign-in-email-code">
              We sent a sign-in code to <span className="font-medium text-foreground">{step.sentTo ?? "your email"}</span>. Type it
              here, or open the link in that email on this device. It works once, for 15 minutes; check spam if it has not arrived.
            </p>
          ) : step.enroll ? (
            <div className="space-y-3 text-sm" data-testid="sign-in-enroll">
              <p className="text-muted-foreground">
                Your firm asks for a code from an authenticator app (Microsoft Authenticator, Google Authenticator, 1Password or
                similar) as well as your password. Add this account to the app with the key below, then type the six-digit code it
                shows.
              </p>
              <div className="rounded-md border border-border bg-secondary/40 px-3 py-2 font-mono text-sm tracking-wider" data-testid="enroll-secret">
                {groups(step.enroll.secret)}
              </div>
              <a href={step.enroll.uri} className="inline-flex items-center gap-1 text-wine hover:underline">
                <Icon name="smartphone" style={{ fontSize: 16 }} /> On this phone? Open in your authenticator app
              </a>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              Type the six-digit code from your authenticator app, or one of your recovery codes. Codes change every 30 seconds
              and each works once.
            </p>
          )}
          <form onSubmit={submitCode} className="space-y-3">
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="123 456"
              aria-label={step.method === "email" ? "Code from the email" : "Authenticator code"}
              className={inputClass}
              data-testid="sign-in-code"
            />
            <button type="submit" disabled={busy || code.trim().length < 6} className={primaryClass}>
              {busy ? "Checking…" : "Continue"}
            </button>
          </form>
          <button type="button" className="text-sm text-muted-foreground hover:text-ink" onClick={() => { setStep({ kind: "start" }); useAnotherEmail(); }}>
            Start again
          </button>
        </Frame>
      </Centered>
    );
  }

  if (step.kind === "recovery") {
    return (
      <Centered>
        <Frame title="Keep your recovery codes" subtitle="Each one signs you in once if you lose your phone. They are shown only now.">
          <ol className="grid grid-cols-2 gap-2 rounded-md border border-border bg-secondary/40 p-3 font-mono text-sm" data-testid="recovery-codes">
            {step.codes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ol>
          <div className="flex gap-2">
            <button type="button" className={secondaryClass} onClick={() => void navigator.clipboard?.writeText(step.codes.join("\n"))}>
              Copy
            </button>
            <button type="button" className={primaryClass} onClick={() => void attempt(adoptSession)}>
              I have saved them
            </button>
          </div>
        </Frame>
      </Centered>
    );
  }

  if (step.kind === "forgot-code") {
    return (
      <Centered>
        <Frame title="Choose a new password" subtitle={email.trim() || firm?.name}>
          {problem && <Alert>{problem}</Alert>}
          <p className="text-sm text-muted-foreground" data-testid="forgot-code-sent">{step.text} Type the code from the email and a new password.</p>
          <form onSubmit={submitReset} className="space-y-3">
            <input inputMode="numeric" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)}
              placeholder="Code from the email" aria-label="Code from the email" className={inputClass} data-testid="reset-code" />
            <input type="password" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)}
              placeholder="New password (at least 12 characters)" aria-label="New password" className={inputClass} data-testid="reset-password" />
            <button type="submit" disabled={busy || code.trim().length < 6 || newPassword.length < 10} className={primaryClass}>
              {busy ? "Saving…" : "Save the new password"}
            </button>
          </form>
          <button type="button" className="text-sm text-muted-foreground hover:text-ink" onClick={() => setStep({ kind: "forgot" })}>
            Send a new code
          </button>
        </Frame>
      </Centered>
    );
  }

  if (step.kind === "reset-done") {
    return (
      <Centered>
        <Frame title="Password changed" subtitle={email.trim() || firm?.name}>
          <p className="text-sm text-muted-foreground" data-testid="reset-done">Your new password is set, and you were signed out everywhere else. Sign in with it now.</p>
          <button type="button" className={primaryClass} onClick={() => { setStep({ kind: "start" }); setOrg(null); }}>
            Back to sign in
          </button>
        </Frame>
      </Centered>
    );
  }

  if (step.kind === "forgot" || step.kind === "forgot-sent") {
    return (
      <Centered>
        <Frame title="Reset your password" subtitle={firm?.name}>
          {step.kind === "forgot-sent" ? (
            <p className="text-sm text-muted-foreground" data-testid="forgot-sent">{step.text}</p>
          ) : (
            <form onSubmit={submitForgot} className="space-y-3">
              {problem && <Alert>{problem}</Alert>}
              <input type="text" inputMode="email" autoCapitalize="none" spellCheck={false} autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Work email"
                aria-label="Work email" className={inputClass} />
              <button type="submit" disabled={busy || !email.includes("@")} className={primaryClass}>
                {busy ? "Sending…" : "Email me a code"}
              </button>
            </form>
          )}
          <button type="button" className="text-sm text-muted-foreground hover:text-ink" onClick={() => setStep({ kind: "start" })}>
            Back to sign in
          </button>
        </Frame>
      </Centered>
    );
  }

  const ssoHref = (forEmail: string | null) =>
    `/api/auth/login?next=${next}${firmParam}${forEmail ? `&email=${encodeURIComponent(forEmail)}` : ""}`;

  // Step two: the organization is known; offer exactly how it signs in.
  if (org?.firm) {
    const none = !org.oidc_enabled && !org.password_enabled;
    return (
      <Centered>
        <Frame title="Sign in" subtitle={null}>
          <div className="flex items-center gap-3 rounded-md border border-border bg-card px-3 py-2.5" data-testid="sign-in-org">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-wine-soft font-display text-lg text-wine">
              {org.firm.name.slice(0, 1)}
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold leading-snug text-ink">{org.firm.name}</div>
              <div className="truncate text-xs text-muted-foreground">{email.trim()}</div>
            </div>
            <button type="button" onClick={useAnotherEmail} className="ml-auto shrink-0 text-xs text-muted-foreground hover:text-ink" data-testid="sign-in-change-email">
              Use another email
            </button>
          </div>
          {(error || problem) && !org.password_enabled && <Alert>{problem ?? error}</Alert>}
          {org.oidc_enabled && (
            <a href={ssoHref(email.trim())} data-testid="sign-in-oidc" className={primaryClass}>
              <Icon name="login" style={{ fontSize: 18 }} /> Continue with your organization's sign-in
            </a>
          )}
          {org.password_enabled && (
            <form onSubmit={submitPassword} className="space-y-3" data-testid="sign-in-password">
              {org.oidc_enabled && <div className="meta-label text-center">or with your password</div>}
              <input type="password" autoComplete="current-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)}
                placeholder="Password" aria-label="Password" className={inputClass}
                aria-invalid={Boolean(error || problem)} aria-describedby={error || problem ? "sign-in-problem" : undefined}
                ref={(el) => { if (el && (error || problem) && document.activeElement === document.body) el.focus(); }} />
              {/* The problem sits by the field it is about, and focus stays there. */}
              {(error || problem) && <div id="sign-in-problem"><Alert>{problem ?? error}</Alert></div>}
              <button type="submit" disabled={busy || !password} className={org.oidc_enabled && !password ? secondaryClass : primaryClass}>
                {busy ? "Checking…" : "Sign in"}
              </button>
              <button type="button" className="text-sm text-muted-foreground hover:text-ink" onClick={() => setStep({ kind: "forgot" })}>
                Forgot your password?
              </button>
            </form>
          )}
          {none && <p className="text-sm text-muted-foreground">Your organization has no way to sign in set up yet. Ask your administrator.</p>}
        </Frame>
      </Centered>
    );
  }

  // Step one: who are you? The email says which organization, and so how to sign in.
  const signInAvailable = authOptions.oidc || authOptions.password || authOptions.anyFirmSignIn;
  return (
    <Centered>
      <Frame title="Sign in" subtitle={firm?.name && firm.name !== "Precentis" ? firm.name : "Use your work email"}>
        {(error || problem) && <Alert>{problem ?? error}</Alert>}

        {signInAvailable && (
          <form onSubmit={submitEmail} className="space-y-3" data-testid="sign-in-email">
            <input type="text" inputMode="email" autoCapitalize="none" spellCheck={false} autoComplete="username" autoFocus value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Work email"
              aria-label="Work email" className={inputClass} />
            <button type="submit" disabled={busy || !email.includes("@")} className={primaryClass}>
              {busy ? "Finding your organization…" : "Continue"}
            </button>
          </form>
        )}

        {authOptions.oidc && (
          <a href={ssoHref(null)} data-testid="sign-in-oidc-direct" className={secondaryClass + " flex items-center justify-center gap-2"}>
            <Icon name="login" style={{ fontSize: 18 }} /> Sign in with your firm account
          </a>
        )}

        {authOptions.apiKey && (
          <details className="text-sm text-muted-foreground">
          <summary className="cursor-pointer text-center">Sign in with a key (for developers)</summary>
          <form onSubmit={submitKey} className="mt-3 space-y-3">
            <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder="API key"
              aria-label="API key" className={inputClass} />
            <button type="submit" disabled={busy || !key.trim()} className={secondaryClass}>
              {busy ? "Checking…" : "Sign in with API key"}
            </button>
          </form>
          </details>
        )}

        {!signInAvailable && !authOptions.apiKey && (
          <p className="text-sm text-muted-foreground">Sign-in is not configured on this server. Contact your administrator.</p>
        )}
      </Frame>
    </Centered>
  );
}

/** The page an invitation or reset email links to (/ui/set-password?token=…). Needs no sign-in. */
export function SetPassword() {
  const token = new URLSearchParams(window.location.search).get("token") ?? "";
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password !== again) {
      setProblem("The two passwords are not the same");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await setPasswordWithLink(token, password);
      setDone(true);
    } catch (err) {
      setProblem(message(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Centered>
      <Frame title={done ? "Password set" : "Choose a password"} subtitle={done ? null : "A few words you will remember make a strong password."}>
        {done ? (
          <a href="/ui/" className={primaryClass} data-testid="set-password-done">
            Sign in
          </a>
        ) : !token ? (
          <Alert>This link is incomplete. Open the link from your email again.</Alert>
        ) : (
          <form onSubmit={submit} className="space-y-3" data-testid="set-password">
            {problem && <Alert>{problem}</Alert>}
            <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)}
              placeholder="New password" aria-label="New password" className={inputClass} />
            <input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)}
              placeholder="The same again" aria-label="Repeat the new password" className={inputClass} />
            <button type="submit" disabled={busy || !password || !again} className={primaryClass}>
              {busy ? "Saving…" : "Set password"}
            </button>
          </form>
        )}
      </Frame>
    </Centered>
  );
}

export function Centered({ children }: { children: ReactNode }) {
  return <div className="flex min-h-dvh items-center justify-center bg-background px-6">{children}</div>;
}
