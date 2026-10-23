import { useConfirm } from "@/components/common/Confirm";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, authHeaders } from "@/api/client";
import { firmError } from "@/api/firm";
import { EmptyState, Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

type Note = { note_id: string; text: string; pinned: boolean; author_name: string | null; created_at: string; updated_at: string; mine: boolean; can_change: boolean };
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

/** Notes on a matter (plan 23): what the team wants the next person to know. Pinned ones stay on top. */
export function MatterNotes({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const base = `/api/matters/${encodeURIComponent(matterId)}/notes`;
  const notes = useQuery({ queryKey: [identityKey, "matter", matterId, "notes"], queryFn: () => apiFetch<{ items: Note[] }>(base).then((r) => r.items), enabled: Boolean(identityKey) });
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const confirm = useConfirm();
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "matter", matterId, "notes"] });
      if (done) toast(done);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const items = notes.data ?? [];
  return (
    <div className="space-y-4" data-testid="matter-notes">
      {canEdit && (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void act(() => apiFetch(base, json("POST", { text: text.trim() })).then(() => setText("")), "Note added"); }}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={5000} aria-label="A note for the team"
            placeholder="A note for whoever picks this matter up next" data-testid="matter-note-text"
            className="w-full resize-y rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring" />
          <Button type="submit" size="sm" disabled={busy || !text.trim()} data-testid="matter-note-add">Add note</Button>
        </form>
      )}
      {notes.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : items.length === 0 ? (
        <EmptyState icon="sticky_note_2" title="No notes on this matter yet" description={canEdit ? "Notes are for the team: they are not filed as documents." : undefined} />
      ) : (
        <ul className="space-y-2">
          {items.map((n) => (
            <li key={n.note_id} className="rounded-md border border-border bg-card px-3 py-2 text-sm" data-testid="matter-note">
              <p className="whitespace-pre-line">{n.text}</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                {n.pinned && <span className="inline-flex items-center gap-1 text-wine"><Icon name="push_pin" style={{ fontSize: 13 }} /> Pinned</span>}
                <span>{[n.author_name, formatDate(n.created_at)].filter(Boolean).join(" · ")}</span>
                {n.can_change && (
                  <>
                    <button type="button" className="hover:underline" disabled={busy} data-testid="matter-note-pin"
                      onClick={() => void act(() => apiFetch(`${base}/${encodeURIComponent(n.note_id)}`, json("PATCH", { pinned: !n.pinned })), n.pinned ? "Note unpinned" : "Note pinned to the top")}>
                      {n.pinned ? "Unpin" : "Pin"}
                    </button>
                    <button type="button" className="hover:underline" disabled={busy} data-testid="matter-note-delete"
                      onClick={async () => { if (await confirm({ title: "Delete this note?", description: "It is removed for everyone on the matter.", confirmLabel: "Delete note" })) void act(() => apiFetch(`${base}/${encodeURIComponent(n.note_id)}`, json("DELETE")), "Note deleted"); }}>
                      Delete
                    </button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Everything the viewer may download in a matter (or one folder of it) as a single zip. */
export async function downloadZip(matterId: string, folder?: string): Promise<void> {
  const res = await fetch(`/api/records/matters/${encodeURIComponent(matterId)}/documents.zip${folder ? `?folder=${encodeURIComponent(folder)}` : ""}`,
    { headers: authHeaders(), credentials: "same-origin" });
  if (!res.ok) throw new ApiError(res.status, await res.text());
  const name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("content-disposition") ?? "")?.[1];
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name ? decodeURIComponent(name) : "documents.zip";
  a.click();
  URL.revokeObjectURL(url);
}
