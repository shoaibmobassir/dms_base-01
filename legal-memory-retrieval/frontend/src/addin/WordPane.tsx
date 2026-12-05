import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { type OpenDocument, type PlaybookChoice, createSession, getSession } from "@/api/chat";
import { ApiError, apiFetch } from "@/api/client";
import { toast as sonner } from "sonner";
import type { Attachment, Citation, PlanChoices } from "@/api/types";
import { JumpToLatest, ThreadMessages, useThreadScroll } from "@/components/chat/AssistantThread";
import { type PanelSource, sourceFromCitation } from "@/components/chat/CitationDocumentPanel";
import { Composer } from "@/components/chat/Composer";
import { useAssistantTurns } from "@/components/chat/useAssistantTurns";
import { Icon } from "@/components/common/primitives";
import { WordEditsCard } from "./WordEdits";
import type { WordHost } from "./wordHost";

/** What the server knows about the DMS document an open file says it is (``POST /api/word/identify``). */
export type WordIdentity = {
  document_id: string;
  title: string;
  matter_id: string | null;
  matter_code: string | null;
  matter_title: string | null;
  current_version: { version_id: string; version_number: number } | null;
  file_version: { version_id: string; version_number: number } | null;
  newer_saved: boolean;
  level: string;
  can_save: boolean;
};

/** One conversation per document on this device: the pane comes back to it when the file is opened again. */
const THREADS_KEY = "precentis.word.threads";
function threadFor(key: string): string | null {
  try {
    return (JSON.parse(localStorage.getItem(THREADS_KEY) || "{}") as Record<string, string>)[key] ?? null;
  } catch {
    return null;
  }
}
function rememberThread(key: string, sessionId: string | null) {
  try {
    const all = JSON.parse(localStorage.getItem(THREADS_KEY) || "{}") as Record<string, string>;
    if (sessionId) all[key] = sessionId;
    else delete all[key];
    localStorage.setItem(THREADS_KEY, JSON.stringify(all));
  } catch {
    // storage unavailable
  }
}

/**
 * The Assistant beside a Word document (plan 38, phase 6): which DMS document this is, and the same conversation
 * component as the web app, in its narrow form.
 */
