import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { toast as sonner } from "sonner";
import { setIdentity, UNAUTHORIZED_EVENT } from "@/api/client";
import { Toaster } from "@/components/ui/sonner";
import { AppContext, type AppContextValue } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { WordPane } from "./WordPane";
import { DOC_PROP, VERSION_PROP, officeHost, onStandInChange, setStandIn, standIn, standInHost, standInParagraphs, standInRevision } from "./wordHost";

/** The pane's own session (a bearer token from a one-time ticket), kept on this device for this pane. */
type PaneSession = { token: string; member_id: string; name: string; expires_at: string };
const SESSION_KEY = "precentis.word.session";

function readSession(): PaneSession | null {
  try {
    const s = JSON.parse(localStorage.getItem(SESSION_KEY) || "null") as PaneSession | null;
    return s && new Date(s.expires_at).getTime() > Date.now() ? s : null;
  } catch {
    return null;
  }
}

function writeSession(s: PaneSession | null) {
  try {
    if (s) localStorage.setItem(SESSION_KEY, JSON.stringify(s));
    else localStorage.removeItem(SESSION_KEY);
  } catch {
    // storage unavailable: the session lasts while the pane is open
  }
}

const SAMPLE = [
  "# Mutual Non-Disclosure Agreement",
  "This Agreement is made between Lotus Renewables Private Limited and Harbour Grid Services Limited.",
  "## 1. Confidential Information",
  "Confidential Information means any information disclosed by one party to the other, in any form, that is marked confidential.",
  "## 2. Term",
  "This Agreement continues for five years from the date of signature.",
  "## 3. Governing law",
  "This Agreement is governed by the laws of England and Wales.",
];

/**
 * The Word pane's shell (plan 38, phase 6): signs in, then shows the pane. Outside Word it draws a stand-in document
 * beside the pane, so the pane can be developed and tested in a browser.
 */
export function WordApp({ inWord }: { inWord: boolean }) {
  const host = inWord ? officeHost : standInHost;
  const [session, setSession] = useState<PaneSession | null>(() => readSession());
  const [signing, setSigning] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    setIdentity({ bearer: session?.token ?? null, apiKey: null, memberId: null });
  }, [session]);

  const signOut = useCallback(() => {
    const token = session?.token;
    writeSession(null);
    setSession(null);
    setIdentity({ bearer: null });
    if (token) void fetch("/api/word/logout", { method: "POST", headers: { Authorization: `Bearer ${token}` } }).catch(() => undefined);
  }, [session]);

  useEffect(() => {
    const expired = () => {
      writeSession(null);
      setSession(null);
      setProblem("Your Precentis sign-in in Word has ended. Sign in again.");
    };
    window.addEventListener(UNAUTHORIZED_EVENT, expired);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, expired);
  }, []);

  const signIn = async () => {
    setSigning(true);
    setProblem(null);
    try {
      const message = await host.dialog(`${window.location.origin}/ui/addin/word-signin.html`);
      const { ticket } = JSON.parse(message) as { ticket?: string };
      if (!ticket) throw new Error("The sign-in window did not finish");
      const res = await fetch("/api/word/handoff/exchange", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ticket }),
      });
      if (!res.ok) throw new Error(res.status === 401 ? "That sign-in expired. Try again." : `Precentis refused the sign-in (${res.status})`);
      const s = (await res.json()) as PaneSession;
      writeSession(s);
      setSession(s);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setSigning(false);
    }
  };

  const ctx = useMemo<AppContextValue>(
    () => ({
      boot: { phase: "ready" },
      authOptions: { oidc: false, apiKey: false, password: false, mfaRequired: false, firmSlug: null, anyFirmSignIn: false },
      firm: null,
      authEnabled: true,
      me: session ? ({ member_id: session.member_id, name: session.name } as AppContextValue["me"]) : null,
      personas: [],
      identityKey: session ? `word:${session.member_id}` : null,
      setPersona: () => undefined,
      signIn: async () => undefined,
      adoptSession: async () => undefined,
      signOut,
      retryBoot: () => undefined,
      toast: (msg, opts) => sonner(msg, opts?.action ? { action: opts.action } : undefined),
    }),
    [session, signOut],
  );

  const pane = session ? (
    <WordPane host={host} who={session.name} onSignOut={signOut} />
  ) : (
    <div className="flex h-full flex-col justify-center gap-3 p-6 text-sm" data-testid="word-signed-out">
      <h1 className="font-display text-xl text-ink">Precentis for Word</h1>
      <p className="text-muted-foreground">
        Ask about this document and the firm's records, get changes as tracked revisions, and save it back to the right
        matter.
      </p>
      <button
        type="button"
        onClick={() => void signIn()}
        disabled={signing}
        data-testid="word-sign-in"
        className="self-start rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground disabled:opacity-60"
      >
        {signing ? "Waiting for the sign-in window…" : "Sign in to Precentis"}
      </button>
      {problem && <p className="text-xs text-destructive" data-testid="word-sign-in-problem">{problem}</p>}
    </div>
  );

  return (
    <AppContext.Provider value={ctx}>
      {inWord ? <div className="h-screen bg-background">{pane}</div> : <StandInLayout>{pane}</StandInLayout>}
      <Toaster />
    </AppContext.Provider>
  );
}

