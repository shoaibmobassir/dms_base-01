import { MyAgents } from "@/components/admin/AgentsAdmin";
import { IfFeature } from "@/components/common/IfFeature";
import { formatDateTime } from "@/lib/format";
import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  SCOPE_WORDS,
  SIGN_IN_WORDS,
  changePassword,
  createMyKey,
  endMySession,
  renewRecoveryCodes,
  revokeKey,
  rotateKey,
  useMyKeys,
  useMyMfa,
  useMySessions,
  type KeyScope,
  type NewKey,
} from "@/api/auth";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { EmptyState, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";

const when = (iso: string | null) => (iso ? formatDateTime(iso) : "never");

/** The signed-in person's own security: password, authenticator, sessions and keys for their tools. */
export function SecuritySection() {
  const { authEnabled } = useApp();
  if (!authEnabled) {
    return (
      <section className="max-w-2xl" id="security">
        <SectionLabel>Security</SectionLabel>
        <p className="text-sm text-muted-foreground">Sign-in is switched off on this server (development), so there is nothing to manage here.</p>
      </section>
    );
  }
  return (
    <>
      <PasswordAndCode />
      <Sessions />
      <MyKeys />
      <IfFeature feature="agent_protocol"><MyAgents /></IfFeature>
    </>
  );
}

function PasswordAndCode() {
  const mfa = useMyMfa();
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [codes, setCodes] = useState<string[] | null>(null);
  const confirm = useConfirm();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await changePassword(current, next);
      toast("Password changed. Your other sessions have ended.");
      setOpen(false);
      setCurrent("");
      setNext("");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The password was not changed");
    } finally {
      setBusy(false);
    }
  };

  const renew = async () => {
    if (!(await confirm({ title: "Make new recovery codes?", description: "The ones you have now stop working.", confirmLabel: "Make new codes" }))) return;
    try {
      setCodes(await renewRecoveryCodes());
      void queryClient.invalidateQueries({ queryKey: [null, "auth-mfa"], exact: false });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not make new codes");
    }
  };

  return (
    <section className="max-w-2xl space-y-4" id="security" data-testid="security">
      <SectionLabel>Password and authenticator</SectionLabel>
      {mfa.isPending ? (
        <TableSkeleton rows={2} />
      ) : mfa.isError ? (
        <p className="text-sm text-muted-foreground">You sign in through your firm account, so your password and codes are managed there.</p>
      ) : (
        <div className="space-y-3 text-sm">
          <div className="flex items-center justify-between gap-3">
            <span>
              Authenticator app:{" "}
              <strong>{mfa.data.authenticator ? `set up (${when(mfa.data.since)})` : "not set up"}</strong>
              {mfa.data.authenticator && (mfa.data.recovery_codes_left > 2
                ? <span className="text-muted-foreground"> · {mfa.data.recovery_codes_left} recovery codes left</span>
                : <span className="text-destructive" data-testid="recovery-codes-low"> · {mfa.data.recovery_codes_left === 0 ? "no recovery codes left: make new ones, or a lost phone locks you out" : `only ${mfa.data.recovery_codes_left} recovery ${mfa.data.recovery_codes_left === 1 ? "code" : "codes"} left: make new ones`}</span>)}
            </span>
            {mfa.data.authenticator && (
              <Button size="sm" variant="outline" onClick={() => void renew()}>
                New recovery codes
              </Button>
            )}
          </div>
          {codes && (
            <OneTimeSecret title="Your new recovery codes" value={codes.join("   ")} onDone={() => setCodes(null)}
              note="Each signs you in once if you lose your phone. They cannot be shown again." />
          )}
          {mfa.data.has_password ? (
            open ? (
              <form onSubmit={submit} className="space-y-2" data-testid="change-password">
                <Input type="password" autoComplete="current-password" placeholder="Current password" aria-label="Current password"
                  value={current} onChange={(e) => setCurrent(e.target.value)} />
                <Input type="password" autoComplete="new-password" placeholder="New password" aria-label="New password"
                  value={next} onChange={(e) => setNext(e.target.value)} />
                <div className="flex gap-2">
                  <Button type="submit" size="sm" disabled={busy || !current || !next}>Change password</Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
                </div>
              </form>
            ) : (
              <Button size="sm" variant="outline" onClick={() => setOpen(true)}>Change password</Button>
            )
          ) : (
            <p className="text-muted-foreground">You have no password; you sign in through your firm account.</p>
          )}
        </div>
      )}
    </section>
  );
}

