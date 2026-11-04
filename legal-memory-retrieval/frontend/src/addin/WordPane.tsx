import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { type OpenDocument, type PlaybookChoice, createSession, getSession } from "@/api/chat";
import { apiFetch } from "@/api/client";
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
      <DocumentBanner loading={ident.isPending} fileName={ident.data?.fileName ?? ""} doc={doc} problem={ident.data?.problem ?? null} />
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
        placeholder="Ask about this document, or type / for a playbook"
        onSend={(t) => void send(t)}
        onStop={turns.stop}
      />
    </div>
  );
}

function DocumentBanner({ loading, fileName, doc, problem }: { loading: boolean; fileName: string; doc: WordIdentity | null; problem: string | null }) {
  if (loading) return <div className="border-b border-border px-3 py-2 text-xs text-muted-foreground">Reading the document…</div>;
  if (!doc)
    return (
      <div className="border-b border-border bg-paper px-3 py-2 text-xs" data-testid="word-unfiled">
        <p className="font-medium text-foreground">{fileName || "This document"} is not in Precentis</p>
        <p className="text-muted-foreground">{problem ?? "The Assistant can still read it. File it to keep its history with the matter."}</p>
      </div>
    );
  return (
    <div className="border-b border-border bg-paper px-3 py-2 text-xs" data-testid="word-identity">
      <p className="truncate font-medium text-foreground" title={doc.title}>
        <Icon name="description" style={{ fontSize: 13 }} /> {doc.title}
        {doc.file_version && <span className="ml-1 font-mono text-muted-foreground">v{doc.file_version.version_number}</span>}
      </p>
      {doc.matter_code && <p className="truncate text-muted-foreground">{doc.matter_code} · {doc.matter_title}</p>}
      {doc.newer_saved && doc.current_version && (
        <p className="mt-1 rounded bg-amber-50 px-2 py-1 text-amber-900" data-testid="word-newer-version">
          Version {doc.current_version.version_number} has been saved in Precentis since this copy was taken.
        </p>
      )}
      {!doc.can_save && <p className="mt-1 text-muted-foreground">You can read this document but not save new versions.</p>}
    </div>
  );
}
