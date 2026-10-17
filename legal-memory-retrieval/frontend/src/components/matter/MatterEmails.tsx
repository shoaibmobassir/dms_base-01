import { IfFeature } from "@/components/common/IfFeature";
import { MatterMailFolders } from "@/components/connectors/Mailboxes";
import { useState } from "react";
import { Link } from "react-router-dom";
import { people, useMatterEmails, useThread, who, type Conversation, type EmailInfo } from "@/api/mail";
import { EmptyState, Icon, SearchField, SectionLabel } from "@/components/common/primitives";
import { MatterFilingAddress } from "@/components/documents/FilingInbox";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * A matter's email as conversations (plan 21, S13): the most recently active first; opening one shows its
 * messages oldest first, each a document that can be opened, with its attachments counted.
 */
export function MatterEmails({ matterId, canEdit, onAdd }: { matterId: string; canEdit: boolean; onAdd?: () => void }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const emails = useMatterEmails(matterId, query.trim());
  const items = emails.data?.items ?? [];

  return (
    <div className="space-y-4" data-testid="matter-emails">
      {canEdit && <MatterFilingAddress matterId={matterId} />}
      <IfFeature feature="mail_sync">
        <MatterMailFolders matterId={matterId} canEdit={canEdit} />
      </IfFeature>
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-56 flex-1">
          <SearchField value={query} onChange={setQuery} placeholder="Search this matter's email: subject, sender or text" testId="matter-emails-search" />
        </div>
        {emails.data && (
          <span className="text-xs text-muted-foreground" data-testid="matter-emails-count">
            {emails.data.total} {emails.data.total === 1 ? "conversation" : "conversations"} · {emails.data.messages} {emails.data.messages === 1 ? "message" : "messages"}
          </span>
        )}
        {canEdit && onAdd && (
          <button type="button" onClick={onAdd} className="text-xs font-semibold text-wine hover:underline" data-testid="matter-emails-add">
            Add email files
          </button>
        )}
      </div>
      {emails.isPending ? (
        <p className="text-sm text-muted-foreground">Loading email…</p>
      ) : items.length === 0 ? (
        <EmptyState icon="mail" title={query ? "No email matches" : "No email filed on this matter yet"}
          description={query || !canEdit ? undefined : "Drag saved messages (.eml) into Documents, or use Add email files. Each message is filed once, with its attachments beside it."} />
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {items.map((c) => (
            <li key={c.thread_key} data-testid="email-conversation">
              <button type="button" onClick={() => setOpen(open === c.thread_key ? null : c.thread_key)} aria-expanded={open === c.thread_key}
                className={cn("flex w-full items-start gap-3 px-3 py-2.5 text-left hover:bg-secondary/60", open === c.thread_key && "bg-secondary/60")}>
                <Icon name={c.messages > 1 ? "forum" : "mail"} className="mt-0.5 text-muted-foreground" style={{ fontSize: 18 }} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium" data-testid="email-conversation-subject">{c.subject || "(no subject)"}</span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {c.senders.join(", ")}{c.messages > 1 ? ` · ${c.messages} messages` : ""}{c.attachments > 0 ? ` · ${c.attachments} ${c.attachments === 1 ? "attachment" : "attachments"}` : ""}
                  </span>
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">{c.last_at ? formatDate(c.last_at) : ""}</span>
              </button>
              {open === c.thread_key && <Thread matterId={matterId} conversation={c} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Thread({ matterId, conversation }: { matterId: string; conversation: Conversation }) {
  const thread = useThread(matterId, conversation.thread_key);
  if (thread.isPending) return <p className="px-10 py-2 text-xs text-muted-foreground">Loading…</p>;
  return (
    <ol className="space-y-2 border-t border-border bg-background px-3 py-3 sm:pl-10" data-testid="email-thread">
      {(thread.data ?? []).map((m) => (
        <li key={m.document_id} className="rounded-md border border-border bg-card px-3 py-2 text-sm" data-testid="email-message">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="font-medium">{who(m)}</span>
            <span className="text-xs text-muted-foreground">{m.sent_at ? formatDateTime(m.sent_at) : "No date"}</span>
          </div>
          <div className="text-xs text-muted-foreground">To {people(m.to) || "nobody named"}{m.cc?.length ? ` · Cc ${people(m.cc)}` : ""}</div>
          <p className="mt-1.5 line-clamp-4 whitespace-pre-line text-sm">{bodyOnly(m.text)}</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs">
            <Link to={`/documents/${encodeURIComponent(m.document_id)}`} className="font-semibold text-wine hover:underline" data-testid="email-open">
              Open{m.doc_number ? ` No. ${m.doc_number}` : ""}
            </Link>
            {m.attachment_count > 0 && <span className="text-muted-foreground">{m.attachment_count} {m.attachment_count === 1 ? "attachment" : "attachments"}</span>}
          </div>
        </li>
      ))}
    </ol>
  );
}

/** The stored text starts with the header lines; a preview shows what the person wrote. */
function bodyOnly(text: string): string {
  const cut = text.indexOf("\n\n");
  return cut >= 0 ? text.slice(cut + 2) : text;
}

/** On a document that is an email: who it is from and to, and the rest of its conversation in this matter. */
export function EmailCard({ email, currentId }: { email: EmailInfo; currentId: string }) {
  const others = (email.thread ?? []).filter((t) => t.document_id !== currentId);
  return (
    <div data-testid="email-card">
      <SectionLabel>Email</SectionLabel>
      <dl className="mt-1 space-y-0.5 text-sm">
        <Row label="From">{email.from_name ? `${email.from_name} <${email.from_address}>` : email.from_address || "Unknown"}</Row>
        {email.to.length > 0 && <Row label="To">{people(email.to)}</Row>}
        {email.cc.length > 0 && <Row label="Cc">{people(email.cc)}</Row>}
        {email.sent_at && <Row label="Sent">{formatDateTime(email.sent_at)}</Row>}
        <Row label="Filed">{[email.filed_by_name, formatDate(email.filed_at), SOURCE[email.source]].filter(Boolean).join(" · ")}</Row>
      </dl>
      {others.length > 0 && (
        <div className="mt-2">
          <p className="text-xs text-muted-foreground">Same conversation ({others.length + 1} messages)</p>
          <ul className="mt-1 space-y-0.5">
            {others.map((t) => (
              <li key={t.document_id} className="truncate text-sm" data-testid="email-card-thread">
                <Link to={`/documents/${encodeURIComponent(t.document_id)}`} className="hover:underline">
                  {t.sent_at ? `${formatDate(t.sent_at)} · ` : ""}{who(t)}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const SOURCE: Record<string, string> = { upload: "added as a file", address: "sent to the matter's address", sync: "from a mailbox folder", api: "" };

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="w-10 shrink-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}
