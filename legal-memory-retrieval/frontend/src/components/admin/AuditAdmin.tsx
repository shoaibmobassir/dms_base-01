import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch, authHeaders } from "@/api/client";
import { firmError } from "@/api/firm";
import { useAdminUsers } from "@/api/access";
import { EmptyState, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";

type Event = {
  seq: number; occurred_at: string; member_id: string | null; member_name: string | null; action: string; area: string; outcome: "success" | "denied" | "failure"
  object_type: string | null; object_id: string | null; document_title: string | null; matter_id: string | null; matter_number: string | null; matter_title: string | null
};
type Log = { items: Event[]; next_before_seq: number | null; areas: { value: string; label: string }[] };
type Usage = {
  totals: { actions: number; denied: number; people: number }
  people: { member_id: string; name: string | null; role: string | null; actions: number; views: number; downloads: number; denied: number; matters: number; days_active: number; last_at: string }[]
};
type Verify = { events: number; intact: boolean; first_broken_seq: number | null };

const selectClass = "h-9 rounded-md border border-border bg-background px-2 text-sm";

/** The audit trail on screen (plan 21, S16): filter it, page back through it, download it, and check it was not altered. */
export function AuditSection() {
  const { identityKey, toast } = useApp();
  const users = useAdminUsers();
  const [filters, setFilters] = useState({ since: "", until: "", member: "", matter: "", area: "", outcome: "", q: "" });
  const [applied, setApplied] = useState(filters);
  const [pages, setPages] = useState<number[]>([]);   // the before_seq of each page turned
  const [view, setView] = useState<"log" | "usage">("log");
  const before = pages[pages.length - 1];
  const query = (extra: Record<string, string | number | undefined> = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries({ ...applied, ...extra })) if (v !== "" && v !== undefined) p.set(k, String(v));
    return p.toString();
  };
  const log = useQuery({
    queryKey: [identityKey, "audit-log", applied, before],
    queryFn: () => apiFetch<Log>(`/api/audit/log?${query({ before_seq: before, limit: 100 })}`),
    enabled: Boolean(identityKey) && view === "log",
  });
  const usage = useQuery({
    queryKey: [identityKey, "audit-usage", applied.since, applied.until],
    queryFn: () => apiFetch<Usage>(`/api/audit/usage?${new URLSearchParams(Object.entries({ since: applied.since, until: applied.until }).filter(([, v]) => v)).toString()}`),
    enabled: Boolean(identityKey) && view === "usage",
  });
  const set = (k: keyof typeof filters) => (e: { target: { value: string } }) => setFilters((f) => ({ ...f, [k]: e.target.value }));
  const apply = () => { setApplied(filters); setPages([]); };

  const download = async () => {
    try {
      const res = await fetch(`/api/audit/log?${query({ limit: 5000, format: "csv" })}`, { headers: authHeaders(), credentials: "same-origin" });
      if (!res.ok) throw new Error("The download failed");
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "audit-trail.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(firmError(err));
    }
  };
  const verify = async () => {
    try {
      const r = await apiFetch<Verify>("/api/audit/log/verify");
      toast(r.intact ? `The trail is intact: ${r.events} entries checked, none altered or missing` : `The trail was altered or broken at entry ${r.first_broken_seq}`);
    } catch (err) {
      toast(firmError(err));
    }
  };

  const items = log.data?.items ?? [];
  return (
    <div className="space-y-4" data-testid="audit-admin">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Everything people did and were refused, kept for good and chained so that an altered or missing entry shows. Looking here is itself recorded.
      </p>
      <form className="flex flex-wrap items-end gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); apply(); }}>
        <label className="block">From<Input type="date" className="mt-1 h-9 w-40" value={filters.since} onChange={set("since")} data-testid="audit-since" /></label>
        <label className="block">To<Input type="date" className="mt-1 h-9 w-40" value={filters.until} onChange={set("until")} data-testid="audit-until" /></label>
        <label className="block">Who
          <select value={filters.member} onChange={set("member")} className={`${selectClass} mt-1 block`} data-testid="audit-member">
            <option value="">Anyone</option>
            {(users.data ?? []).map((u) => <option key={u.member_id} value={u.member_id}>{u.name}</option>)}
          </select>
        </label>
        <label className="block">About
          <select value={filters.area} onChange={set("area")} className={`${selectClass} mt-1 block`} data-testid="audit-area">
            <option value="">Everything</option>
            {(log.data?.areas ?? []).map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
          </select>
        </label>
        <label className="block">Outcome
          <select value={filters.outcome} onChange={set("outcome")} className={`${selectClass} mt-1 block`} data-testid="audit-outcome">
            <option value="">Any</option><option value="success">Done</option><option value="denied">Refused</option><option value="failure">Failed</option>
          </select>
        </label>
        <label className="block">Matter<Input className="mt-1 h-9 w-36" placeholder="Number" value={filters.matter} onChange={set("matter")} data-testid="audit-matter" /></label>
        <label className="block">Words<Input className="mt-1 h-9 w-40" value={filters.q} onChange={set("q")} data-testid="audit-q" /></label>
        <Button type="submit" size="sm" data-testid="audit-apply">Show</Button>
      </form>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <div className="flex rounded-md border border-border p-0.5" role="radiogroup" aria-label="View">
          {(["log", "usage"] as const).map((v) => (
            <button key={v} type="button" role="radio" aria-checked={view === v} onClick={() => setView(v)} data-testid={`audit-view-${v}`}
              className={`rounded px-3 py-1 ${view === v ? "bg-wine-soft font-medium text-wine" : "text-muted-foreground hover:bg-secondary"}`}>
              {v === "log" ? "Entries" : "Who did how much"}
            </button>
          ))}
        </div>
        <Button size="sm" variant="outline" onClick={() => void download()} data-testid="audit-download">Download as a spreadsheet</Button>
        <Button size="sm" variant="ghost" onClick={() => void verify()} data-testid="audit-verify">Check the trail is intact</Button>
      </div>

      {view === "log" && (log.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : log.isError ? (
        <EmptyState icon="lock" title="You cannot read the audit trail" />
      ) : items.length === 0 ? (
        <EmptyState icon="history" title="Nothing recorded matches" />
      ) : (
        <>
          <table className="w-full text-sm" data-testid="audit-log">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">When</th><th>Who</th><th>What</th><th>On</th><th>Matter</th></tr></thead>
            <tbody className="divide-y divide-border">
              {items.map((e) => (
                <tr key={e.seq} data-testid="audit-row" className={e.outcome === "denied" ? "text-destructive" : undefined}>
                  <td className="whitespace-nowrap py-1.5 pr-3 text-xs text-muted-foreground">{formatDateTime(e.occurred_at)}</td>
                  <td className="pr-3">{e.member_name ?? e.member_id ?? "Not signed in"}</td>
                  <td className="pr-3"><span className="text-sm" title={e.action}>{actionWords(e.action)}</span>{e.outcome !== "success" && <span className="ml-1 text-xs">({e.outcome === "denied" ? "refused" : "failed"})</span>}</td>
                  <td className="max-w-xs truncate pr-3 text-muted-foreground">{e.document_title ?? e.object_id ?? ""}</td>
                  <td className="max-w-xs truncate text-muted-foreground">{e.matter_number ? `${e.matter_number} · ` : ""}{e.matter_title ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" disabled={pages.length === 0} onClick={() => setPages(pages.slice(0, -1))} data-testid="audit-newer">Newer</Button>
            <Button size="sm" variant="outline" disabled={!log.data?.next_before_seq} data-testid="audit-older"
              onClick={() => log.data?.next_before_seq && setPages([...pages, log.data.next_before_seq])}>Older</Button>
          </div>
        </>
      ))}

      {view === "usage" && (usage.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : (
        <section>
          <SectionLabel>{usage.data?.totals.actions ?? 0} entries by {usage.data?.totals.people ?? 0} people; {usage.data?.totals.denied ?? 0} refused</SectionLabel>
          <table className="w-full text-sm" data-testid="audit-usage">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Person</th><th>Entries</th><th>Opened</th><th>Downloaded</th><th>Refused</th><th>Matters</th><th>Days active</th><th>Last</th></tr></thead>
            <tbody className="divide-y divide-border">
              {(usage.data?.people ?? []).map((p) => (
                <tr key={p.member_id}>
                  <td className="py-1.5">{p.name ?? p.member_id}{p.role ? <span className="text-xs text-muted-foreground"> · {p.role}</span> : null}</td>
                  <td>{p.actions}</td><td>{p.views}</td><td>{p.downloads}</td><td className={p.denied ? "text-destructive" : undefined}>{p.denied}</td>
                  <td>{p.matters}</td><td>{p.days_active}</td><td className="text-xs text-muted-foreground">{formatDateTime(p.last_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

/** "document.view" → "Opened a document". The stored code stays in the tooltip. */
const PHRASE: Record<string, string> = {
  ask: "Asked the Firm",
  "auth.sign_in": "Signed in",
  "auth.sign_out": "Signed out",
  "document.view": "Opened a document",
  "document.privileged_read": "Opened a private file under oversight",
  "document.access": "Asked to open a document",
  "document.download": "Downloaded a document",
  "document.download.zip": "Downloaded a set of documents",
  "document.upload": "Uploaded a document",
  "document.rename": "Renamed a document",
  "document.share": "Shared a document",
  "document.unshare": "Stopped sharing a document",
  "document.link": "Linked a document to a matter",
  "document.unlink": "Removed a document from a matter",
  "document.file_into": "Filed a document into a matter",
  "document.move_home": "Moved a document",
  "document.copy": "Copied a document",
  "document.folder.move": "Moved a document to another folder",
  "document.tag.add": "Tagged a document",
  "document.tag.remove": "Removed a tag from a document",
  "document.checkout": "Checked out a document",
  "document.checkin": "Checked in a document",
  "document.checkout.cancel": "Cancelled a check-out",
  "document.checkout.release": "Released a check-out",
  "document.version.official": "Marked a version official",
  "document.version.lock": "Locked a version",
  "document.version.unlock": "Unlocked a version",
  "document.archive": "Archived a document",
  "document.restore": "Restored a document",
  "document.relate": "Related two documents",
  "document.unrelate": "Removed a document relation",
  "matter.close": "Closed a matter",
  "matter.reopen": "Reopened a matter",
  "matter.filing_address.replace": "Replaced a matter's filing address",
  "calendar.event.create": "Added a calendar event",
  "calendar.event.update": "Changed a calendar event",
  "calendar.event.delete": "Deleted a calendar event",
  "calendar.feed.create": "Created a calendar subscription",
  "calendar.feed.revoke": "Revoked a calendar subscription",
  "deadline.create": "Added a court date",
  "deadline.update": "Changed a court date",
  "deadline.confirm": "Confirmed a court date",
  "client.create": "Created a client",
  "client.update": "Changed a client",
  "client.note.add": "Added a client note",
  "client.note.delete": "Removed a client note",
  "conflict.check": "Ran a conflict check",
  "conflict.decide": "Recorded a conflict decision",
  "project.create": "Created a project",
  "project.update": "Changed a project",
  "project.archive": "Archived a project",
  "project.restore": "Restored a project",
  "project.delete": "Deleted a project",
  "project.member.set": "Changed who is on a project",
  "project.member.remove": "Removed someone from a project",
  "workspace.folder.create": "Created a folder",
  "workspace.folder.rename": "Renamed a folder",
  "workspace.folder.delete": "Deleted a folder",
  "share.create": "Created a share link",
  "share.withdraw": "Withdrew a share link",
  "share.download": "Downloaded from a share link",
  "share.upload": "Uploaded through a share link",
  "share.upload_request.create": "Asked someone to upload",
  "records.hold.create": "Placed a legal hold",
  "records.hold.add": "Added a matter to a legal hold",
  "records.hold.remove": "Removed a matter from a legal hold",
  "records.hold.release": "Released a legal hold",
  "records.declare": "Declared a record",
  "records.undeclare": "Removed a record declaration",
  "records.export": "Exported a client file",
  "records.retention.set": "Set a retention date",
  "records.schedule.save": "Saved a retention schedule",
  "records.schedule.delete": "Deleted a retention schedule",
  "records.disposition.propose": "Proposed a disposition",
  "records.disposition.approve": "Approved a disposition",
  "records.disposition.refuse": "Refused a disposition",
  "admin.roles.set": "Changed a person's roles",
  "admin.team.create": "Created a team",
  "admin.team.update": "Changed a team",
  "admin.team.delete": "Deleted a team",
  "admin.team.member": "Changed team membership",
  "admin.team.members": "Changed team membership",
  "admin.team.roles": "Changed a team's roles",
  "admin.organization.profile": "Changed the organisation profile",
  "person.create": "Added a person",
  "person.update": "Changed a person",
  "person.deactivate": "Deactivated a person",
  "person.reactivate": "Reactivated a person",
  "email.filed": "Filed an email",
  "email.held": "Held an email",
  "email.discarded": "Discarded an email",
  "audit.view": "Looked at the audit trail",
  "audit.read": "Read the audit trail",
  "audit.export": "Exported the audit trail",
  "audit.verify": "Checked the audit trail was intact",
};

const AREA_NOUN: Record<string, string> = {
  auth: "sign-in", document: "document", access: "access", matter: "matter", client: "client",
  records: "records", admin: "administration", share: "share", workspace: "workspace", project: "project",
  calendar: "calendar", keys: "key", mail: "email", search: "search", ask: "question",
  deadline: "court date", conflict: "conflict check", integration: "integration", playbook: "playbook",
  tabular: "review", person: "person",
};
const VERB: Record<string, string> = {
  view: "Opened", read: "Read", download: "Downloaded", create: "Created", update: "Changed", delete: "Deleted",
  sign_in: "Signed in", sign_out: "Signed out", upload: "Uploaded", rename: "Renamed", share: "Shared",
  close: "Closed", reopen: "Reopened", archive: "Archived", restore: "Restored", export: "Exported",
  confirm: "Confirmed", move: "Moved", copy: "Copied", link: "Linked", add: "Added", remove: "Removed",
  set: "Set", check: "Checked", decide: "Decided", grant: "Granted", revoke: "Revoked",
};

function actionWords(code: string): string {
  const known = PHRASE[code];
  if (known) return known;
  const [area, ...rest] = code.split(".");
  const noun = AREA_NOUN[area] ?? area.replace(/_/g, " ");
  if (rest.length === 0) return noun.charAt(0).toUpperCase() + noun.slice(1);
  const last = rest[rest.length - 1] ?? "";
  const verb = VERB[last];
  const detail = rest.slice(0, -1).join(" ").replace(/_/g, " ");
  const article = /^[aeiou]/.test(noun) ? "an" : "a";
  if (verb && detail) return `${verb} ${detail} (${noun})`;
  if (verb) return `${verb} ${article} ${noun}`;
  const action = rest.join(" ").replace(/_/g, " ");
  return `${action.charAt(0).toUpperCase()}${action.slice(1)} (${noun})`;
}
