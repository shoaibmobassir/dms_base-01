import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { PlaybookChoice } from "@/api/chat";
import { usePlaybooks, type PlaybookSummary } from "@/api/playbooks";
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
  onPrompt,
  leading,
  context,
  placeholder,
  variant = "page",
  addItems,
  hero = false,
}: {
  /** Extra entries for the "+" menu (matters, clients, projects, library, people…); replaces "Choose firm documents". */
  addItems?: ReactNode;
  /** "pane": the narrow composer of a side panel or task pane (the workbench, the Word add-in). */
  variant?: "page" | "pane";
  /** Shown above the box's attachments: e.g. the workbench's open documents, each of which can be left out. */
  context?: ReactNode;
  placeholder?: string;
  /** The playbook chosen for the next message ("/" or a quick action). */
  playbook?: PlaybookChoice | null;
  onPlaybook?: (p: PlaybookChoice | null) => void;
  /** Saved prompts appear in the "/" list too; choosing one hands it here (to fill in its questions). */
  onPrompt?: (p: PlaybookSummary) => void;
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
  /** Without it (and without ``onPickDocuments``) the box has no add button. */
  onUpload?: (file: File) => void;
  onPickDocuments?: () => void;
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
  const playbooks = usePlaybooks({ kind: onPrompt ? undefined : "instructions", enabled: slash !== null });
  const matches = slash === null ? [] : (playbooks.data ?? [])
    .filter((p) => p.kind === "instructions" || (onPrompt && (p.kind as string) === "prompt"))
    .filter((p) => p.title.toLowerCase().includes(slash))
    .sort((a, b) => Number(!a.title.toLowerCase().startsWith(slash)) - Number(!b.title.toLowerCase().startsWith(slash)))
    .slice(0, 8);
  const [highlight, setHighlight] = useState(0);
  useEffect(() => setHighlight(0), [slash]);
  const choosePlaybook = (p: PlaybookSummary) => {
    if ((p.kind as string) === "prompt" && onPrompt) {
      onPrompt(p);
      setText("");
      return;
    }
    onPlaybook?.({ playbook_id: p.playbook_id, version: p.version, title: p.title });
    setText("");
    ref.current?.focus();
  };

  // A chosen playbook can go on its own: the host words the request ("Follow the playbook …").
  const submit = () => {
    if ((!text.trim() && !playbook) || streaming || disabled) return;
    onSend(text);
    setText("");
  };

  const canSend = Boolean(text.trim() || playbook) && !disabled;
  const pane = variant === "pane";
  return (
    <div className={cn(pane ? "border-t border-border p-2" : hero ? "w-full px-4" : "bg-background px-4 pb-3 pt-2 lg:px-8")}>
      <div className={cn(!pane && "mx-auto max-w-3xl")}>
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
            if (onUpload) for (const file of Array.from(e.dataTransfer.files)) onUpload(file);
          }}
          className={cn(
            "flex flex-col border border-border bg-card transition-all",
            pane ? "rounded-xl" : "rounded-3xl shadow-md",
            "focus-within:border-wine/50 focus-within:ring-2 focus-within:ring-wine/10",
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
                <li className="px-3 py-2 text-muted-foreground">{playbooks.isPending ? "Loading skills…" : onPrompt ? "No skill or prompt matches" : "No skill matches"}</li>
              )}
              {matches.map((p, i) => (
                <li key={p.playbook_id} role="option" aria-selected={i === highlight} id={`slash-${p.playbook_id}`}>
                  <button type="button" onMouseDown={(e) => { e.preventDefault(); choosePlaybook(p); }} onMouseEnter={() => setHighlight(i)}
                    data-testid="composer-slash-option"
                    className={cn("w-full rounded-lg px-3 py-1.5 text-left", i === highlight ? "bg-secondary" : "hover:bg-secondary/60")}>
                    <span className="font-medium text-foreground">{p.title}</span>
                    {(p.kind as string) === "prompt" && <span className="ml-2 rounded-full bg-secondary px-1.5 text-[10px] uppercase tracking-wide text-muted-foreground">Prompt</span>}
                    {p.summary && <span className="block truncate text-xs text-muted-foreground">{p.summary}</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {context && <div className={cn("flex flex-wrap gap-1", pane ? "px-2.5 pt-2" : "px-4 pt-3")}>{context}</div>}
          {playbook && (
            <div className={cn("flex", pane ? "px-2.5 pt-2" : "px-4 pt-3")}>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-wine/40 bg-wine-soft py-1 pl-2.5 pr-1 text-xs text-wine" data-testid="composer-playbook">
                <BookOpen className="h-3.5 w-3.5" />
                <span className="max-w-[260px] truncate">Skill: {playbook.title}{playbook.version ? ` (v${playbook.version})` : ""}</span>
                <button type="button" aria-label="Remove skill" onClick={() => onPlaybook?.(null)} className="rounded-full p-1 hover:bg-wine/10">
                  <X className="h-3 w-3" />
                </button>
              </span>
            </div>
          )}
          {(attachments.length > 0 || uploading) && (
            <div className={cn("flex flex-wrap gap-1.5", pane ? "px-2.5 pt-2" : "px-4 pt-3")} data-testid="composer-attachments">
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
            rows={hero || pane ? 2 : 1}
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
            placeholder={disabled ? "The assistant is not available: no language model is set up." : placeholder ?? (onPlaybook ? "Ask, draft or review… (+ to add matters and documents, / for a skill)" : "Ask, draft or review…")}
            disabled={disabled}
            aria-label="Message"
            data-testid="chat-input"
            className={cn(
              "max-h-[220px] w-full resize-none bg-transparent leading-relaxed text-ink placeholder:text-muted-foreground focus:outline-none",
              pane ? "px-3 pb-1 pt-2 text-[13px]" : "px-5 pb-1 pt-4 text-[15.5px]",
            )}
          />

          <div className={cn("flex items-center justify-between gap-2 pt-1 text-xs", pane ? "px-2 pb-2" : "px-3 pb-3")}>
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
                  if (onUpload) for (const file of picked) onUpload(file);
                }}
              />
              {(onUpload || onPickDocuments || addItems) && <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    title={addItems ? "Add to the conversation" : "Add documents"}
                    aria-label={addItems ? "Add to the conversation" : "Add documents"}
                    data-testid="composer-add"
                    className="flex h-9 w-9 items-center justify-center rounded-full border border-border text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
                  >
                    <Plus className="h-4 w-4" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" side="top" className="w-60">
                  {onUpload && <DropdownMenuItem disabled={uploading} onSelect={() => fileRef.current?.click()}>
                    <Paperclip className="mr-2 h-3.5 w-3.5" />
                    {uploading ? "Filing document…" : "Upload files"}
                  </DropdownMenuItem>}
                  {addItems ?? (onPickDocuments && <DropdownMenuItem onSelect={onPickDocuments}>
                    <Search className="mr-2 h-3.5 w-3.5" />
                    Choose firm documents
                  </DropdownMenuItem>)}
                </DropdownMenuContent>
              </DropdownMenu>}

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
        {!pane && <p className="mt-2 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground" data-testid="chat-review-note">
          <ShieldCheck className="h-3 w-3 shrink-0" />
          <span>
            AI can make mistakes. Check the cited sources before relying on an answer.
            <span className="hidden sm:inline"> Shift+Enter adds a line.</span>
          </span>
        </p>}
      </div>
    </div>
  );
}
