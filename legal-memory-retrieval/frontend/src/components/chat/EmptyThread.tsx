import type { ReactNode } from "react";
import type { Attachment, DocumentItem } from "@/api/types";
import { can, useMyAccess } from "@/api/access";
import { useDocuments, useMatter } from "@/api/resources";
import { BookOpen, CalendarClock, FileEdit, FileSearch, GitCompare, ReceiptText, Scale, Search } from "lucide-react";
import { type QuickAction, useQuickActions } from "@/api/playbooks";
import { useSurface } from "@/api/surface";

/** Open-matter suggestions are whole questions and send at once; task cards drop a starting prompt into the box. */
/** Starter cards for a conversation limited to one matter: its own documents and next steps. */
function matterCards(matter: { title: string }, docs: DocumentItem[]) {
  const shortTitle = (t: string) => t.replace(/\.(docx?|pdf|txt)$/i, "");
  return [
    {
      title: "Where the matter stands",
      query: `Summarise where ${matter.title} stands: the parties, the issues, and what is due next.`,
      icon: <Scale className="w-4 h-4 text-muted-foreground" />,
    },
    {
      title: "Draft a status note",
      query: `Draft a short status note to the client on ${matter.title}, citing the documents.`,
      icon: <FileEdit className="w-4 h-4 text-muted-foreground" />,
    },
    ...docs.slice(0, 4).map((d) => ({
      title: `Review ${shortTitle(d.title)}`,
      query: `Review ${shortTitle(d.title)} and list the key risks and obligations.`,
      icon: <FileSearch className="w-4 h-4 text-warning-ink" />,
      file: { document_id: d.document_id, filename: d.title } as Attachment,
    })),
  ];
}