export function WordPane({ host, who, onSignOut }: { host: WordHost; who: string; onSignOut: () => void }) {
  const ident = useQuery({
    queryKey: ["word-identity"],
    queryFn: async () => {
      const { documentId, versionId } = await host.identity();
      const fileName = await host.fileName();
      if (!documentId) return { fileName, doc: null as WordIdentity | null, problem: null as string | null };
      try {
        const doc = await apiFetch<WordIdentity>("/api/word/identify", {
          method: "POST",
          body: JSON.stringify({ document_id: documentId, version_id: versionId }),
        });
        return { fileName, doc, problem: null };
      } catch {
        // A file that names a document this person cannot see is treated as unfiled; nothing about it is shown.
        return { fileName, doc: null, problem: "This file is linked to a Precentis document you cannot open." };
      }
    },
  });
  const doc = ident.data?.doc ?? null;
  const threadKey = doc ? doc.document_id : `file:${ident.data?.fileName ?? ""}`;

  const turns = useAssistantTurns();
  const { messages, setMessages, streaming } = turns;
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [playbook, setPlaybook] = useState<PlaybookChoice | null>(null);
  const scroll = useThreadScroll(messages);

  // The conversation kept for this document, if there is one.
  useEffect(() => {
    if (!ident.data) return;
    const sid = threadFor(threadKey);
    setSessionId(sid);
    setMessages([]);
    if (!sid) return;
    let live = true;
    getSession(sid)
      .then((d) => live && setMessages(d.messages))
      .catch(() => {
        rememberThread(threadKey, null);
        if (live) setSessionId(null);
      });
    return () => {
      live = false;
    };
  }, [ident.data, threadKey, setMessages]);

  // The live text goes with every question (unsaved changes included); the saved DMS version is not attached.
  const attached: Attachment[] = [];
  const liveDocument = async (): Promise<OpenDocument | undefined> => {
    try {
      const [paragraphs, selection] = await Promise.all([host.paragraphs(), host.selection().catch(() => "")]);
      return {
        title: doc?.title ?? ident.data?.fileName ?? "",
        document_id: doc?.document_id ?? null,
        version_id: doc?.file_version?.version_id ?? null,
        paragraphs: paragraphs.map((p) => ({ text: p.text.slice(0, 20_000), heading: p.heading, list: p.list })).slice(0, 20_000),
        selection: selection ? selection.slice(0, 20_000) : null,
      };
    } catch {
      return undefined; // Word could not be read: the question goes without it
    }
  };

  const send = async (text: string, files: Attachment[] = attached, choose?: PlanChoices) => {
    const prompt = text.trim() || (playbook ? `Follow the playbook “${playbook.title}”.` : "");
    if (!prompt || streaming) return;
    let sid = sessionId;
    if (!sid) {
      sid = (await createSession(undefined, doc?.matter_id ?? undefined)).id;
      setSessionId(sid);
      rememberThread(threadKey, sid);
    }
    const chosen = playbook ?? undefined;
    setPlaybook(null);
    scroll.stick();
    await turns.ask(sid, prompt, files, choose, chosen, await liveDocument());
  };

  const continueAnswer = async (messageId: string, answers: Record<string, string | string[]>, asText: string, files: Attachment[]) => {
    if (!sessionId || streaming) return;
    scroll.stick();
    if ((await turns.continueAnswer(sessionId, messageId, answers)) === "conflict") void send(asText, files);
  };

  // A citation of this document selects the words in Word; any other opens in Precentis in the browser.
  const openSource = async (s: Omit<PanelSource, "nonce"> | null) => {
    if (!s) return;
    const quote = s.quotes?.[0]?.quote;
    if (doc && s.documentId === doc.document_id && quote && (await host.select(quote))) return;
    window.open(`${window.location.origin}/ui/documents/${encodeURIComponent(s.documentId)}`, "_blank", "noopener");
  };
  const openCitation = (c?: Citation) => {
    if (!c) return;
    // A passage of the open file (no DMS id): select it in Word.
    const quote = (c.quotes?.[0] as { quote?: string } | undefined)?.quote;
    if (!c.document_id) {
      if (quote) void host.select(quote);
      return;
    }
    void openSource(sourceFromCitation(c, 0));
  };

  const newConversation = () => {
    turns.stop();
    rememberThread(threadKey, null);
    setSessionId(null);
    setMessages([]);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex items-center gap-1 border-b border-border px-3 py-2">
        <span className="min-w-0 flex-1 truncate text-xs font-semibold uppercase tracking-wider text-muted-foreground">Precentis</span>
        <button type="button" title="New conversation" aria-label="New conversation" onClick={newConversation}
          className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground" data-testid="word-new">
          <Icon name="add_comment" style={{ fontSize: 17 }} />
        </button>
        <button type="button" title={`Signed in as ${who}. Sign out`} aria-label="Sign out" onClick={onSignOut}
          className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground" data-testid="word-sign-out">
          <Icon name="logout" style={{ fontSize: 17 }} />
        </button>
      </header>
      <DocumentBanner host={host} loading={ident.isPending} fileName={ident.data?.fileName ?? ""} doc={doc}
        problem={ident.data?.problem ?? null} onChanged={() => void ident.refetch()} />
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div ref={scroll.ref} onScroll={scroll.onScroll} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3 text-sm" data-testid="word-thread">
          {messages.length === 0 ? (
            <div className="space-y-2 text-xs text-muted-foreground">
              <p>Ask about this document, or about the firm's matters, precedents and authorities.</p>
              {["Summarise this document and list anything unusual.", "Which clauses depart from the firm's precedents?",
                "What dates and deadlines does this document set?"].map((s) => (
                <button key={s} type="button" onClick={() => void send(s)} data-testid="word-starter"
                  className="block w-full rounded-md border border-border px-2.5 py-1.5 text-left text-[12px] text-foreground hover:bg-secondary">{s}</button>
              ))}
            </div>
          ) : (
            <ThreadMessages
              density="pane"
              messages={messages}
              setMessages={setMessages}
              sessionId={sessionId}
              streaming={streaming}
              onSend={(t, files, choose) => void send(t, files, choose)}
              onContinue={(mid, answers, t, files) => void continueAnswer(mid, answers, t, files)}
              onOpenCitation={openCitation}
              onOpenSource={(s) => void openSource(s)}
              renderEdits={(group, messageId) => <WordEditsCard group={group} host={host} sessionId={sessionId} messageId={messageId} />}
            />
          )}
        </div>
        <JumpToLatest show={scroll.showJump} onJump={scroll.jump} className="bottom-3" />
      </div>
      <Composer
        variant="pane"
        streaming={streaming}
        disabled={false}
        uploading={false}
        attachments={[]}
        onRemoveAttachment={() => undefined}
        onOpenAttachment={() => undefined}
        playbook={playbook}
        onPlaybook={setPlaybook}
        placeholder="Ask about this document, or type / for a skill"
        onSend={(t) => void send(t)}
        onStop={turns.stop}
      />
    </div>
  );
}

