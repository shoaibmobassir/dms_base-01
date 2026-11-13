import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import {
  clearFinishedUploads, dismissUpload, onUploadFinished, resumeServerUploads, sendingNow, stageOf, useUploadJobs,
  type UploadJob, type UploadStage,
} from "@/lib/uploadCenter";

/** Sending is the quick part; most of the wait is the server reading pages. The bar gives each its share. */
const SEND_SHARE = 0.3;

function fraction(j: UploadJob): number {
  const stage = stageOf(j);
  if (stage === "done" || stage === "failed") return 1;
  const read = j.total ? Math.min(1, j.done / j.total) : 0;
  return stage === "sending" ? SEND_SHARE * j.sent : SEND_SHARE + (1 - SEND_SHARE) * read;
}

function minutesLeft(j: UploadJob, now: number): string | null {
  if (stageOf(j) !== "reading" || j.done < 1 || j.done >= j.total) return null;
  const perFile = (now - j.startedAt) / j.done;
  const left = Math.round((perFile * (j.total - j.done)) / 60000);
  return left < 1 ? "under a minute left" : left === 1 ? "about a minute left" : left > 90 ? "a while yet" : `about ${left} min left`;
}

const STEPS: { stage: UploadStage; icon: string; label: string }[] = [
  { stage: "sending", icon: "cloud_upload", label: "Send" },
  { stage: "reading", icon: "document_scanner", label: "Read & index" },
  { stage: "done", icon: "task_alt", label: "Ready" },
];

function line(j: UploadJob, now: number): string {
  const stage = stageOf(j);
  const files = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;
  if (stage === "sending") return `Sending ${files(j.total)} · ${Math.round(j.sent * 100)}%`;
  if (stage === "reading") {
    const left = minutesLeft(j, now);
    return `Reading ${j.done} of ${files(j.total)}${left ? ` · ${left}` : ""}`;
  }
  if (stage === "failed") return j.error ?? "The upload stopped.";
  const parts = [
    j.indexed ? `${j.indexed} ready to search` : null,
    j.duplicates ? `${j.duplicates} already here` : null,
    j.failedFiles ? `${j.failedFiles} could not be read` : null,
  ].filter(Boolean);
  return parts.join(" · ") || "Done";
}

function Ring({ value, busy }: { value: number; busy: boolean }) {
  const r = 9;
  const c = 2 * Math.PI * r;
  return (
    <svg viewBox="0 0 24 24" className="h-6 w-6 shrink-0 -rotate-90" aria-hidden>
      <circle cx="12" cy="12" r={r} fill="none" strokeWidth="3" className="stroke-wine-soft" />
      <circle cx="12" cy="12" r={r} fill="none" strokeWidth="3" strokeLinecap="round" className={cn("stroke-wine transition-[stroke-dashoffset] duration-500", busy && "upload-ring-busy")}
        strokeDasharray={c} strokeDashoffset={c * (1 - value)} />
    </svg>
  );
}

function Bar({ value, active, failed }: { value: number; active: boolean; failed?: boolean }) {
  return (
    <div className="relative h-1.5 overflow-hidden rounded-full bg-wine-soft" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
      <div className={cn("h-full rounded-full transition-[width] duration-500 ease-out", failed ? "bg-destructive" : value >= 1 ? "bg-success" : "bg-wine")}
        style={{ width: `${Math.max(value * 100, active ? 4 : 0)}%` }} />
      {active && <div className="upload-sheen pointer-events-none absolute inset-0" />}
    </div>
  );
}

function Steps({ stage }: { stage: UploadStage }) {
  const at = stage === "failed" ? -1 : STEPS.findIndex((s) => s.stage === stage);
  return (
    <ol className="flex items-center gap-1 text-[11px] text-muted-foreground" aria-label="Stages">
      {STEPS.map((s, i) => (
        <li key={s.stage} className="flex items-center gap-1">
          {i > 0 && <span className={cn("h-px w-3", i <= at ? "bg-wine" : "bg-border")} aria-hidden />}
          <span className={cn("flex items-center gap-0.5", i === at && stage !== "done" && "font-semibold text-wine", i < at || stage === "done" ? "text-foreground" : "")}>
            <Icon name={i < at || (stage === "done" && i === at) ? "check_circle" : s.icon} style={{ fontSize: 14 }}
              className={cn(i === at && stage !== "done" && "upload-pulse", (i < at || stage === "done") && "text-success")} />
            {s.label}
          </span>
        </li>
      ))}
    </ol>
  );
}

