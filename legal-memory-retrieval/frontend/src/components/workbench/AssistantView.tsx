import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { formatDate } from "@/lib/format";
import { type PlaybookChoice, createSession, getSession, listWorkspaceSessions } from "@/api/chat";
import type { Attachment, Citation, PlanChoices } from "@/api/types";
import type { WorkspaceKind } from "@/api/workspaces";
import { JumpToLatest, ThreadMessages, useThreadScroll } from "@/components/chat/AssistantThread";
import { Composer } from "@/components/chat/Composer";
import type { PanelSource } from "@/components/chat/CitationDocumentPanel";
import { useAssistantTurns } from "@/components/chat/useAssistantTurns";
import { Icon } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { attachmentKey, pageAttachment } from "@/lib/pageDrag";
import { cn } from "@/lib/utils";
import type { OpenRequest } from "./Explorer";
import { WorkflowRuns } from "./WorkflowRuns";

export type OpenDoc = { documentId: string; title: string };
export type AssistantSeed = { nonce: number } & (
  { text: string; send?: boolean; playbook?: never } |
  { playbook: PlaybookChoice; text?: never; send?: never }
);

/**
 * The Assistant in the workbench (plan 22, W3): one conversation per workspace that knows its documents. The documents
 * open in tabs go with every question (they can be left out one by one), pages dragged from a document go as page
 * references, and sources open as tabs beside the work.
 */
