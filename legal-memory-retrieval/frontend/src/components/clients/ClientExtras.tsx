import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { useClients } from "@/api/resources";
import type { ClientDetail } from "@/api/types";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";

// Mirrors app/firm/client_extras.py (plan 23): a client's group, its contacts, and merging two records.

export type ClientRef = { client_id: string; client_number: string | null; name: string; status?: string | null };
export type Contact = { contact_id: string; name: string; title: string; email: string; phone: string; notes: string; is_primary: boolean };
export type ClientExtrasData = {
  group?: { parent: ClientRef | null; children: (ClientRef & { matters: number })[] }
  contacts?: Contact[]
  merged_into?: ClientRef | null
  former_numbers?: string[]
};
type MergePlan = { from: ClientRef; into: ClientRef; moves: Record<string, number>; children: number };

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });
const label = (c: ClientRef) => `${c.client_number ? `${c.client_number} · ` : ""}${c.name}`;
const MOVES: Record<string, string> = {
  matters: "matters", documents: "documents", client_notes: "notes", client_contacts: "contacts", client_screens: "walls", upload_batches: "uploads",
};

function useChange(clientId: string) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const change = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: [identityKey, "client", clientId] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "clients"] });
      if (done) toast(done);
      return true;
    } catch (err) {
      toast(firmError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { change, busy };
}

/** Find a client by name or number (any client of the firm). */
function ClientChooser({ exclude, onChoose, testId }: { exclude: string; onChoose: (c: ClientRef) => void; testId: string }) {
  const [q, setQ] = useState("");
  const found = useClients({ q: q.trim().length >= 2 ? q.trim() : undefined });
  const items = q.trim().length >= 2 ? (found.data?.items ?? []).filter((c) => c.client_id !== exclude).slice(0, 8) : [];
  return (
    <div className="space-y-1">
      <Input className="h-9" placeholder="Client name or number" aria-label="Find a client" value={q} onChange={(e) => setQ(e.target.value)} data-testid={`${testId}-search`} />
      {items.length > 0 && (
        <ul className="max-h-48 overflow-y-auto rounded-md border border-border">
          {items.map((c) => (
            <li key={c.client_id}>
              <button type="button" className="block w-full px-2 py-1.5 text-left text-sm hover:bg-secondary" data-testid={`${testId}-option`}
                onClick={() => { onChoose({ client_id: c.client_id, client_number: c.client_number ?? null, name: c.name }); setQ(""); }}>
                {label({ client_id: c.client_id, client_number: c.client_number ?? null, name: c.name })}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A record that was merged into another says so, and nothing else can be done with it. */
export function MergedBanner({ into }: { into?: ClientRef | null }) {
  if (!into) return null;
  return (
    <div className="flex items-center gap-2 rounded-md border border-border bg-secondary/50 px-4 py-2.5 text-sm" data-testid="client-merged">
      <Icon name="merge" className="text-muted-foreground" style={{ fontSize: 18 }} />
      <span>This record was merged into <Link to={`/clients/${encodeURIComponent(into.client_id)}`} className="font-semibold text-wine hover:underline">{label(into)}</Link>. Its matters, documents and notes are there.</span>
    </div>
  );
}

/** The group a client belongs to, and the entities under it. */
export function ClientGroup({ client, canEdit }: { client: ClientDetail & ClientExtrasData; canEdit: boolean }) {
  const { change, busy } = useChange(client.client_id);
  const [choosing, setChoosing] = useState(false);
  const group = client.group;
  const base = `/api/clients/${encodeURIComponent(client.client_id)}/parent`;
  return (
    <section data-testid="client-group">
      <SectionLabel right={canEdit && !choosing ? (
        <button type="button" className="text-xs font-semibold text-wine hover:underline" onClick={() => setChoosing(true)} data-testid="client-group-set">
          {group?.parent ? "Change group" : "Put in a group"}
        </button>
      ) : undefined}>
        Group
      </SectionLabel>
      {group?.parent ? (
        <p className="text-sm">
          Part of <Link to={`/clients/${encodeURIComponent(group.parent.client_id)}`} className="font-semibold text-wine hover:underline" data-testid="client-group-parent">{label(group.parent)}</Link>
          {canEdit && <button type="button" disabled={busy} className="ml-3 text-xs text-muted-foreground hover:underline" data-testid="client-group-clear"
            onClick={() => void change(() => apiFetch(base, json("PUT", { parent_client_id: null })), "Taken out of the group")}>Take out</button>}
        </p>
      ) : !group?.children.length && <p className="text-sm text-muted-foreground">Stands alone: not part of a group, and no client is under it.</p>}
      {(group?.children.length ?? 0) > 0 && (
        <ul className="mt-1 space-y-0.5 text-sm" data-testid="client-group-children">
          {group!.children.map((c) => (
            <li key={c.client_id}>
              <Link to={`/clients/${encodeURIComponent(c.client_id)}`} className="hover:underline">{label(c)}</Link>
              <span className="text-xs text-muted-foreground"> · {c.matters} {c.matters === 1 ? "matter" : "matters"}</span>
            </li>
          ))}
        </ul>
      )}
      {choosing && (
        <div className="mt-2 max-w-sm space-y-1">
          <ClientChooser exclude={client.client_id} testId="client-group"
            onChoose={(c) => void change(() => apiFetch(base, json("PUT", { parent_client_id: c.client_id })), `Now part of ${c.name}`).then((ok) => ok && setChoosing(false))} />
          <button type="button" className="text-xs text-muted-foreground hover:underline" onClick={() => setChoosing(false)}>Cancel</button>
        </div>
      )}
    </section>
  );
}

/** The people to talk to at the client. One is the main contact. */
export function ClientContacts({ client, canEdit }: { client: ClientDetail & ClientExtrasData; canEdit: boolean }) {
  const { change, busy } = useChange(client.client_id);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ name: "", title: "", email: "", phone: "" });
  const base = `/api/clients/${encodeURIComponent(client.client_id)}/contacts`;
  const items = client.contacts ?? [];
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <section data-testid="client-contacts">
      <SectionLabel right={canEdit && !adding ? (
        <button type="button" className="text-xs font-semibold text-wine hover:underline" onClick={() => setAdding(true)} data-testid="client-contact-add">Add a contact</button>
      ) : undefined}>
        Contacts
      </SectionLabel>
      {items.length === 0 && !adding && <p className="text-sm text-muted-foreground">No contacts recorded.</p>}
      <ul className="divide-y divide-border">
        {items.map((c) => (
          <li key={c.contact_id} className="flex flex-wrap items-baseline justify-between gap-2 py-2 text-sm" data-testid="client-contact">
            <span className="min-w-0">
              <span className="font-medium">{c.name}</span>{c.title && <span className="text-muted-foreground"> · {c.title}</span>}
              {c.is_primary && <span className="ml-2 rounded bg-wine-soft px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-wine">Main</span>}
              <span className="block text-xs text-muted-foreground">{[c.email, c.phone].filter(Boolean).join(" · ")}</span>
            </span>
            {canEdit && (
              <span className="flex gap-3 text-xs">
                {!c.is_primary && <button type="button" disabled={busy} className="hover:underline" data-testid="client-contact-main"
                  onClick={() => void change(() => apiFetch(`${base}/${encodeURIComponent(c.contact_id)}`, json("PATCH", { is_primary: true })))}>Make main</button>}
                <button type="button" disabled={busy} className="text-muted-foreground hover:underline" data-testid="client-contact-remove"
                  onClick={() => void change(() => apiFetch(`${base}/${encodeURIComponent(c.contact_id)}`, json("DELETE")))}>Remove</button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <form className="mt-2 grid max-w-xl gap-2 sm:grid-cols-2" onSubmit={(e) => {
          e.preventDefault();
          void change(() => apiFetch(base, json("POST", { ...form, is_primary: items.length === 0 })), "Contact added").then((ok) => { if (ok) { setAdding(false); setForm({ name: "", title: "", email: "", phone: "" }); } });
        }}>
          <Input className="h-9" placeholder="Name" aria-label="Contact name" value={form.name} onChange={set("name")} maxLength={200} data-testid="client-contact-name" />
          <Input className="h-9" placeholder="Position" aria-label="Position" value={form.title} onChange={set("title")} maxLength={200} />
          <Input className="h-9" type="email" placeholder="Email" aria-label="Email" value={form.email} onChange={set("email")} maxLength={200} data-testid="client-contact-email" />
          <Input className="h-9" placeholder="Phone" aria-label="Phone" value={form.phone} onChange={set("phone")} maxLength={60} />
          <span className="flex gap-2 sm:col-span-2">
            <Button type="submit" size="sm" disabled={busy || !form.name.trim()} data-testid="client-contact-save">Save contact</Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
          </span>
        </form>
      )}
    </section>
  );
}

/** Merge this record into another client: shows what would move first; needs a reason. */
export function MergeClientDialog({ client, onClose, onMerged }: { client: ClientRef; onClose: () => void; onMerged: (into: ClientRef) => void }) {
  const { change, busy } = useChange(client.client_id);
  const [plan, setPlan] = useState<MergePlan | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const choose = async (into: ClientRef) => {
    setError(null);
    try {
      setPlan(await apiFetch<MergePlan>(`/api/clients/${encodeURIComponent(client.client_id)}/merge-plan?into=${encodeURIComponent(into.client_id)}`));
    } catch (err) {
      setError(firmError(err));
    }
  };
  const moves = plan ? Object.entries(plan.moves).filter(([, n]) => n > 0) : [];
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-lg" data-testid="merge-client-dialog">
        <DialogHeader>
          <DialogTitle>Merge {client.name} into another client</DialogTitle>
          <DialogDescription>
            For one client entered twice. Everything on this record moves to the one you choose; this name becomes an alias of it and this
            number keeps finding it. Matter numbers do not change. This cannot be undone.
          </DialogDescription>
        </DialogHeader>
        {!plan ? (
          <div className="space-y-3">
            <ClientChooser exclude={client.client_id} testId="merge-client" onChoose={(c) => void choose(c)} />
            <div className="flex justify-end"><Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button></div>
          </div>
        ) : (
          <div className="space-y-3 text-sm">
            <p data-testid="merge-client-plan">
              Into <span className="font-semibold">{label(plan.into)}</span>: {moves.length ? moves.map(([k, n]) => `${n} ${MOVES[k] ?? k.replace(/_/g, " ")}`).join(", ") : "nothing to move"}
              {plan.children ? `; ${plan.children} ${plan.children === 1 ? "entity" : "entities"} under it` : ""}.
            </p>
            <Input className="h-9" placeholder="Why are these the same client? (recorded)" aria-label="Reason for the merge" maxLength={1000} value={reason}
              onChange={(e) => setReason(e.target.value)} data-testid="merge-client-reason" />
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="ghost" disabled={busy} onClick={onClose}>Cancel</Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setPlan(null)}>Choose another</Button>
              <Button size="sm" variant="destructive" disabled={busy || reason.trim().length < 3} data-testid="merge-client-confirm"
                onClick={() => void change(() => apiFetch(`/api/clients/${encodeURIComponent(client.client_id)}/merge`, json("POST", { into_client_id: plan.into.client_id, reason: reason.trim() })),
                  `Merged into ${plan.into.name}`).then((ok) => ok && onMerged(plan.into))}>
                Merge
              </Button>
            </div>
          </div>
        )}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
