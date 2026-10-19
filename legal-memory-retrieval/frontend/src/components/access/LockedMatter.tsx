import { formatDate } from "@/lib/format";
import { apiFetch } from "@/api/client";
import { WayOn } from "@/components/common/WayOn";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { requestAccess, useMatterAccessStatus } from "@/api/access";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";

/** Shown instead of a matter the member cannot open. Hidden matters stay indistinguishable from missing ones. */
export function LockedMatter({ matterId }: { matterId: string }) {
  const status = useMatterAccessStatus(matterId, true);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [level, setLevel] = useState<"read" | "edit">("read");
  const [busy, setBusy] = useState(false);

  if (status.isPending) return <p className="text-sm text-muted-foreground">Checking access…</p>;
  if (status.isError || !status.data) {
    return <EmptyState icon="search_off" title="Matter not found" description="It does not exist, or it is outside what you may see. The address may be old." action={<WayOn here="matters" />} />;
  }
  const s = status.data;
  const submit = async () => {
    setBusy(true);
    try {
      await requestAccess(matterId, { level, reason });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matter-access-status", matterId] });
      toast("Access requested — the matter's managers have been asked");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The request was not sent");
    } finally {
      setBusy(false);
    }
  };

  const withdraw = async () => {
    setBusy(true);
    try {
      await apiFetch(`/api/access/matters/${encodeURIComponent(matterId)}/requests/mine`, { method: "DELETE" });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matter-access-status", matterId] });
      toast("Request withdrawn");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The request was not withdrawn");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6" data-testid="locked-matter">
      <PageHeader title={s.title} subtitle="You are not on this matter's team, so you cannot open it yet." />
      <div className="max-w-xl rounded-lg border border-border bg-card p-6">
        {s.pending_request_id ? (
          <div className="space-y-3">
            <p className="text-sm" data-testid="access-request-pending">
              You asked for {s.pending_request?.level === "edit" ? "edit" : "read"} access
              {s.pending_request?.asked_at ? ` on ${formatDate(s.pending_request.asked_at)}` : ""}. The matter's managers decide; you will see it under Updates.
            </p>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => void withdraw()} data-testid="access-request-withdraw">Withdraw the request</Button>
          </div>
        ) : s.can_request ? (
          <div className="space-y-3">
            <p className="text-sm">This matter is limited to its team. Tell the managers why you need it.</p>
            <select
              value={level}
              onChange={(e) => setLevel(e.target.value as "read" | "edit")}
              className="h-9 rounded-md border border-input bg-transparent px-2 text-sm"
              aria-label="Access level"
            >
              <option value="read">Read</option>
              <option value="edit">Edit</option>
            </select>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={3}
              placeholder="Reason (e.g. covering the hearing on 3 October)"
              className="w-full rounded-md border border-input bg-transparent p-2 text-sm"
              data-testid="access-request-reason"
            />
            <Button disabled={busy || reason.trim().length < 3} onClick={() => void submit()} data-testid="access-request-submit">
              Request access
            </Button>
          </div>
        ) : (
          <p className="text-sm">You cannot open this matter.</p>
        )}
      </div>
      <WayOn here="matters" />
    </div>
  );
}