function JobRow({ job, now }: { job: UploadJob; now: number }) {
  const stage = stageOf(job);
  const active = job.state === "active";
  const failedFiles = (job.outcomes ?? []).filter((o) => o.status === "failed");
  return (
    <li className="space-y-1.5 px-4 py-3" data-testid="upload-job" data-stage={stage}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium" title={job.title}>{job.title}</p>
          <p className={cn("text-xs", stage === "failed" ? "text-destructive" : "text-muted-foreground")} aria-live="polite">{line(job, now)}</p>
        </div>
        {job.href && stage === "done" && (
          <Link to={job.href} className="shrink-0 text-xs font-semibold text-wine hover:underline">Open</Link>
        )}
        {!active && (
          <button type="button" onClick={() => dismissUpload(job.id)} className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label={`Dismiss ${job.title}`}>
            <Icon name="close" style={{ fontSize: 16 }} />
          </button>
        )}
      </div>
      <Bar value={fraction(job)} active={active} failed={stage === "failed"} />
      <Steps stage={stage} />
      {failedFiles.length > 0 && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">Which files, and why</summary>
          <ul className="mt-1 max-h-28 space-y-0.5 overflow-y-auto">
            {failedFiles.map((o) => <li key={o.path} className="truncate" title={`${o.path}: ${o.error ?? ""}`}>{o.path.split("/").pop()}: {o.error}</li>)}
          </ul>
        </details>
      )}
    </li>
  );
}

/**
 * Uploads in progress, wherever the person is in Precentis. Uploading never holds up anything else: files are sent,
 * then read and indexed by the server (OCR and the parsing model included), while the person keeps working.
 */
export function UploadTray() {
  const jobs = useUploadJobs();
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const navigate = useNavigate();
  const [open, setOpen] = useState(true);
  const [now, setNow] = useState(() => Date.now());
  const box = useRef<HTMLDivElement>(null);
  const active = jobs.filter((j) => j.state === "active");

  useEffect(() => { void resumeServerUploads(); }, []);

  useEffect(() => onUploadFinished((job) => {
    void queryClient.invalidateQueries();
    if (job.state === "failed") { toast(`Upload to ${job.title} stopped: ${job.error ?? "try again"}`); return; }
    const ready = job.indexed ?? 0;
    if (ready > 0) {
      toast(`${ready} ${ready === 1 ? "document is" : "documents are"} ready in ${job.title}`,
        job.href ? { action: { label: "Open", onClick: () => navigate(job.href!) } } : undefined);
    }
  }), [queryClient, toast, navigate]);

  // Leaving the page while bytes are still on their way would stop them; reading on the server carries on regardless.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (sendingNow()) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  useEffect(() => {
    if (!active.length) return;
    const t = window.setInterval(() => setNow(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, [active.length]);

  // Toasts sit above the tray, not under it.
  useLayoutEffect(() => {
    const el = box.current;
    const set = (h: number) => document.documentElement.style.setProperty("--upload-tray-h", `${h}px`);
    if (!el) { set(0); return; }
    const ro = new ResizeObserver(() => set(el.offsetHeight + 12));
    ro.observe(el);
    return () => { ro.disconnect(); set(0); };
  }, [jobs.length > 0]);

  if (!jobs.length) return null;
  const overall = jobs.reduce((n, j) => n + fraction(j), 0) / jobs.length;
  const reading = active.filter((j) => stageOf(j) === "reading").length;
  const summary = active.length
    ? `${active.length === 1 ? "1 upload" : `${active.length} uploads`} · ${reading === active.length ? "reading pages" : "sending"}`
    : `${jobs.length === 1 ? "Upload" : `${jobs.length} uploads`} finished`;

  return (
    <div ref={box} className="fixed bottom-20 right-4 z-40 w-[calc(100vw-2rem)] max-w-[22rem] animate-rise md:bottom-4" data-testid="upload-tray">
      <div className="overflow-hidden rounded-xl border border-border bg-paper shadow-lg">
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
          className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/50" data-testid="upload-tray-toggle">
          {active.length ? <Ring value={overall} busy /> : <Icon name="check_circle" className="text-success" style={{ fontSize: 24 }} />}
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold">{summary}</span>
            {active.length > 0 && <span className="block text-xs text-muted-foreground">Keep working — this carries on in the background</span>}
          </span>
          <Icon name={open ? "expand_more" : "expand_less"} className="text-muted-foreground" style={{ fontSize: 20 }} />
        </button>
        {open && (
          <>
            <ul className="max-h-[50vh] divide-y divide-border overflow-y-auto border-t border-border">
              {jobs.map((j) => <JobRow key={j.id} job={j} now={now} />)}
            </ul>
            {jobs.some((j) => j.state !== "active") && (
              <div className="flex justify-end border-t border-border px-4 py-2">
                <button type="button" onClick={clearFinishedUploads} className="text-xs font-medium text-muted-foreground hover:text-foreground">Clear finished</button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
