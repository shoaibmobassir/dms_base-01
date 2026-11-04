import { useEffect, useState } from "react";
import { apiFetch, ApiError, downloadFile } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { SectionLabel } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";

type Held = { matter_id: string; rows: number };
type Report = {
  removed: Record<string, number>;
  kept_under_legal_hold: Record<string, Held[]>;
  revoked: Record<string, number>;
  kept_as_firm_records: Record<string, number>;
  files?: number;
  files_removed?: number;
};
type Erasure = { erasure_id: string; status: "queued" | "running" | "done" | "failed"; report: Report; error: string | null };

const label = (key: string) => key.split(".")[0].replace(/_/g, " ");
const total = (o: Record<string, number> | undefined) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

/** A person's data (plan 38, R8.6/R8.7): download everything held about them; administrators can erase what is theirs. */
export function PersonDataCard({ memberId, name, isMe, isAdmin }: { memberId: string; name: string; isMe: boolean; isAdmin: boolean }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const [erasing, setErasing] = useState(false);
  const enc = encodeURIComponent(memberId);

  const download = async () => {
    setBusy(true);
    try {
      await downloadFile(`/api/privacy/members/${enc}/export.zip`, `precentis-data-${memberId}.zip`);
      toast(isMe ? "Your data was downloaded" : `${name}'s data was downloaded`);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "The download did not start");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section data-testid="person-data">
      <SectionLabel>{isMe ? "Your data" : "Personal data"}</SectionLabel>
      <div className="rounded-lg border border-border bg-card p-4 text-sm">
        <p className="text-muted-foreground">
          {isMe
            ? "Download everything Precentis holds about you: your conversations, Ask history, saved searches, settings and your part in the firm's records. Sign-in secrets are never included."
            : "For a request from this person: download what is held about them, or erase what is theirs. The firm's records stay; anything on a matter under legal hold is kept and listed."}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={download} disabled={busy} data-testid="person-data-export">
            {isMe ? "Download my data" : "Download their data"}
          </Button>
          {isAdmin && !isMe && (
            <Button variant="outline" size="sm" className="text-destructive" onClick={() => setErasing(true)} data-testid="person-data-erase">
              Erase personal data…
            </Button>
          )}
        </div>
      </div>
      {erasing && <EraseDialog memberId={memberId} name={name} onClose={() => setErasing(false)} />}
    </section>
  );
}

function ReportList({ report }: { report: Report }) {
  const held = Object.entries(report.kept_under_legal_hold ?? {});
  return (
    <div className="space-y-2 text-sm">
      <p><strong>{total(report.removed)}</strong> items of theirs {report.files_removed !== undefined ? "were" : "will be"} removed
        {Object.keys(report.removed ?? {}).length > 0 && <> ({Object.entries(report.removed).map(([k, n]) => `${n} ${label(k)}`).join(", ")})</>}.</p>
      {held.length > 0 && (
        <p data-testid="erase-held">Kept because of a legal hold: {held.map(([t, rows]) => `${rows.reduce((a, r) => a + r.rows, 0)} ${label(t)} on ${rows.map((r) => r.matter_id).join(", ")}`).join("; ")}.</p>
      )}
      {total(report.revoked) > 0 && <p>{total(report.revoked)} key(s) switched off.</p>}
      <p className="text-muted-foreground">{total(report.kept_as_firm_records)} {total(report.kept_as_firm_records) === 1 ? "entry" : "entries"} in the firm's records keep their id, which will no longer name them.</p>
    </div>
  );
}

function EraseDialog({ memberId, name, onClose }: { memberId: string; name: string; onClose: () => void }) {
  const [preview, setPreview] = useState<Report | null>(null);
  const [reason, setReason] = useState("");
  const [job, setJob] = useState<Erasure | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const enc = encodeURIComponent(memberId);

  useEffect(() => {
    apiFetch<Report>(`/api/privacy/members/${enc}/erasure-preview`).then(setPreview, (e) => setError(e instanceof ApiError ? e.message : "Could not prepare"));
  }, [enc]);

  useEffect(() => {
    if (!job || job.status === "done" || job.status === "failed") return;
    const t = window.setTimeout(() => {
      apiFetch<Erasure>(`/api/privacy/erasures/${encodeURIComponent(job.erasure_id)}`).then(setJob, () => undefined);
    }, 1200);
    return () => window.clearTimeout(t);
  }, [job]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      setJob(await apiFetch<Erasure>(`/api/privacy/members/${enc}/erasure`, { method: "POST", body: JSON.stringify({ reason }) }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message.replace(/ \(HTTP \d+\)$/, "") : "That did not start");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-lg" data-testid="erase-dialog">
        <DialogHeader>
          <DialogTitle>Erase {name}'s personal data?</DialogTitle>
          <DialogDescription>This cannot be undone. Download their data first if they asked for a copy.</DialogDescription>
        </DialogHeader>
        {job?.status === "done" ? (
          <div className="space-y-3" data-testid="erase-done">
            <p className="font-medium">Done. {name} is now shown as “Former member {memberId}”.</p>
            <ReportList report={job.report} />
            <div className="flex justify-end"><Button onClick={() => window.location.reload()}>Close</Button></div>
          </div>
        ) : job?.status === "failed" ? (
          <p className="text-sm text-destructive" role="alert">Nothing was changed: {job.error}</p>
        ) : job ? (
          <p className="text-sm">Erasing…</p>
        ) : (
          <div className="space-y-3">
            {preview ? <ReportList report={preview} /> : !error && <p className="text-sm text-muted-foreground">Working out what would change…</p>}
            <label className="block text-sm font-medium" htmlFor="erase-reason">Why (kept with the record)</label>
            <textarea id="erase-reason" data-testid="erase-reason" rows={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="For example: their written request of 3 November 2026"
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={onClose}>Cancel</Button>
              <Button variant="destructive" disabled={busy || !preview || reason.trim().length < 3} onClick={start} data-testid="erase-confirm">Erase</Button>
            </div>
          </div>
        )}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