function Sessions() {
  const sessions = useMySessions();
  const queryClient = useQueryClient();
  const { identityKey, toast } = useApp();
  const confirm = useConfirm();
  const [all, setAll] = useState(false);
  // Newest first; this browser is always shown; older sign-ins fold away behind one line.
  const ordered = [...(sessions.data ?? [])].sort((a, b) => Number(b.current) - Number(a.current) || (a.last_seen_at < b.last_seen_at ? 1 : -1));
  const others = ordered.filter((s) => !s.current);
  const shown = all ? ordered : ordered.slice(0, 5);
  const hidden = ordered.length - shown.length;
  return (
    <section className="max-w-2xl" id="sessions">
      <SectionLabel>Where you are signed in{sessions.data ? ` (${sessions.data.length})` : ""}</SectionLabel>
      {sessions.isPending ? (
        <TableSkeleton rows={2} />
      ) : sessions.isError ? null : (
        <>
        {others.length > 0 && (
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
            <span>{others.length} other {others.length === 1 ? "sign-in" : "sign-ins"} besides this browser.</span>
            <Button size="sm" variant="outline" data-testid="sessions-sign-out-others"
              onClick={async () => {
                if (!(await confirm({ title: `Sign out ${others.length} other ${others.length === 1 ? "session" : "sessions"}?`, description: "This browser stays signed in. Everywhere else you will have to sign in again.", confirmLabel: "Sign them out" }))) return;
                try {
                  for (const o of others) await endMySession(o.session_ref);
                  await queryClient.invalidateQueries({ queryKey: [identityKey, "auth-sessions"] });
                  toast("Signed out everywhere else");
                } catch (err) {
                  toast(err instanceof Error ? err.message : "Could not end those sessions");
                }
              }}>
              Sign out everywhere else
            </Button>
          </div>
        )}
        <ul className="divide-y divide-border rounded-md border border-border" data-testid="my-sessions">
          {shown.map((s) => (
            <li key={s.session_ref} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm">
              <div>
                <div>
                  <span className="font-medium" data-testid="session-device">{deviceOf(s.user_agent)}</span>
                  {s.current && <span className="ml-1.5 rounded bg-wine-soft px-1.5 text-xs text-wine">this browser</span>}
                </div>
                <div className="text-xs text-muted-foreground">
                  {SIGN_IN_WORDS[s.amr]} · signed in {when(s.created_at)} · last used {when(s.last_seen_at)}
                  {s.ip ? ` · ${s.ip}` : ""}
                </div>
              </div>
              {!s.current && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={async () => {
                    if (!(await confirm({ title: "Sign this session out?", confirmLabel: "Sign out" }))) return;
                    try {
                      await endMySession(s.session_ref);
                      await queryClient.invalidateQueries({ queryKey: [identityKey, "auth-sessions"] });
                    } catch (err) {
                      toast(err instanceof Error ? err.message : "Could not end that session");
                    }
                  }}
                >
                  Sign out
                </Button>
              )}
            </li>
          ))}
        </ul>
        {hidden > 0 && (
          <button type="button" onClick={() => setAll(true)} className="mt-2 text-sm font-medium text-wine hover:underline">Show {hidden} older {hidden === 1 ? "sign-in" : "sign-ins"}</button>
        )}
        </>
      )}
    </section>
  );
}

const PERSONAL_SCOPES: KeyScope[] = ["full", "read", "mcp", "context"];
const LIFETIMES: [string, number | null][] = [["30 days", 30], ["90 days", 90], ["1 year", 365]];

