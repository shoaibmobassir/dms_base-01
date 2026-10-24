import { useState } from "react";
import type { MatterDetail } from "@/api/types";
import { archiveMatter, openMatter, recordConflictCheck, runConflictCheck, unarchiveMatter } from "@/api/firm";
import { Action, Icon } from "@/components/common/primitives";
import { Input } from "@/components/ui/input";
import { useFirmWrite } from "@/components/matter/MatterEditors";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

const banner = "flex flex-wrap items-center gap-3 rounded-md border border-border bg-secondary/50 px-4 py-3 text-sm";

/** The names a conflict check for this matter must cover: everyone on the other side, or the client if none is named. */
function partiesToCheck(m: MatterDetail["matter"]): string[] {
  const other = (m.opposing_party ?? "")
    .split(/[;\n]/)
    .map((n) => n.trim())
    .filter(Boolean);
  return other.length ? other : m.client_name ? [m.client_name] : [];
}

/**
 * A pending matter (plan 21 S4): it opens once a conflict check covering its parties is on record and cleared.
 * Shows where that stands and the one next step.
 */
export function PendingMatterBanner({ detail, canManage }: { detail: MatterDetail; canManage: boolean }) {
  const m = detail.matter;
  const { toast } = useApp();
  const { run, busy, error } = useFirmWrite(m.matter_id);
  const names = partiesToCheck(m);
  const decision = m.conflict_decision ?? null;
  const cleared = decision === "clear" || decision === "waived";

  const check = async () => {
    const out = await run(async () => {
      const result = await runConflictCheck(names, `Opening ${m.matter_number ?? m.matter_code}`, m.matter_id);
      await recordConflictCheck(m.matter_id, result.check_id);
      return result;
    });
    if (out) toast(out.decision === "clear" ? "No conflicts found. The matter can be opened." : "Possible conflicts found. Risk has been asked to decide.");
  };

  let message: string;
  if (!m.conflict_check_id) message = `Pending. It opens once a conflict check on ${names.join(", ") || "its parties"} is on record.`;
  else if (decision === "conflict") message = "Pending. Risk recorded a conflict, so this matter cannot be opened.";
  else if (cleared) message = `Pending. The conflict check is ${decision === "waived" ? "waived by Risk" : "clear"}: the matter can be opened.`;
  else message = "Pending. The conflict check found possible matches and is waiting for a decision from Risk.";

  return (
    <div className={banner} data-testid="matter-pending-banner">
      <Icon name="hourglass_top" className="text-muted-foreground" />
      <span className="min-w-0 flex-1">
        {message} {m.filing_block ? "Documents can be added after it opens." : "Intake documents (engagement letter, conflict memo) can be filed now."}
        {error && <span className="mt-1 block text-destructive" role="alert">{error}</span>}
      </span>
      {canManage && !m.conflict_check_id && names.length > 0 && (
        <Action onClick={() => void check()} icon="fact_check" testId="matter-run-conflict-check" disabled={busy}>
          Run conflict check
        </Action>
      )}
      {canManage && cleared && (
        <Action onClick={() => void run(() => openMatter(m.matter_id), "Matter opened")} primary icon="play_arrow" testId="matter-open" disabled={busy}>
          Open matter
        </Action>
      )}
    </div>
  );
}

/** A closed matter can be archived; an archived one can be brought back (with a reason, which is audited). */
export function ArchiveMatterAction({ detail }: { detail: MatterDetail }) {
  const m = detail.matter;
  const { run, busy } = useFirmWrite(m.matter_id);
  return (
    <Action onClick={() => void run(() => archiveMatter(m.matter_id), "Matter archived")} icon="inventory_2" testId="matter-archive" disabled={busy}>
      Archive
    </Action>
  );
}

export function ArchivedMatterBanner({ detail, canManage }: { detail: MatterDetail; canManage: boolean }) {
  const m = detail.matter;
  const { run, busy, error } = useFirmWrite(m.matter_id);
  const [reason, setReason] = useState("");
  return (
    <div className={banner} data-testid="matter-archived-banner">
      <Icon name="inventory_2" className="text-muted-foreground" />
      <span className="min-w-0 flex-1">
        Archived{m.archived_at ? ` on ${formatDate(m.archived_at)}` : ""}. Nothing was deleted; the matter is out of everyday lists.
        {error && <span className="mt-1 block text-destructive" role="alert">{error}</span>}
      </span>
      {canManage && (
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => unarchiveMatter(m.matter_id, reason.trim()), "Matter brought back from the archive");
          }}
        >
          <Input className="h-9 w-64" placeholder="Why is it needed again?" aria-label="Reason for bringing the matter back" maxLength={1000}
            value={reason} onChange={(e) => setReason(e.target.value)} data-testid="matter-unarchive-reason" />
          <Action type="submit" icon="unarchive" testId="matter-unarchive" disabled={busy || !reason.trim()}>
            Bring back
          </Action>
        </form>
      )}
    </div>
  );
}