/** Outside Word: an editable stand-in document on the left, the pane at task-pane width on the right. */
function StandInLayout({ children }: { children: React.ReactNode }) {
  // Set up during the first render, before the pane (a child) reads the document.
  useState(() => {
    if (standIn.paragraphs.length) return;
    // ?doc=&ver= stands in for a copy taken from Precentis (its custom properties).
    const q = new URLSearchParams(window.location.search);
    const props: Record<string, string> = {};
    if (q.get("doc")) props[DOC_PROP] = q.get("doc")!;
    if (q.get("ver")) props[VERSION_PROP] = q.get("ver")!;
    setStandIn({ paragraphs: standInParagraphs(SAMPLE), props });
  });
  useSyncExternalStore(onStandInChange, standInRevision);
  const doc = standIn;
  return (
    <div className="flex h-screen bg-secondary/40">
      <main className="min-w-0 flex-1 overflow-y-auto p-8" data-testid="standin-document">
        <div className="mx-auto max-w-2xl rounded-sm bg-white px-12 py-10 text-[15px] leading-relaxed text-black shadow-md">
          <p className="mb-6 text-xs uppercase tracking-wider text-neutral-400">Stand-in for Word · {doc.name}</p>
          {doc.paragraphs.map((p, i) => {
            const marked = doc.selected && p.text.toLowerCase().includes(doc.selected);
            const Tag = p.heading === 1 ? "h1" : p.heading ? "h2" : "p";
            return (
              <Tag
                key={i}
                className={cn(
                  p.heading === 1 ? "mb-4 text-2xl font-semibold" : p.heading ? "mb-2 mt-5 text-lg font-semibold" : "mb-3",
                  marked && "bg-yellow-200",
                )}
                data-testid="standin-paragraph"
              >
                {(() => {
                  // A tracked change shows the old words struck through before the new ones, as Word does.
                  const rev = doc.revisions.find((r) => r.paragraph === i && p.text.includes(r.proposed));
                  if (!rev) return p.text;
                  const at = p.text.indexOf(rev.proposed);
                  return (
                    <>
                      {p.text.slice(0, at)}
                      <del className="text-red-700" data-testid="standin-deleted">{rev.original}</del>
                      <ins className="text-blue-700 underline" data-testid="standin-inserted">{rev.proposed}</ins>
                      {p.text.slice(at + rev.proposed.length)}
                    </>
                  );
                })()}
              </Tag>
            );
          })}
        </div>
      </main>
      <aside className="w-[360px] shrink-0 border-l border-border bg-background" data-testid="word-pane">
        {children}
      </aside>
    </div>
  );
}
