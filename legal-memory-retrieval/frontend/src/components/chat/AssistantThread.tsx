import { useLayoutEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import type { Attachment, Citation, PlanChoices } from "@/api/types";
import { AssistantMessage } from "@/components/chat/AssistantMessage";
import type { PanelSource } from "@/components/chat/CitationDocumentPanel";
import type { EditGroup } from "@/components/chat/MessageParts";
import { askedAsSearch, searchResultOf, type UiMessage } from "@/components/chat/chatTypes";
import type { ChatMode } from "@/components/chat/ModeToggle";
import { SearchAnswer } from "@/components/chat/SearchAnswer";
import { Icon } from "@/components/common/primitives";
import { attachmentLabel } from "@/lib/pageDrag";
import { cn } from "@/lib/utils";
import { FileText } from "lucide-react";

/**
 * One conversation, drawn the same way wherever the Assistant appears (plan 38, phase 3.4): the Assistant page, the
 * workbench side panel and the Word add-in. The host owns the session, the composer's surroundings and where sources
 * open; the thread owns how messages look and what can be done with them (edit the last question, retry, answer the
 * Assistant's questions, choose where to search).
 *
 * ``density``: "page" for the full-width Assistant, "pane" for a narrow side panel or task pane.
 */
export type ThreadDensity = "page" | "pane";

/** Follow the answer only while the reader is at the bottom; scrolling up to read stops it. */
export function useThreadScroll(messages: unknown[]) {
  const ref = useRef<HTMLDivElement>(null);
  const stuck = useRef(true);
  const [showJump, setShowJump] = useState(false);
  const onScroll = () => {
    const el = ref.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    stuck.current = near;
    setShowJump(!near);
  };
  const jump = () => {
    stuck.current = true;
    setShowJump(false);
    ref.current?.scrollTo({ top: ref.current.scrollHeight, behavior: "smooth" });
  };
  /** The next change scrolls to the bottom again (a message was sent, a thread was opened). */
  const stick = () => {
    stuck.current = true;
  };
  useLayoutEffect(() => {
    const el = ref.current;
    if (!stuck.current || !el) return;
    // A checked Search answer arrives whole: show its question and its beginning, not its end, and stay there while
    // suggestions arrive underneath.
    const last = messages[messages.length - 1] as UiMessage | undefined;
    if (last && !last.search && searchResultOf(last)) {
      const asked = el.querySelectorAll('[data-testid="thread-user-message"]');
      const question = asked[asked.length - 1];
      if (question) {
        stuck.current = false;
        // Only the thread moves (scrollIntoView would also shift the clipped page around it).
        el.scrollTop += question.getBoundingClientRect().top - el.getBoundingClientRect().top - 8;
        setShowJump(el.scrollHeight - el.scrollTop - el.clientHeight >= 80);
        return;
      }
    }
    el.scrollTo({ top: el.scrollHeight });
  }, [messages]);
  return { ref, onScroll, showJump, jump, stick };
}

export function JumpToLatest({ show, onJump, className }: { show: boolean; onJump: () => void; className?: string }) {
  if (!show) return null;
  return (
    <button
      type="button"
      onClick={onJump}
      data-testid="chat-jump-latest"
      className={cn(
        "absolute left-1/2 z-10 inline-flex -translate-x-1/2 items-center gap-1 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground shadow-md hover:bg-secondary",
        className ?? "bottom-32",
      )}
    >
      <Icon name="arrow_downward" style={{ fontSize: 14 }} /> Jump to latest
    </button>
  );
}

export function ThreadMessages({
  messages,
  setMessages,
  sessionId,
  streaming,
  density = "page",
  onSend,
  onContinue,
  onUpload,
  onOpenCitation,
  onOpenSource,
  renderEdits,
}: {
  messages: UiMessage[];
  setMessages: Dispatch<SetStateAction<UiMessage[]>>;
  sessionId?: string | null;
  streaming: boolean;
  density?: ThreadDensity;
  /** Ask (again): a new question, an edited or retried one, or the same one with a chosen scope. */
  onSend: (text: string, files: Attachment[], choose?: PlanChoices, mode?: ChatMode) => void;
  /** Continue an answer that paused on questions. */
  onContinue: (messageId: string, answers: Record<string, string | string[]>, asText: string, files: Attachment[]) => void;
  onUpload?: (file: File) => Promise<Attachment | null>;
  onOpenCitation: (c?: Citation) => void;
  onOpenSource: (s: Omit<PanelSource, "nonce"> | null) => void;
  /** Suggested edits to a document outside the DMS (the Word pane places them as tracked changes). */
  renderEdits?: (group: EditGroup, messageId?: string) => ReactNode;
}) {
  const pane = density === "pane";
  // Editing the last question: the answer to it is dropped and the new wording is sent.
  const [editingAt, setEditingAt] = useState<number | null>(null);
  const [editText, setEditText] = useState("");
  // An edited or retried question is sent the way it was first asked.
  const lastMode = (): ChatMode => (askedAsSearch(messages[messages.length - 2]) ? "search" : "assistant");
  const again = (text: string, files: Attachment[]) => {
    const mode = lastMode();
    setEditingAt(null);
    setMessages((prev) => prev.slice(0, -2));
    onSend(text, files, undefined, mode);
  };
  const openAttached = (f: Attachment) =>
    f.document_id && onOpenSource({ documentId: f.document_id, title: f.filename, label: "Attached document", quotes: [] });

  return (
    <>
      {messages.map((m, i) =>
        m.role === "user" ? (
          <div key={m.id ?? i} className={cn("flex flex-col items-end gap-1", pane && "ml-6")} data-testid="thread-user-message">
            {(m.files ?? []).length > 0 && (
              <div className={cn("flex flex-wrap justify-end gap-1", pane ? "max-w-full" : "max-w-[85%]")} data-testid="message-attachments">
                {(m.files ?? []).map((f) => (
                  <button
                    key={`${f.document_id ?? f.filename}:${f.reference ? `${f.reference.unit}${f.reference.number}` : ""}`}
                    type="button"
                    onClick={() => openAttached(f)}
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-0.5 text-xs text-foreground hover:bg-secondary"
                  >
                    <FileText className="h-3 w-3 text-muted-foreground" />
                    <span className={cn("truncate", pane ? "max-w-[160px]" : "max-w-[220px]")}>{attachmentLabel(f)}</span>
                  </button>
                ))}
              </div>
            )}
            {editingAt === i ? (
              <div className={cn("w-full space-y-2", !pane && "max-w-[85%]")} data-testid="message-edit">
                <textarea
                  autoFocus
                  value={editText}
                  onChange={(e) => setEditText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && editText.trim()) {
                      e.preventDefault();
                      again(editText, m.files ?? []);
                    }
                    if (e.key === "Escape") setEditingAt(null);
                  }}
                  rows={3}
                  aria-label="Edit your message"
                  className={cn(
                    "w-full resize-none border border-border bg-card leading-relaxed focus:outline-none focus-visible:border-wine/50",
                    pane ? "rounded-lg px-2.5 py-1.5 text-[13px]" : "rounded-2xl px-4 py-3 text-[15px]",
                  )}
                />
                <div className="flex justify-end gap-2">
                  <button type="button" onClick={() => setEditingAt(null)} className="rounded-full border border-border px-3 py-1.5 text-xs font-medium hover:bg-secondary">
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={!editText.trim()}
                    onClick={() => again(editText, m.files ?? [])}
                    data-testid="message-edit-send"
                    className="rounded-full bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:opacity-50"
                  >
                    Send
                  </button>
                </div>
              </div>
            ) : (
              <div
                className={cn(
                  "whitespace-pre-wrap bg-secondary leading-relaxed text-foreground",
                  pane ? "rounded-lg px-3 py-2 text-[13px]" : "max-w-[85%] rounded-3xl px-4 py-2.5 text-[15.5px]",
                )}
              >
                {m.content}
              </div>
            )}
            <div className="flex items-center gap-2 px-1 text-xs text-muted-foreground">
              {m.created_at && !pane && (
                <time dateTime={m.created_at}>{new Date(m.created_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</time>
              )}
              {i === messages.length - 2 && !streaming && editingAt !== i && (
                <button
                  type="button"
                  onClick={() => {
                    setEditText(m.content);
                    setEditingAt(i);
                  }}
                  data-testid="message-edit-open"
                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 hover:bg-secondary hover:text-foreground"
                >
                  <Icon name="edit" style={{ fontSize: 14 }} /> Edit
                </button>
              )}
            </div>
          </div>
        ) : searchResultOf(m) || m.search || askedAsSearch(messages[i - 1]) ? (
          <div key={m.id ?? i} className={cn(pane && "text-[13px]")} data-testid="thread-answer">
            <SearchAnswer
              message={m}
              question={messages[i - 1]?.content ?? ""}
              isLast={i === messages.length - 1}
              streaming={streaming}
              onOpenSource={onOpenSource}
              onAsk={(text) => onSend(text, [], undefined, "search")}
            />
          </div>
        ) : (
          <div key={m.id ?? i} className={cn(pane && "text-[13px]")} data-testid="thread-answer">
            <AssistantMessage
              message={m}
              sessionId={sessionId ?? undefined}
              isLast={i === messages.length - 1}
              onOpenCitation={onOpenCitation}
              onOpenSource={onOpenSource}
              renderEdits={renderEdits}
              onAnswer={(text, files) => onSend(text, files)}
              onUpload={onUpload ?? (async () => null)}
              onContinue={onContinue}
              onChooseScope={(o) => {
                const asked = messages[i - 1];
                if (asked?.role === "user")
                  onSend(asked.content, asked.files ?? [], { scope: o.kind === "firm" ? { kind: "firm" } : { kind: "matter", value: o.value } });
              }}
              onRetry={m.prompt ? () => again(m.prompt!, m.promptFiles ?? []) : undefined}
            />
          </div>
        ),
      )}
    </>
  );
}