export function EmptyThread({
  composer,
  matterId,
  onInsert,
  onQuickAction,
  search,
}: {
  /** The message box, shown under the greeting. */
  composer: ReactNode;
  /** Kept for callers; the firm's open-matter questions now live in Ask the Firm only. */
  suggestions?: string[];
  matterId?: string | null;
  onPick?: (s: string) => void;
  onInsert: (text: string, file?: Attachment) => void;
  /** A quick action: the firm's or a pinned playbook, with what it asks (plan 38). */
  onQuickAction?: (q: QuickAction) => void;
  /** Search mode: questions to try from the member's own matters. */
  search?: { ideas: string[]; onAsk: (question: string) => void };
}) {
  const quick = useQuickActions();
  const matter = useMatter(matterId ?? "");
  const matterDocs = useDocuments({ matter_id: matterId ?? undefined, limit: 4, enabled: !!matterId });
  const scoped = matterId && matter.data ? matterCards(matter.data.matter, matterDocs.data?.items ?? []) : null;
  // Four starting points; questions about the firm's work belong to Ask the Firm, not here.
  const generic: { title: string; query: string; icon: React.ReactNode; file?: Attachment }[] = [
    { title: "Review a document", query: "Review this agreement and list the key risks and obligations.", icon: <FileSearch className="w-4 h-4 text-warning-ink" /> },
    { title: "Find a clause", query: "Find all termination clauses across this matter.", icon: <Search className="w-4 h-4 text-muted-foreground" /> },
    { title: "Compare two versions", query: "Compare the latest version of this document with the previous one.", icon: <GitCompare className="w-4 h-4 text-muted-foreground" /> },
    { title: "Draft from a precedent", query: "Draft a concise NDA based on the attached precedent.", icon: <FileEdit className="w-4 h-4 text-muted-foreground" /> },
  ];

  // With MatterOps on, the Assistant also answers from live practice records (shown as cards it builds for the question).
  const surface = useSurface();
  const practice = surface.matter_ops
    ? [
        { title: "Bills overdue", query: "Which invoices are overdue, and what should I do about them?", icon: <ReceiptText className="w-4 h-4 text-muted-foreground" /> },
        { title: "My dates this fortnight", query: "What deadlines and hearings do I have in the next 14 days?", icon: <CalendarClock className="w-4 h-4 text-muted-foreground" /> },
      ]
    : [];
  const access = useMyAccess();
  const cards = scoped ?? [...generic.slice(0, 3), ...practice, generic[3]];
  if (search) return (
    <div className="flex w-full flex-col items-center py-6 animate-in fade-in-50 duration-300">
      <div className="mb-6 max-w-lg text-center">
        <h2 className="text-[26px] font-semibold tracking-[-0.015em] text-ink">
          {matter.data && matterId ? matter.data.matter.title : "What would you like to know?"}
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Search the matters and documents you can open, then ask follow-ups. Check the cited passages before relying on an answer.
        </p>
      </div>
      {composer}
      {!matterId && search.ideas.length > 0 && (
        <div className="mt-6 w-full max-w-3xl px-4">
          <div className="mb-2 text-xs font-medium text-muted-foreground">Try asking</div>
          <div className="flex flex-col gap-px">
            {search.ideas.map((q) => (
              <button key={q} type="button" onClick={() => search.onAsk(q)} data-testid="ask-example"
                className="group flex items-center gap-3 rounded-md px-3 py-2 text-left text-[14px] text-foreground transition-colors hover:bg-secondary">
                <Search className="h-3.5 w-3.5 shrink-0 text-muted-foreground group-hover:text-wine" />
                <span className="group-hover:text-wine">{q}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
  return (
    <div className="flex w-full flex-col items-center py-6 animate-in fade-in-50 duration-300">
      <div className="mb-6 max-w-lg text-center">
        <h2 className="text-[26px] font-semibold tracking-[-0.015em] text-ink">
          {scoped && matter.data ? matter.data.matter.title : "What would you like to work on?"}
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {scoped && matter.data ? "Draft, review and compare this matter's documents." : (surface.matter_ops ? "Draft and review documents, or ask about your matters, dates, time and bills. Answers can include live cards you can act on." : "Draft, review and compare documents. To ask what the firm knows, switch to Search.")}
        </p>
        {access.data && !can(access.data, "content.edit") && (
          <p className="mt-2 text-xs text-muted-foreground" data-testid="chat-read-access">
            You have read access: the Assistant can read, search and cite for you, but it cannot change documents.
          </p>
        )}
      </div>

      {composer}

      <div className="mt-6 w-full max-w-3xl px-4">
        {onQuickAction && (quick.data ?? []).length > 0 && (
          <div className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-2" data-testid="quick-actions">
            {(quick.data ?? []).slice(0, 6).map((q) => (
              <button
                key={q.playbook_id}
                type="button"
                onClick={() => onQuickAction(q)}
                data-testid="quick-action"
                className="flex items-start gap-2.5 rounded-xl border border-border bg-card px-3.5 py-2.5 text-left transition-colors hover:border-wine/40 hover:bg-wine-soft"
              >
                <BookOpen className="mt-0.5 h-4 w-4 shrink-0 text-wine" />
                <span className="min-w-0">
                  <span className="block text-[13px] font-medium text-foreground">{q.title}</span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {q.origin === "firm" ? "Firm playbook" : "Pinned"}{q.needs_documents ? " · choose documents first" : ""}
                  </span>
                </span>
              </button>
            ))}
          </div>
        )}
        <div className="sr-only" data-testid="chat-starters-label">
          {scoped && matter.data ? `Start on ${matter.data.matter.title}` : "Start from a task"}
        </div>
        <div className="flex flex-wrap justify-center gap-2">
          {cards.map((card, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => onInsert(card.query, "file" in card ? card.file : undefined)}
              title={card.query}
              data-testid="chat-starter"
              className="inline-flex cursor-pointer items-center gap-2 rounded-full border border-border bg-card px-3.5 py-2 text-[13px] text-foreground transition-colors hover:border-wine/40 hover:bg-wine-soft"
            >
              {card.icon}
              <span>{card.title}</span>
            </button>
          ))}
        </div>

      </div>
    </div>
  );
}