function MyKeys() {
  const keys = useMyKeys();
  const queryClient = useQueryClient();
  const { identityKey, toast } = useApp();
  const confirm = useConfirm();
  const [label, setLabel] = useState("");
  const [scope, setScope] = useState<KeyScope>("read");
  const [days, setDays] = useState<number | null>(90);
  const [made, setMade] = useState<NewKey | null>(null);
  const [busy, setBusy] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: [identityKey, "keys-mine"] });

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      setMade(await createMyKey({ label: label.trim(), scopes: [scope], expires_in_days: days }));
      setLabel("");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "The key was not made");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="max-w-2xl space-y-3" id="keys" data-testid="my-keys">
      <SectionLabel>Keys for your own tools</SectionLabel>
      <p className="text-sm text-muted-foreground">
        A key lets a script or an AI client act as you, never as more than you may do. Limit it to reading, or to the AI-client endpoint, when
        that is all it needs.
      </p>
      {made && <OneTimeSecret title={`Key “${made.label}”`} value={made.secret} onDone={() => setMade(null)} />}
      <form onSubmit={create} className="flex flex-wrap items-end gap-2" data-testid="new-key">
        <Input className="w-48" placeholder="What is it for?" aria-label="Key label" value={label} onChange={(e) => setLabel(e.target.value)} />
        <select aria-label="What it may do" value={scope} onChange={(e) => setScope(e.target.value as KeyScope)}
          className="h-9 rounded-md border border-input bg-card px-2 text-sm">
          {PERSONAL_SCOPES.map((s) => <option key={s} value={s}>{SCOPE_WORDS[s]}</option>)}
        </select>
        <select aria-label="How long it lasts" value={days ?? ""} onChange={(e) => setDays(e.target.value ? Number(e.target.value) : null)}
          className="h-9 rounded-md border border-input bg-card px-2 text-sm">
          {LIFETIMES.map(([text, d]) => <option key={text} value={d ?? ""}>{text}</option>)}
        </select>
        <Button type="submit" size="sm" disabled={busy || label.trim().length < 2}>Make a key</Button>
      </form>
      {keys.isPending ? (
        <TableSkeleton rows={2} />
      ) : keys.isError ? (
        <EmptyState icon="lock" title="Keys are not available" />
      ) : keys.data.length === 0 ? (
        <p className="text-sm text-muted-foreground">You have no keys.</p>
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border">
          {keys.data.map((k) => (
            <li key={k.key_id} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm" data-testid={`key-${k.key_id}`}>
              <div>
                <div>{k.label} <span className="font-mono-id text-xs text-muted-foreground">{k.prefix}…</span></div>
                <div className="text-xs text-muted-foreground">
                  {k.scopes.map((s) => SCOPE_WORDS[s]).join(", ")} · used {when(k.last_used_at)} · {k.expires_at ? `ends ${when(k.expires_at)}` : "does not expire"}
                </div>
              </div>
              <div className="flex gap-2">
                <Button size="sm" variant="outline"
                  onClick={async () => {
                    if (!(await confirm({ title: `Replace “${k.label}”?`, description: "The old secret stops working at once.", confirmLabel: "Replace" }))) return;
                    try { setMade(await rotateKey(k.key_id)); await refresh(); } catch (err) { toast(err instanceof Error ? err.message : "Could not replace the key"); }
                  }}>Replace</Button>
                <Button size="sm" variant="outline"
                  onClick={async () => {
                    if (!(await confirm({ title: `Stop “${k.label}”?`, description: "Anything using it will be refused.", confirmLabel: "Stop key", destructive: true }))) return;
                    try { await revokeKey(k.key_id); await refresh(); } catch (err) { toast(err instanceof Error ? err.message : "Could not stop the key"); }
                  }}>Stop</Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** "Chrome on macOS", "Safari on iPhone", "Outlook add-in": enough to tell one sign-in from another (plan 29 W10). */
export function deviceOf(ua: string | null): string {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /OPR\//.test(ua) ? "Opera" : /Firefox\//.test(ua) ? "Firefox"
    : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : /Outlook|Microsoft Office/.test(ua) ? "Outlook add-in"
    : /python|httpx|curl/i.test(ua) ? "A program" : "A browser";
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android"
    : /Mac OS X|Macintosh/.test(ua) ? "macOS" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}
