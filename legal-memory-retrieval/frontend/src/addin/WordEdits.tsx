import { useState } from "react";
import { decideEdit } from "@/api/chat";
import type { EditProposal } from "@/api/types";
import type { EditGroup } from "@/components/chat/MessageParts";
import { cn } from "@/lib/utils";
import type { WordHost } from "./wordHost";

/** Where one suggestion stands in Word. "tracked": placed as a revision, not yet accepted or rejected. */
type InWord = "pending" | "tracked" | "accepted" | "rejected" | "dismissed";
const STATE_KEY = "precentis.word.edits";

function saved(key: string): InWord | null {
  try {
    return (JSON.parse(localStorage.getItem(STATE_KEY) || "{}") as Record<string, InWord>)[key] ?? null;
  } catch {
    return null;
  }
}
function save(key: string, state: InWord) {
  try {
    const all = JSON.parse(localStorage.getItem(STATE_KEY) || "{}") as Record<string, InWord>;
    all[key] = state;
    localStorage.setItem(STATE_KEY, JSON.stringify(all));
  } catch {
    // storage unavailable: the card forgets on reload, Word keeps the revisions
  }
}

/**
 * Suggested edits to the document open in Word (plan 38, phase 6.3). Each goes in as a tracked change only where its
 * words appear exactly once; anything else is refused with the reason, never guessed. Accept and reject act on the
 * revisions this pane made, not on anyone else's.
 */
export function WordEditsCard({ group, host, sessionId, messageId }: {
  group: EditGroup;
  host: WordHost;
  sessionId: string | null;
  messageId?: string;
}) {
  const key = (e: EditProposal) => `${messageId ?? "live"}:${e.id}`;
  const [state, setState] = useState<Record<string, InWord>>(() =>
    Object.fromEntries(group.edits.map((e) => [e.id, saved(key(e)) ?? (e.status === "rejected" ? "dismissed" : "pending")])));
  const [problem, setProblem] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const set = (e: EditProposal, next: InWord) => {
    setState((s) => ({ ...s, [e.id]: next }));
    save(key(e), next);
  };
  const record = (e: EditProposal, status: "accepted" | "rejected") => {
    if (sessionId && messageId) void decideEdit(sessionId, messageId, e.id, status).catch(() => undefined);
  };

  const place = async (e: EditProposal) => {
    const out = await host.track(e.original, e.proposed);
    if (out.ok) {
      set(e, "tracked");
      setProblem((p) => ({ ...p, [e.id]: "" }));
      record(e, "accepted");
    } else setProblem((p) => ({ ...p, [e.id]: out.reason }));
    return out.ok;
  };
  const decide = async (e: EditProposal, accept: boolean) => {
    const out = await host.resolve(e.original, e.proposed, accept);
    if (out.ok) set(e, accept ? "accepted" : "rejected");
    else setProblem((p) => ({ ...p, [e.id]: out.reason }));
  };
  const placeAll = async () => {
    setBusy(true);
    try {
      for (const e of group.edits) if (state[e.id] === "pending") await place(e);
    } finally {
      setBusy(false);
    }
  };
  const pending = group.edits.filter((e) => state[e.id] === "pending").length;

  return (
    <div className="mt-3 rounded-lg border border-border bg-card text-[12.5px]" data-testid="word-edits">
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
        <span className="font-medium text-foreground">{group.edits.length} suggested {group.edits.length === 1 ? "change" : "changes"}</span>
        {pending > 1 && (
          <button type="button" disabled={busy} onClick={() => void placeAll()} data-testid="word-edits-track-all"
            className="rounded-md border border-wine/40 px-2 py-0.5 text-xs font-medium text-wine hover:bg-wine-soft disabled:opacity-50">
            Track all in Word
          </button>
        )}
      </div>
      <ul className="divide-y divide-border">
        {group.edits.map((e) => {
          const s = state[e.id];
          return (
            <li key={e.id} className="space-y-1.5 px-3 py-2" data-testid="word-edit" data-state={s}>
              {e.original && <p className={cn("text-muted-foreground", s !== "rejected" && "line-through")}>{e.original}</p>}
              {e.proposed && <p className={cn("text-foreground", s === "rejected" && "line-through opacity-60")}>{e.proposed}</p>}
              {e.reason && <p className="text-xs text-muted-foreground">{e.reason}</p>}
              {problem[e.id] && <p className="text-xs text-destructive" data-testid="word-edit-problem">{problem[e.id]}</p>}
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                {s === "pending" && (
                  <>
                    <button type="button" onClick={() => void place(e)} data-testid="word-edit-track"
                      className="rounded-md bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground">Track in Word</button>
                    <button type="button" onClick={() => { set(e, "dismissed"); record(e, "rejected"); }}
                      className="rounded-md border border-border px-2 py-0.5 text-xs hover:bg-secondary">Dismiss</button>
                  </>
                )}
                {s === "tracked" && (
                  <>
                    <span className="text-xs text-muted-foreground">Tracked change in Word</span>
                    <button type="button" onClick={() => void decide(e, true)} data-testid="word-edit-accept"
                      className="rounded-md border border-border px-2 py-0.5 text-xs hover:bg-secondary">Accept</button>
                    <button type="button" onClick={() => void decide(e, false)} data-testid="word-edit-reject"
                      className="rounded-md border border-border px-2 py-0.5 text-xs hover:bg-secondary">Reject</button>
                  </>
                )}
                {s === "accepted" && <span className="text-xs text-muted-foreground">Accepted in Word</span>}
                {s === "rejected" && <span className="text-xs text-muted-foreground">Rejected in Word</span>}
                {s === "dismissed" && <span className="text-xs text-muted-foreground">Dismissed</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
