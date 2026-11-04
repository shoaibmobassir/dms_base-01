import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { PlaybookChoice } from "@/api/chat";
import { usePlaybooks } from "@/api/playbooks";
import type { Attachment } from "@/api/types";
import { Icon } from "@/components/common/primitives";
import { cn } from "@/lib/utils";
import { attachmentKey, attachmentLabel, hasPageDrag, readPageDrag, type PageDrag } from "@/lib/pageDrag";
import { BookOpen, FileText, Paperclip, Plus, Search, ShieldCheck, Sparkles, X } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

export function Composer({
  streaming,
  disabled,
  uploading,
  attachments,
  draft,
  onRemoveAttachment,
  onDropPage,
  onOpenAttachment,
  onUpload,
  onPickDocuments,
  onSend,
  onStop,
  onDraftChange,
  playbook,
  onPlaybook,
  leading,
  hero = false,
}: {
  /** The playbook chosen for the next message ("/" or a quick action). */
  playbook?: PlaybookChoice | null;
  onPlaybook?: (p: PlaybookChoice | null) => void;
  /** Chips beside the add button: what the Assistant will use (scope, mode, forum) and the model. */
  leading?: ReactNode;
  /** The text being typed, for a preview of the plan. */
  onDraftChange?: (text: string) => void;
  /** The empty conversation: the composer sits in the middle of the page, without a rule above it. */
  hero?: boolean;
  streaming: boolean;
  disabled: boolean;
  uploading: boolean;
  attachments: Attachment[];
  /** Text placed in the box by a starter card; `nonce` changes on every pick. */
  draft?: { text: string; nonce: number };
  /** Removes one attachment, by ``attachmentKey`` (a document, or one page of it). */
  onRemoveAttachment: (key: string) => void;
  /** A page dragged in from the document viewer. */
  onDropPage?: (page: PageDrag) => void;
  onOpenAttachment: (attachment: Attachment) => void;
  onUpload: (file: File) => void;
  onPickDocuments: () => void;
  onSend: (text: string) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState("");
  const [dropping, setDropping] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    onDraftChange?.(text);
  }, [text, onDraftChange]);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  useEffect(() => {
    if (!draft) return;
    setText(draft.text);
    const el = ref.current;
    if (el) {
      el.focus();
      el.setSelectionRange(draft.text.length, draft.text.length);
    }
  }, [draft]);

  // "/" lists the playbooks the member may use; choosing one attaches it (the server reads it, plan 38).
  const slash = onPlaybook && text.startsWith("/") && !text.includes("\n") ? text.slice(1).trim().toLowerCase() : null;
  const playbooks = usePlaybooks({ kind: "instructions", enabled: slash !== null });
  const matches = slash === null ? [] : (playbooks.data ?? [])
    .filter((p) => p.title.toLowerCase().includes(slash))
    .sort((a, b) => Number(!a.title.toLowerCase().startsWith(slash)) - Number(!b.title.toLowerCase().startsWith(slash)))
    .slice(0, 8);
  const [highlight, setHighlight] = useState(0);
  useEffect(() => setHighlight(0), [slash]);
  const choosePlaybook = (p: { playbook_id: string; version: number; title: string }) => {
    onPlaybook?.({ playbook_id: p.playbook_id, version: p.version, title: p.title });
    setText("");
    ref.current?.focus();
  };

  const submit = () => {
    if (!text.trim() || streaming || disabled) return;
    onSend(text);
    setText("");
  };

  const canSend = Boolean(text.trim()) && !disabled;
  return (
    <div className={cn(hero ? "w-full px-4" : "bg-background px-4 pb-3 pt-2 lg:px-8")}>
      <div className="mx-auto max-w-3xl">
        <div
          data-testid="composer"
          onDragOver={(e) => {
            e.preventDefault();
            if (hasPageDrag(e)) {
              e.dataTransfer.dropEffect = "copy";
              setDropping(true);
            }
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDropping(false);
            // A page dragged from the document viewer, else files dropped from the computer.
            const page = readPageDrag(e);
            if (page && onDropPage) {
              onDropPage(page);
              ref.current?.focus();
              return;
            }
            for (const file of Array.from(e.dataTransfer.files)) onUpload(file);
          }}
          className={cn(
            "flex flex-col rounded-3xl border border-border bg-card shadow-md transition-all focus-within:border-wine/50 focus-within:ring-2 focus-within:ring-wine/10",
            dropping && "border-wine ring-2 ring-wine/30",
          )}
        >
          {dropping && (
            <p className="px-4 pt-3 text-xs font-medium text-wine" data-testid="composer-drop-hint">Drop the page to add it to this message</p>
          )}
          {slash !== null && (
            <ul role="listbox" aria-label="Playbooks" data-testid="composer-slash"
              className="mx-3 mt-3 max-h-60 overflow-y-auto rounded-xl border border-border bg-popover p-1 text-[13px] shadow-md">
              {matches.length === 0 && (
                <li className="px-3 py-2 text-muted-foreground">{playbooks.isPending ? "Loading playbooks…" : "No playbook matches"}</li>
              )}
              {matches.map((p, i) => (
                <li key={p.playbook_id} role="option" aria-selected={i === highlight} id={`slash-${p.playbook_id}`}>
                  <button type="button" onMouseDown={(e) => { e.preventDefault(); choosePlaybook(p); }} onMouseEnter={() => setHighlight(i)}
                    data-testid="composer-slash-option"
                    className={cn("w-full rounded-lg px-3 py-1.5 text-left", i === highlight ? "bg-secondary" : "hover:bg-secondary/60")}>
                    <span className="font-medium text-foreground">{p.title}</span>
                    {p.summary && <span className="block truncate text-xs text-muted-foreground">{p.summary}</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {playbook && (
            <div className="flex px-4 pt-3">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-wine/40 bg-wine-soft py-1 pl-2.5 pr-1 text-xs text-wine" data-testid="composer-playbook">
                <BookOpen className="h-3.5 w-3.5" />
                <span className="max-w-[260px] truncate">Playbook: {playbook.title}{playbook.version ? ` (v${playbook.version})` : ""}</span>
                <button type="button" aria-label="Remove playbook" onClick={() => onPlaybook?.(null)} className="rounded-full p-1 hover:bg-wine/10">
                  <X className="h-3 w-3" />
                </button>
              </span>
            </div>
          )}
          {(attachments.length > 0 || uploading) && (
            <div className="flex flex-wrap gap-1.5 px-4 pt-3" data-testid="composer-attachments">
              {attachments.map((a) => (
                <span
                  key={attachmentKey(a)}
                  data-testid="composer-attachment"
                  className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary/60 py-1 pl-2.5 pr-1 text-xs text-foreground"
                >
                  <button
                    type="button"
                    onClick={() => onOpenAttachment(a)}
                    title="Preview"
                    data-testid="composer-attachment-open"
                    className="inline-flex items-center gap-1.5 hover:underline"
                  >
                    <FileText className="h-3.5 w-3.5 text-muted-foreground" />
                    <span className="max-w-[200px] truncate">{attachmentLabel(a)}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Remove ${attachmentLabel(a)}`}
                    onClick={() => onRemoveAttachment(attachmentKey(a))}
                    className="rounded-full p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              {uploading && (
                <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                  <Sparkles className="h-3 w-3 animate-spin" /> Filing and indexing…
                </span>
              )}
            </div>
          )}
          <textarea
            ref={ref}
            rows={hero ? 2 : 1}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (slash !== null && matches.length) {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  setHighlight((h) => (h + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
                  return;
                }
                if ((e.key === "Enter" || e.key === "Tab") && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  choosePlaybook(matches[highlight]);
                  return;
                }
              }
              if (slash !== null && e.key === "Escape") {
                e.preventDefault();
                setText("");
                return;
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={disabled ? "The assistant is not available: no language model is set up." : onPlaybook ? "Ask, draft or review… (type / for a playbook)" : "Ask, draft or review…"}
            disabled={disabled}
            aria-label="Message"
            data-testid="chat-input"
            className="max-h-[220px] w-full resize-none bg-transparent px-5 pb-1 pt-4 text-[15.5px] leading-relaxed text-ink placeholder:text-muted-foreground focus:outline-none"
          />

          <div className="flex items-center justify-between gap-2 px-3 pb-3 pt-1 text-xs">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.docx,.txt"
                multiple
                className="hidden"
                onChange={(e) => {
                  const picked = Array.from(e.target.files ?? []);
                  e.target.value = "";
                  for (const file of picked) onUpload(file);
                }}
              />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    title="Add documents"
                    aria-label="Add documents"
                    data-testid="composer-add"
                    className="flex h-9 w-9 items-center justify-center rounded-full border border-border text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
                  >
                    <Plus className="h-4 w-4" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" side="top" className="w-56">
                  <DropdownMenuItem disabled={uploading} onSelect={() => fileRef.current?.click()}>
                    <Paperclip className="mr-2 h-3.5 w-3.5" />
                    {uploading ? "Filing document…" : "Upload files"}
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={onPickDocuments}>
                    <Search className="mr-2 h-3.5 w-3.5" />
                    Choose firm documents
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>

              {leading}
            </div>

            {streaming ? (
              <button
                type="button"
                onClick={onStop}
                data-testid="chat-stop"
                title="Stop"
                aria-label="Stop"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-ink text-background transition-opacity hover:opacity-90"
              >
                <Icon name="stop" style={{ fontSize: 18 }} />
              </button>
            ) : (
              <button
                type="button"
                onClick={submit}
                disabled={!canSend}
                data-testid="chat-send"
                title="Send"
                aria-label="Send"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground transition-all hover:opacity-90 active:scale-95 disabled:bg-secondary disabled:text-muted-foreground"
              >
                <Icon name="arrow_upward" style={{ fontSize: 20 }} />
              </button>
            )}
          </div>
        </div>
        <p className="mt-2 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground" data-testid="chat-review-note">
          <ShieldCheck className="h-3 w-3 shrink-0" />
          <span>
            AI can make mistakes. Check the cited sources before relying on an answer.
            <span className="hidden sm:inline"> Shift+Enter adds a line.</span>
          </span>
        </p>
      </div>
    </div>
  );
}
