import { useAskReason, useConfirm } from "@/components/common/Confirm";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import { declareRecord, exportMatter, undeclareRecord, type DocumentRecord, type MatterRecord } from "@/api/records";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

/** On a matter: a legal hold, a retention date, a disposal waiting, or that its documents were destroyed (plan 21, S14). */
export function MatterRecordBanner({ record }: { record?: MatterRecord | null }) {
  if (!record) return null;
  const lines: { icon: string; text: string; tone?: string; testId: string }[] = [];
  if (record.on_hold) {
    lines.push({ icon: "gavel", testId: "matter-on-hold", tone: "text-warning-ink",
      text: `Under a legal hold (${record.holds.map((h) => h.name).join(", ")}): nothing in this matter can be deleted, archived or destroyed until it is released.` });
  }
  if (record.disposition_status === "destroyed") {
    lines.push({ icon: "delete_forever", testId: "matter-destroyed", text: "This matter's documents were destroyed at the end of its retention period. A certificate is on record." });
  } else if (record.pending_disposition) {
    lines.push({ icon: "pending_actions", testId: "matter-disposal-pending",
      text: `Disposal proposed${record.pending_disposition.proposed_by_name ? ` by ${record.pending_disposition.proposed_by_name}` : ""}: waiting for a second person.` });
  } else if (record.retention_due) {
    lines.push({ icon: "event_available", testId: "matter-retention",
      text: `Kept until ${formatDate(record.retention_due)}${record.schedule_name && !record.retention_fixed ? ` (${record.schedule_name}: ${record.years} years)` : " (date set by records management)"}${record.is_due ? ". It is now due for a decision." : "."}` });
  }
  if (!lines.length) return null;
  return (
    <div className="space-y-1 rounded-md border border-border bg-secondary/40 px-4 py-2.5 text-sm" data-testid="matter-record">
      {lines.map((l) => (
        <p key={l.testId} className="flex items-start gap-2" data-testid={l.testId}>
          <Icon name={l.icon} className={l.tone ?? "text-muted-foreground"} style={{ fontSize: 18 }} />
          <span>{l.text}</span>
        </p>
      ))}
    </div>
  );
}

/** The whole file as one zip, for those who manage the matter. */
export function ExportMatterItem({ matterId, children }: { matterId: string; children: (run: (allVersions?: boolean) => void, busy: boolean) => React.ReactNode }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const run = (allVersions = false) => {
    setBusy(true);
    toast(allVersions ? "Putting every version together, with a signed manifest…" : "Putting the file together…");
    void exportMatter(matterId, allVersions).then(() => toast("The client file was downloaded"), (err) => toast(firmError(err))).finally(() => setBusy(false));
  };
  return <>{children(run, busy)}</>;
}

/** The record actions of a document, for a menu: declaring it a record and undoing that (plan 21, S14). */
export function useRecordActions(documentId: string, record?: DocumentRecord | null) {
  const confirm = useConfirm();
  const askReason = useAskReason();
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes(documentId) });
      toast(done);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const undeclare = async () => {
    const why = await askReason({ title: "Stop keeping this document as a record?", description: "It can be changed again afterwards. The reason is recorded.", confirmLabel: "Undeclare", destructive: false });
    if (why) void act(() => undeclareRecord(documentId, why), "No longer a record: it can be changed again");
  };
  const declare = async () => {
    if (await confirm({ title: "Declare this document a record?", description: "It will be kept exactly as it is: no new versions, and it cannot be moved to the trash.", confirmLabel: "Declare record", destructive: false }))
      void act(() => declareRecord(documentId, ""), "Declared a record");
  };
  return { declare, undeclare, busy, canDeclare: !!record?.can_declare, canUndeclare: !!record?.can_undeclare };
}

/** On a document: whether it is a record (and under a hold). The actions are in the document's More menu. */
export function DocumentRecordControl({ documentId, record }: { documentId: string; record?: DocumentRecord | null }) {
  const { undeclare, busy, canUndeclare } = useRecordActions(documentId, record);
  if (!record) return null;
  return (
    <>
      {record.is_record && (
        <span className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs text-muted-foreground" data-testid="record-badge"
          title={[record.record_by_name && `Declared by ${record.record_by_name}`, record.record_at && formatDate(record.record_at), record.record_reason].filter(Boolean).join(" · ")}>
          <Icon name="verified" style={{ fontSize: 14 }} /> Record
        </span>
      )}
      {record.on_hold && (
        <span className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs text-warning-ink" data-testid="hold-badge" title={record.holds.join(", ")}>
          <Icon name="gavel" style={{ fontSize: 14 }} /> Legal hold
        </span>
      )}
      {canUndeclare && (
        <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void undeclare()} data-testid="document-undeclare-record">Undeclare</Button>
      )}
    </>
  );
}