type MatterRow = { matter_id: string; matter_number?: string | null; title: string; client_name?: string | null };

/**
 * Which DMS document this is, and the two ways a Word file reaches Precentis (plan 38, phase 6.4): saving a new version
 * of the document it came from, or filing a new document in a matter. Both go through the normal upload path.
 */
function DocumentBanner({ host, loading, fileName, doc, problem, onChanged }: {
  host: WordHost;
  loading: boolean;
  fileName: string;
  doc: WordIdentity | null;
  problem: string | null;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [newer, setNewer] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filing, setFiling] = useState(false);
  const [q, setQ] = useState("");
  const matters = useQuery({
    queryKey: ["word-matters", q],
    queryFn: () => apiFetch<{ items: MatterRow[] }>(`/api/word/matters?q=${encodeURIComponent(q)}`),
    enabled: filing,
  });

  const save = async (onTop: boolean) => {
    if (!doc) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.set("document_id", doc.document_id);
      const base = onTop ? doc.current_version : doc.file_version;
      if (base) form.set("base_version_id", base.version_id);
      if (onTop && base) form.set("confirm_stale_stamp", "true");
      form.set("note", note.trim());
      const name = /\.docx$/i.test(doc.title) ? doc.title : `${doc.title || fileName || "document"}.docx`;
      form.set("file", await host.file(), name);
      const out = await apiFetch<{ version_id: string; version_number: number }>("/api/word/save", { method: "POST", body: form });
      await host.setIdentity(doc.document_id, out.version_id);
      setNewer(null);
      setNote("");
      sonner.success(`Saved to Precentis as version ${out.version_number}.`);
      onChanged();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.body.includes("current_version_id")) {
        setNewer(doc.current_version?.version_number ?? 0);
        onChanged();
      }
      else setError(err instanceof Error ? err.message : "The save failed");
    } finally {
      setBusy(false);
    }
  };

  const fileIn = async (m: MatterRow) => {
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.set("matter_id", m.matter_id);
      form.set("file", await host.file(), /\.docx$/i.test(fileName) ? fileName : `${fileName || "document"}.docx`);
      const out = await apiFetch<{ document_id: string; version_id: string }>("/api/word/file", { method: "POST", body: form });
      await host.setIdentity(out.document_id, out.version_id);
      setFiling(false);
      sonner.success(`Filed in ${m.matter_number || m.title}.`);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Filing failed");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <div className="border-b border-border px-3 py-2 text-xs text-muted-foreground">Reading the document…</div>;
  if (!doc)
    return (
      <div className="space-y-1.5 border-b border-border bg-paper px-3 py-2 text-xs" data-testid="word-unfiled">
        <p className="font-medium text-foreground">{fileName || "This document"} is not in Precentis</p>
        <p className="text-muted-foreground">{problem ?? "The Assistant can still read it. File it to keep its history with the matter."}</p>
        {!filing ? (
          <button type="button" onClick={() => setFiling(true)} data-testid="word-file-open"
            className="rounded-md border border-wine/40 px-2 py-0.5 font-medium text-wine hover:bg-wine-soft">File in Precentis</button>
        ) : (
          <div className="space-y-1" data-testid="word-file">
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a matter by number, title or client"
              aria-label="Find a matter" data-testid="word-file-search"
              className="w-full rounded-md border border-border bg-card px-2 py-1 text-xs focus:border-wine/50 focus:outline-none" />
            <ul className="max-h-40 overflow-y-auto rounded-md border border-border bg-card">
              {matters.isPending && <li className="px-2 py-1 text-muted-foreground">Looking…</li>}
              {(matters.data?.items ?? []).map((m) => (
                <li key={m.matter_id}>
                  <button type="button" disabled={busy} onClick={() => void fileIn(m)} data-testid="word-file-matter"
                    className="w-full px-2 py-1 text-left hover:bg-secondary disabled:opacity-50">
                    <span className="font-mono text-[11px] text-muted-foreground">{m.matter_number}</span> {m.title}
                  </button>
                </li>
              ))}
              {matters.data && !matters.data.items.length && <li className="px-2 py-1 text-muted-foreground">No matter matches</li>}
            </ul>
            <button type="button" onClick={() => setFiling(false)} className="text-muted-foreground hover:text-foreground">Cancel</button>
          </div>
        )}
        {error && <p className="text-destructive">{error}</p>}
      </div>
    );
  return (
    <div className="space-y-1 border-b border-border bg-paper px-3 py-2 text-xs" data-testid="word-identity">
      <p className="truncate font-medium text-foreground" title={doc.title}>
        <Icon name="description" style={{ fontSize: 13 }} /> {doc.title}
        {doc.file_version && <span className="ml-1 font-mono text-muted-foreground">v{doc.file_version.version_number}</span>}
      </p>
      {doc.matter_code && <p className="truncate text-muted-foreground">{doc.matter_code} · {doc.matter_title}</p>}
      {doc.newer_saved && doc.current_version && newer === null && (
        <p className="rounded bg-amber-50 px-2 py-1 text-amber-900" data-testid="word-newer-version">
          Version {doc.current_version.version_number} has been saved in Precentis since this copy was taken.
        </p>
      )}
      {doc.can_save ? (
        newer !== null ? (
          <div className="space-y-1 rounded bg-amber-50 px-2 py-1.5 text-amber-900" data-testid="word-save-conflict">
            <p>Version {newer || "a newer one"} was saved since your copy. Saving now adds yours as the next version on top of it; nothing is lost, and History can compare them.</p>
            <div className="flex gap-1.5">
              <button type="button" disabled={busy} onClick={() => void save(true)} data-testid="word-save-on-top"
                className="rounded-md bg-primary px-2 py-0.5 font-semibold text-primary-foreground disabled:opacity-50">Save as a new version</button>
              <button type="button" onClick={() => setNewer(null)} className="rounded-md border border-amber-300 px-2 py-0.5">Cancel</button>
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 pt-0.5">
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What changed (optional)" aria-label="What changed"
              className="min-w-0 flex-1 rounded-md border border-border bg-card px-2 py-0.5 focus:border-wine/50 focus:outline-none" data-testid="word-save-note" />
            <button type="button" disabled={busy} onClick={() => void save(false)} data-testid="word-save"
              className="shrink-0 rounded-md bg-primary px-2 py-0.5 font-semibold text-primary-foreground disabled:opacity-50">
              {busy ? "Saving…" : "Save to Precentis"}
            </button>
          </div>
        )
      ) : (
        <p className="text-muted-foreground">You can read this document but not save new versions.</p>
      )}
      {error && <p className="text-destructive" data-testid="word-save-error">{error}</p>}
    </div>
  );
}