export function AssistantView({
  kind,
  id,
  label,
  openDocs,
  onOpen,
  seed,
  onSeedConsumed,
}: {
  kind: Exclude<WorkspaceKind, "firm">;
  id: string;
  label: string;
  openDocs: OpenDoc[];
  onOpen: (r: OpenRequest) => void;
  seed?: AssistantSeed;
  onSeedConsumed: (nonce: number) => void;
}) {
  const queryClient = useQueryClient();
  const { identityKey } = useApp();
  const [sessionId, setSessionId] = useState<string | null>(null);
  // Accepted edits change documents open in tabs: after each answer, show their new versions.
  const turns = useAssistantTurns({
    onSettled: () => void queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("document") || q.queryKey.includes("doc-commits") }),
  });
  const { messages, setMessages, streaming } = turns;
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [pages, setPages] = useState<Attachment[]>([]);
  // A playbook chosen with "/": attached to the next message, read by the server (plan 38).
  const [playbook, setPlaybook] = useState<PlaybookChoice | null>(null);
  const [draft, setDraft] = useState<{ text: string; nonce: number }>();
  const scroll = useThreadScroll(messages);
  const [loaded, setLoaded] = useState(false);
  const sentSeed = useRef<number | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [showWorkflows, setShowWorkflows] = useState(false);
  const history = useQuery({
    queryKey: [identityKey, "workspace-sessions", kind, id],
    queryFn: () => listWorkspaceSessions(kind, id),
    enabled: showHistory && identityKey !== null,
  });
  const openSession = async (sid: string) => {
    turns.stop();
    const d = await getSession(sid);
    setSessionId(sid);
    scroll.stick();
    setMessages(d.messages);
    setShowHistory(false);
  };

  // The latest conversation of this workspace, if there is one.
  useEffect(() => {
    let cancelled = false;
    setMessages([]);
    setSessionId(null);
    setLoaded(false);
    listWorkspaceSessions(kind, id)
      .then(async (sessions) => {
        if (cancelled || !sessions.length) return;
        const d = await getSession(sessions[0].id);
        if (cancelled) return;
        setSessionId(sessions[0].id);
        setMessages(d.messages);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => {
      cancelled = true;
      turns.stop();
    };
  }, [kind, id, identityKey, setMessages, turns.stop]);

  const attached: Attachment[] = [
    ...openDocs.filter((d) => !left.has(d.documentId)).map((d) => ({ document_id: d.documentId, filename: d.title || d.documentId })),
    ...pages,
  ];

  const send = async (content: string, files: Attachment[] = attached, choose?: PlanChoices) => {
    const prompt = content.trim() || (playbook ? `Follow the playbook “${playbook.title}”.` : "");
    if (!prompt || streaming) return;
    let sid = sessionId;
    if (!sid) {
      const s = await createSession(undefined, undefined, { kind, id });
      sid = s.id;
      setSessionId(sid);
    }
    if (files === attached) setPages([]);
    const chosen = playbook ?? undefined;
    setPlaybook(null);
    scroll.stick();
    await turns.ask(sid, prompt, files, choose, chosen);
  };

  // An answer that paused on questions continues with the answers; if it no longer can, they go as a message.
  const continueAnswer = async (messageId: string, answers: Record<string, string | string[]>, asText: string, files: Attachment[]) => {
    if (!sessionId || streaming) return;
    scroll.stick();
    if ((await turns.continueAnswer(sessionId, messageId, answers)) === "conflict") void send(asText, files);
  };

  // A seed fills the composer; one marked ``send`` is asked straight away, once the conversation has loaded.
  useEffect(() => {
    if (!seed || sentSeed.current === seed.nonce || (seed.send && (!loaded || streaming))) return;
    sentSeed.current = seed.nonce;
    if (seed.playbook) {
      setPlaybook(seed.playbook);
    } else if (seed.send) {
      void send(seed.text);
    } else {
      setDraft({ text: seed.text, nonce: seed.nonce });
    }
    onSeedConsumed(seed.nonce);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- send reads the latest state
  }, [seed, loaded, streaming, onSeedConsumed]);

  const openSource = (s: Omit<PanelSource, "nonce"> | null) => {
    if (!s) return;
    const q = s.quotes?.[0];
    const p = new URLSearchParams();
    if (q?.page) p.set("page", String(q.page));
    onOpen({ documentId: s.documentId, title: s.title ?? "", toSide: true, params: p.toString() });
  };
  const openCitation = (c?: Citation) => {
    if (!c?.document_id) return;
    const page = (c.quotes?.[0] as { page?: number } | undefined)?.page;
    const p = new URLSearchParams();
    if (page) p.set("page", String(page));
    if (c.chunk_id) p.set("chunk", String(c.chunk_id));
    onOpen({ documentId: String(c.document_id), title: String(c.title ?? ""), toSide: true, params: p.toString() });
  };

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="workbench-assistant">
      <div className="flex items-center gap-1 border-b border-border px-3 py-2">
        <div className="min-w-0 flex-1 truncate text-xs font-semibold uppercase tracking-wider text-muted-foreground">Assistant · {label}</div>
        <button type="button" title="Run or reopen a workflow" aria-label="Workflows"
          className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
          onClick={() => setShowWorkflows(true)} data-testid="assistant-workflows">
          <Icon name="account_tree" style={{ fontSize: 17 }} />
        </button>
        <WorkflowRuns key={identityKey} open={showWorkflows} onOpenChange={setShowWorkflows} documents={openDocs} />
        <button type="button" title="Earlier conversations in this workspace" aria-label="Earlier conversations" aria-expanded={showHistory}
          className={cn("rounded p-1 hover:bg-secondary hover:text-foreground", showHistory ? "text-wine" : "text-muted-foreground")}
          onClick={() => setShowHistory((v) => !v)} data-testid="assistant-history">
          <Icon name="history" style={{ fontSize: 17 }} />
        </button>
        {sessionId && (
          <Link to={`/chat/${encodeURIComponent(sessionId)}`} title="Open in the Assistant page" aria-label="Open in the Assistant page"
            className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground" data-testid="assistant-open-full">
            <Icon name="open_in_full" style={{ fontSize: 16 }} />
          </Link>
        )}
        <button type="button" title="New conversation" aria-label="New conversation"
          className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
          onClick={() => { turns.stop(); setSessionId(null); setMessages([]); }} data-testid="assistant-new">
          <Icon name="add_comment" style={{ fontSize: 17 }} />
        </button>
      </div>
      {showHistory && (
        <div className="max-h-56 shrink-0 overflow-y-auto border-b border-border bg-paper" data-testid="assistant-history-list">
          {history.isPending ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">Loading…</p>
          ) : !(history.data ?? []).length ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">No earlier conversations in this workspace.</p>
          ) : (
            <ul className="divide-y divide-border">
              {(history.data ?? []).map((h) => (
                <li key={h.id}>
                  <button type="button" onClick={() => void openSession(h.id)}
                    className={cn("w-full px-3 py-1.5 text-left text-xs hover:bg-secondary", h.id === sessionId && "bg-wine-soft text-wine")}>
                    <span className="block truncate font-medium">{h.title || "Untitled conversation"}</span>
                    <span className="text-muted-foreground">{formatDate(h.updated_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div ref={scroll.ref} onScroll={scroll.onScroll} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3 text-sm" data-testid="assistant-thread">
          {messages.length === 0 ? (
            <div className="space-y-2 text-xs text-muted-foreground">
              <p>Ask about the documents of this workspace. The ones open in tabs go with your question; drag a page here to point at it.</p>
              {(openDocs.length === 0
                ? ["What is in this workspace, and what is each document about?", "List the key dates and deadlines across this workspace's documents.",
                  "Which documents here mention a hearing, an order or a deadline?"]
                : openDocs.length === 1
                  ? [`Summarise “${openDocs[0].title || "the open document"}” in a page.`, "What deadlines or dates does it set?",
                    "Compare the open document with the firm's precedents on the same points and note where it departs."]
                  : ["Summarise the open documents and what each one argues.", "What deadlines or dates appear in these documents?",
                    "Compare the relief sought in the open documents."]).map((s) => (
                <button key={s} type="button" className="block w-full rounded-md border border-border px-2.5 py-1.5 text-left text-[12px] text-foreground hover:bg-secondary"
                  onClick={() => void send(s)} data-testid="assistant-starter">{s}</button>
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
              onOpenSource={openSource}
            />
          )}
        </div>
        <JumpToLatest show={scroll.showJump} onJump={scroll.jump} className="bottom-3" />
      </div>
      <div data-testid="assistant-composer">
        <Composer
          variant="pane"
          streaming={streaming}
          disabled={false}
          uploading={false}
          draft={draft}
          attachments={pages}
          onRemoveAttachment={(key) => setPages((prev) => prev.filter((x) => attachmentKey(x) !== key))}
          onDropPage={(page) => {
            const att = pageAttachment(page);
            setPages((prev) => (prev.some((a) => attachmentKey(a) === attachmentKey(att)) ? prev : [...prev, att]));
          }}
          onOpenAttachment={(a) => openSource({ documentId: a.document_id, title: a.filename, label: "Attached page", quotes: [] })}
          playbook={playbook}
          onPlaybook={setPlaybook}
          placeholder="Ask about these documents, or type / for a skill"
          onSend={(t) => void send(t)}
          onStop={turns.stop}
          context={openDocs.length > 0 ? openDocs.map((d) => {
            const off = left.has(d.documentId);
            return (
              <button key={d.documentId} type="button" aria-pressed={!off}
                title={off ? "Not sent — click to include" : "Sent with your question — click to leave out"}
                onClick={() => setLeft((prev) => { const n = new Set(prev); if (n.has(d.documentId)) n.delete(d.documentId); else n.add(d.documentId); return n; })}
                className={cn("flex max-w-[180px] items-center gap-1 rounded-full border px-2 py-0.5 text-xs",
                  off ? "border-dashed border-border text-muted-foreground line-through" : "border-wine/40 bg-wine-soft text-wine")}
                data-testid="assistant-context-doc">
                <Icon name="description" style={{ fontSize: 12 }} /> <span className="truncate">{d.title || d.documentId}</span>
              </button>
            );
          }) : undefined}
        />
      </div>
    </div>
  );
}
