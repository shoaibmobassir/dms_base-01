import type { UploadProgress } from "./useWorkspaceUpload";

/** A quiet progress line while files are checked and uploaded. */
export function UploadToast({ progress }: { progress: UploadProgress }) {
  if (!progress) return null;
  const { phase, done, total, sending } = progress;
  return (
    <div className="pointer-events-none fixed bottom-10 right-6 z-40 min-w-[220px] rounded-md bg-ink px-3 py-2 text-xs text-paper shadow-lg" role="status" data-testid="upload-progress">
      <div>{phase === "checking" ? `Checking ${total} ${total === 1 ? "file" : "files"}…` : sending ? `Sending ${sending}` : `Uploading ${Math.min(done, total)} of ${total}…`}</div>
      <div className="mt-1.5 h-1 overflow-hidden rounded bg-paper/20">
        <div className="h-full bg-paper transition-[width]" style={{ width: `${total ? Math.max(5, (done / total) * 100) : 5}%` }} />
      </div>
    </div>
  );
}

