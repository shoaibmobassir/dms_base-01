import { useAskReason } from "@/components/common/Confirm";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAdminUsers } from "@/api/access";
import { useClients } from "@/api/resources";
import {
  createOpposingWall, endOpposingWall, extendOpposingWall, placeOnOpposingWall, previewOpposingWall, useOpposingWalls,
  type OpposingWall, type WallPreview, type WallScope, type WallSide,
} from "@/api/walls";
import { MatterPicker } from "@/components/common/MatterPicker";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

const selectClass = "h-9 rounded-md border border-border bg-background px-2 text-sm";
type Side = "a" | "b";
type Chosen = WallScope & { label: string };

function useAct() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<string | void>) => {
    setBusy(true);
    try {
      const done = await fn();
      await queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes("walls") || JSON.stringify(q.queryKey).includes("matter-access") });
      if (done) toast(done);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change was not saved");
    } finally {
      setBusy(false);
    }
  };
  return { act, busy };
}

/** Pick clients and matters for one side of a wall. */
function ScopeChooser({ side, chosen, onAdd, onRemove }: { side: Side; chosen: Chosen[]; onAdd: (c: Chosen) => void; onRemove?: (c: Chosen) => void }) {
  const [search, setSearch] = useState("");
  const clients = useClients({ q: search.trim() || undefined });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Input className="h-9 w-36" placeholder="Find a client" aria-label={`Find a client for side ${side.toUpperCase()}`} value={search}
          onChange={(e) => setSearch(e.target.value)} data-testid={`wall-${side}-client-search`} />
        <select value="" aria-label={`Client for side ${side.toUpperCase()}`} className={selectClass} data-testid={`wall-${side}-client`}
          onChange={(e) => {
            const c = (clients.data?.items ?? []).find((x) => x.client_id === e.target.value);
            if (c) onAdd({ scope: "client", id: c.client_id, label: c.name });
          }}>
          <option value="">Add a client…</option>
          {(clients.data?.items ?? []).map((c) => <option key={c.client_id} value={c.client_id}>{c.client_number ? `${c.client_number} · ` : ""}{c.name}</option>)}
        </select>
        <div className="w-64">
          <MatterPicker value={null} placeholder="Or add a single matter" testId={`wall-${side}-matter`}
            onChange={(m) => { if (m) onAdd({ scope: "matter", id: m.matter_id, label: m.title }); }} />
        </div>
      </div>
      {chosen.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chosen.map((c) => (
            <span key={`${c.scope}:${c.id}`} className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-0.5 text-xs" data-testid={`wall-${side}-chip`}>
              <span className="text-muted-foreground">{c.scope === "client" ? "Client" : "Matter"}</span> {c.label}
              {onRemove && <button type="button" aria-label={`Remove ${c.label}`} className="text-muted-foreground hover:text-foreground" onClick={() => onRemove(c)}>×</button>}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function NewWall({ onDone }: { onDone: () => void }) {
  const { act, busy } = useAct();
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  const [labels, setLabels] = useState<Record<Side, string>>({ a: "", b: "" });
  const [sides, setSides] = useState<Record<Side, Chosen[]>>({ a: [], b: [] });
  const [look, setLook] = useState<WallPreview | null>(null);
  const [keep, setKeep] = useState<Record<string, Side>>({});

  const change = (side: Side, next: Chosen[]) => { setSides({ ...sides, [side]: next }); setLook(null); setKeep({}); };
  const body = () => ({
    name: name.trim(), reason: reason.trim(), label_a: labels.a.trim(), label_b: labels.b.trim(),
    side_a: sides.a.map(({ scope, id }) => ({ scope, id })), side_b: sides.b.map(({ scope, id }) => ({ scope, id })), keep,
  });
  const ready = name.trim().length >= 3 && reason.trim().length >= 3 && sides.a.length > 0 && sides.b.length > 0;
  const undecided = (look?.on_both ?? []).filter((p) => !keep[p.member_id]).length;

  return (
    <div className="space-y-3 rounded-md border border-border bg-muted/30 p-3" data-testid="wall-new">
      <div className="flex flex-wrap gap-2">
        <Input className="h-9 w-72" placeholder="Name, e.g. Kestrel v Orrin arbitration" aria-label="Name of the wall" maxLength={160} value={name}
          onChange={(e) => setName(e.target.value)} data-testid="wall-name" />
        <Input className="h-9 min-w-72 flex-1" placeholder="Why the two sides must be kept apart (recorded)" aria-label="Reason for the wall" maxLength={500} value={reason}
          onChange={(e) => setReason(e.target.value)} data-testid="wall-reason" />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {(["a", "b"] as Side[]).map((side) => (
          <div key={side} className="space-y-2">
            <Input className="h-8 w-56 text-sm" placeholder={`Side ${side.toUpperCase()}: what to call it`} aria-label={`Name of side ${side.toUpperCase()}`} maxLength={80}
              value={labels[side]} onChange={(e) => setLabels({ ...labels, [side]: e.target.value })} data-testid={`wall-${side}-label`} />
            <ScopeChooser side={side} chosen={sides[side]}
              onAdd={(c) => { if (![...sides.a, ...sides.b].some((x) => x.scope === c.scope && x.id === c.id)) change(side, [...sides[side], c]); }}
              onRemove={(c) => change(side, sides[side].filter((x) => !(x.scope === c.scope && x.id === c.id)))} />
          </div>
        ))}
      </div>
      {look && (
        <div className="space-y-2 rounded-md border border-border bg-background p-3 text-sm" data-testid="wall-preview">
          <p>
            {(["a", "b"] as Side[]).map((s) => `${look.sides[s].label}: ${look.sides[s].people.length} ${look.sides[s].people.length === 1 ? "person" : "people"}, ${look.sides[s].matters} ${look.sides[s].matters === 1 ? "matter" : "matters"}`).join(" · ")}
          </p>
          {look.on_both.length > 0 && (
            <>
              <p className="text-xs text-muted-foreground">
                These people have worked on both sides. Choose the side each one stays on: they leave the other side&apos;s matters and can no longer see them.
              </p>
              <ul className="divide-y divide-border">
                {look.on_both.map((p) => (
                  <li key={p.member_id} className="flex flex-wrap items-center justify-between gap-2 py-1.5" data-testid="wall-on-both">
                    <span>{p.name} <span className="text-xs text-muted-foreground">({p.a.length} on {look.sides.a.label}, {p.b.length} on {look.sides.b.label})</span></span>
                    <select value={keep[p.member_id] ?? ""} aria-label={`Side for ${p.name}`} className={selectClass} data-testid="wall-keep"
                      onChange={(e) => setKeep({ ...keep, ...(e.target.value ? { [p.member_id]: e.target.value as Side } : {}) })}>
                      <option value="">Stays on…</option>
                      <option value="a">{look.sides.a.label}</option>
                      <option value="b">{look.sides.b.label}</option>
                    </select>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={busy || !ready} data-testid="wall-check"
          onClick={() => void act(async () => { setLook(await previewOpposingWall(body())); })}>See who it affects</Button>
        <Button size="sm" disabled={busy || !ready || !look || undecided > 0} data-testid="wall-create"
          onClick={() => void act(async () => { await createOpposingWall(body()); onDone(); return "Wall put up"; })}>Put up wall</Button>
        <Button size="sm" variant="ghost" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}

function SideColumn({ side }: { side: WallSide }) {
  return (
    <div className="min-w-0 space-y-1.5">
      <p className="text-sm font-medium">{side.label} <span className="text-xs font-normal text-muted-foreground">· {side.matters} {side.matters === 1 ? "matter" : "matters"}</span></p>
      <div className="flex flex-wrap gap-1.5">
        {side.scopes.map((s) => (
          <span key={`${s.scope}:${s.scope_id}`} className="rounded-full border border-border px-2.5 py-0.5 text-xs" data-testid="wall-scope">
            <span className="text-muted-foreground">{s.scope === "client" ? "Client" : "Matter"}</span> {s.number ? `${s.number} · ` : ""}{s.label ?? s.scope_id}
          </span>
        ))}
      </div>
      <p className="text-xs text-muted-foreground" data-testid="wall-people">
        {side.people.length ? side.people.map((p) => `${p.name}${p.placed ? " (placed)" : ""}`).join(", ") : "Nobody yet"}
      </p>
    </div>
  );
}

function WallCard({ wall }: { wall: OpposingWall }) {
  const { act, busy } = useAct();
  const askReason = useAskReason();
  const users = useAdminUsers();
  const [mode, setMode] = useState<"" | "person" | "scope">("");
  const [side, setSide] = useState<Side>("a");
  const [memberId, setMemberId] = useState("");
  const [why, setWhy] = useState("");
  const done = () => { setMode(""); setMemberId(""); setWhy(""); };

  const end = async () => {
    const reason = await askReason({ title: `End the wall “${wall.name}”?`, description: "Its screens come down. The reason is recorded.", confirmLabel: "End wall" });
    if (!reason) return;
    void act(() => endOpposingWall(wall.wall_id, { reason }).then((r) => (r.ended ? "Wall ended" : "Asked: a second person must approve before the wall ends")));
  };

  return (
    <li className="space-y-3 py-3" data-testid="wall-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium" data-testid="wall-card-name">{wall.name}</p>
          <p className="text-xs text-muted-foreground">
            {wall.reason} · since {formatDate(wall.created_at)}{wall.created_by_name ? ` · ${wall.created_by_name}` : ""} · {wall.screens} {wall.screens === 1 ? "screen" : "screens"} in place
          </p>
        </div>
        {wall.status === "active" && (
          <span className="flex flex-wrap gap-1.5">
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setMode(mode === "scope" ? "" : "scope")} data-testid="wall-extend">Add client or matter</Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setMode(mode === "person" ? "" : "person")} data-testid="wall-place">Place a person</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={end} data-testid="wall-end">End wall</Button>
          </span>
        )}
        {wall.status === "ending" && (
          <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground" data-testid="wall-ending">
            {wall.end_requested_by_name ?? "Someone"} asked to end it: {wall.end_reason}
            {wall.can_approve_end ? (
              <>
                <Button size="sm" disabled={busy} data-testid="wall-end-approve"
                  onClick={() => void act(() => endOpposingWall(wall.wall_id, { approve: true }).then(() => "Wall ended"))}>Approve</Button>
                <Button size="sm" variant="outline" disabled={busy} data-testid="wall-end-refuse"
                  onClick={() => void act(() => endOpposingWall(wall.wall_id, { approve: false }).then(() => "Refused; the wall stays"))}>Refuse</Button>
              </>
            ) : <span>· waiting for a second person</span>}
          </span>
        )}
        {wall.status === "ended" && <span className="text-xs text-muted-foreground">Ended {wall.ended_at ? formatDate(wall.ended_at) : ""}{wall.end_reason ? `: ${wall.end_reason}` : ""}</span>}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <SideColumn side={wall.sides.a} />
        <SideColumn side={wall.sides.b} />
      </div>
      {mode !== "" && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/30 p-2">
          <select value={side} onChange={(e) => setSide(e.target.value as Side)} aria-label="Side" className={selectClass} data-testid="wall-side">
            <option value="a">{wall.sides.a.label}</option>
            <option value="b">{wall.sides.b.label}</option>
          </select>
          {mode === "person" ? (
            <>
              <select value={memberId} onChange={(e) => setMemberId(e.target.value)} aria-label="Person to place" className={selectClass} data-testid="wall-person">
                <option value="">Person…</option>
                {(users.data ?? []).filter((u) => u.active !== false).map((u) => <option key={u.member_id} value={u.member_id}>{u.name}</option>)}
              </select>
              <Input className="h-9 w-72" placeholder="Why this person is on that side (recorded)" aria-label="Reason" maxLength={500} value={why}
                onChange={(e) => setWhy(e.target.value)} data-testid="wall-person-reason" />
              <Button size="sm" disabled={busy || !memberId || why.trim().length < 3} data-testid="wall-person-save"
                onClick={() => void act(() => placeOnOpposingWall(wall.wall_id, { member_id: memberId, side, reason: why.trim() }).then(() => { done(); return "Placed; the other side is now closed to them"; }))}>
                Place
              </Button>
            </>
          ) : (
            <ScopeChooser side={side} chosen={[]}
              onAdd={(c) => void act(() => extendOpposingWall(wall.wall_id, { side, scope: c.scope, id: c.id }).then(() => { done(); return `${c.label} added to ${wall.sides[side].label}`; }))} />
          )}
        </div>
      )}
    </li>
  );
}

/** Opposing-team walls (plan 23): a standing rule that keeps the people of two sides out of each other's matters. */
export function OpposingWalls() {
  const [showEnded, setShowEnded] = useState(false);
  const walls = useOpposingWalls(showEnded);
  const [adding, setAdding] = useState(false);
  const items = walls.data ?? [];
  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="opposing-walls">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionLabel>Opposing-team walls</SectionLabel>
        <span className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <input type="checkbox" checked={showEnded} onChange={(e) => setShowEnded(e.target.checked)} data-testid="walls-show-ended" /> Show ended
          </label>
          {!adding && <Button size="sm" onClick={() => setAdding(true)} data-testid="wall-new-open">New wall</Button>}
        </span>
      </div>
      <p className="max-w-3xl text-xs text-muted-foreground">
        Two sides that must not see each other&apos;s work. Anyone who has worked on one side&apos;s matters is kept out of the other&apos;s, and that holds for matters
        opened later and for people who join later. Nobody can be staffed or given access across the wall while it stands.
      </p>
      {adding && <NewWall onDone={() => setAdding(false)} />}
      {items.length > 0 ? (
        <ul className="divide-y divide-border" data-testid="wall-list">{items.map((w) => <WallCard key={w.wall_id} wall={w} />)}</ul>
      ) : !adding && <p className="text-sm text-muted-foreground">No opposing-team walls.</p>}
    </section>
  );
}
