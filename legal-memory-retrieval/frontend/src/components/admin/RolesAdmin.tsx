import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { useFirmRoles, type FirmRole } from "@/api/access";
import { useConfirm } from "@/components/common/Confirm";
import { StepDialog } from "@/components/common/StepDialog";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";

type Permission = { permission: string; area: string; label: string; help: string };
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

/**
 * What each role allows (plan 21, S11): one row per permission, one column per role. A permission is what a
 * person may do anywhere in the firm; it never opens a client's file by itself.
 */
/** Roles that only programs hold. */
export const PROGRAM_ROLES = new Set(["directory", "integration"]);

export function RolesSection({ canEdit }: { canEdit: boolean }) {
  const { identityKey, toast } = useApp();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const roles = useFirmRoles();
  const catalog = useQuery({
    queryKey: [identityKey, "admin-permissions"],
    queryFn: () => apiFetch<{ items: Permission[] }>("/api/admin/permissions").then((r) => r.items),
    enabled: Boolean(identityKey),
  });
  const [, setBusy] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  // Editing is a mode with a draft: nothing is saved until the changes have been reviewed (plan 29).
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string[]>>({});
  const [reviewing, setReviewing] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes("roles") });

  const act = async (key: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(key);
    try {
      await fn();
      await refresh();
      if (done) toast(done);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(null);
    }
  };
  const known = new Set((catalog.data ?? []).map((p) => p.permission));
  const labelOf = (permission: string) => (catalog.data ?? []).find((p) => p.permission === permission)?.label ?? permission;
  const has = (role: FirmRole, permission: string) => (draft[role.role_key] ?? role.permissions).includes(permission);
  const flip = (role: FirmRole, permission: string) =>
    setDraft((d) => {
      const now = d[role.role_key] ?? role.permissions;
      const next = now.includes(permission) ? now.filter((x) => x !== permission) : [...now, permission];
      const same = next.length === role.permissions.length && next.every((x) => role.permissions.includes(x));
      const out = { ...d };
      if (same) delete out[role.role_key]; else out[role.role_key] = next;
      return out;
    });
  /** Per role: what would be gained and lost, in the permissions' own names. */
  const changes = (roles.data ?? []).filter((r) => draft[r.role_key]).map((r) => ({
    role: r,
    gains: draft[r.role_key].filter((x) => !r.permissions.includes(x)).map(labelOf),
    losses: r.permissions.filter((x) => !draft[r.role_key].includes(x)).map(labelOf),
  }));
  const changeCount = changes.reduce((n, c) => n + c.gains.length + c.losses.length, 0);
  const stopEditing = () => { setEditing(false); setDraft({}); setReviewing(false); };
  const save = async () => {
    for (const c of changes) {
      await apiFetch(`/api/admin/roles/${encodeURIComponent(c.role.role_key)}/permissions`,
        json("PUT", { permissions: draft[c.role.role_key].filter((p) => known.has(p)) }));
    }
    await refresh();
    toast(`Saved ${changeCount} ${changeCount === 1 ? "change" : "changes"} to ${changes.length} ${changes.length === 1 ? "role" : "roles"}`);
    stopEditing();
  };

  if (roles.isPending || catalog.isPending) return <p className="text-sm text-muted-foreground">Loading roles…</p>;
  // Roles for programs (directory sync, integrations) are managed with their keys, not in this table for people.
  const list = (roles.data ?? []).filter((r) => !PROGRAM_ROLES.has(r.role_key));
  const areas = [...new Set((catalog.data ?? []).map((p) => p.area))];

  return (
    <div className="space-y-4" data-testid="roles-admin">
      <p className="max-w-3xl text-sm text-muted-foreground">
        A role says what a person may do anywhere in the firm. It never opens a matter by itself: reading and changing a
        client's file comes from the person's place on that matter. A person whose roles all lack “Add and change content” is read-only.
      </p>
      {canEdit && (
        editing ? (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-wine/40 bg-wine-soft/30 px-4 py-3 text-sm" data-testid="roles-editing-bar">
            <span className="font-medium">Editing permissions.</span>
            <span className="text-muted-foreground">Tick or untick as needed; nothing is saved until you have reviewed the changes.</span>
            <span className="ml-auto flex gap-2">
              <Button variant="outline" size="sm" onClick={stopEditing} data-testid="roles-discard">{changeCount ? "Discard changes" : "Stop editing"}</Button>
              <Button size="sm" disabled={changeCount === 0} onClick={() => setReviewing(true)} data-testid="roles-review">
                Review {changeCount || ""} {changeCount === 1 ? "change" : "changes"}
              </Button>
            </span>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => setEditing(true)} data-testid="roles-edit"><Icon name="edit" style={{ fontSize: 16 }} /> Edit permissions…</Button>
            <Button variant="outline" size="sm" onClick={() => { setName(""); setAdding(true); }} data-testid="roles-add"><Icon name="add" style={{ fontSize: 16 }} /> Add a role…</Button>
          </div>
        )
      )}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[900px] border-collapse text-sm">
          <thead>
            <tr className="border-b border-border bg-secondary/50 text-left">
              <th className="sticky left-0 z-10 min-w-[16rem] bg-secondary px-3 py-2 font-medium">Permission</th>
              {list.map((r) => (
                <th key={r.role_key} className="px-2 py-2 text-center align-bottom font-medium" title={r.description}>
                  <span className="block text-xs leading-tight">{r.name}</span>
                  <span className="block text-xs font-normal text-muted-foreground">{r.member_count} {r.member_count === 1 ? "person" : "people"}</span>
                  {canEdit && editing && r.is_system === false && r.member_count === 0 && (
                    <button type="button" className="text-xs font-normal text-destructive hover:underline" data-testid={`role-delete-${r.role_key}`}
                      onClick={async () => {
                        if (!(await confirm({ title: `Delete the role “${r.name}”?`, description: "Nobody holds it. It is recorded in the audit trail.", confirmLabel: "Delete role", destructive: true }))) return;
                        void act(r.role_key, () => apiFetch(`/api/admin/roles/${encodeURIComponent(r.role_key)}`, json("DELETE")), `Role “${r.name}” deleted`);
                      }}>
                      Delete…
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {areas.map((area) => [
              <tr key={area} className="border-b border-border bg-background">
                <td colSpan={list.length + 1} className="px-3 pb-1 pt-3"><SectionLabel>{area}</SectionLabel></td>
              </tr>,
              ...(catalog.data ?? []).filter((p) => p.area === area).map((p) => (
                <tr key={p.permission} className="border-b border-border last:border-0" data-testid={`permission-row-${p.permission}`}>
                  <td className="sticky left-0 z-10 max-w-xs bg-card px-3 py-2">
                    <span className="block">{p.label}</span>
                    {p.help && <span className="block text-xs text-muted-foreground">{p.help}</span>}
                  </td>
                  {list.map((r) => {
                    const on = has(r, p.permission);
                    const changed = on !== r.permissions.includes(p.permission);
                    return (
                      <td key={r.role_key} className={`px-2 py-2 text-center ${changed ? "bg-wine-soft/50" : ""}`}>
                        {canEdit && editing ? (
                          <input type="checkbox" checked={on} onChange={() => flip(r, p.permission)}
                            aria-label={`${r.name}: ${p.label}`} data-testid={`role-permission-${r.role_key}-${p.permission}`} />
                        ) : on ? (
                          <span data-testid={`role-permission-${r.role_key}-${p.permission}`} data-allowed="true"><Icon name="check" className="text-wine" style={{ fontSize: 16 }} aria-label="Allowed" /></span>
                        ) : (
                          <span className="text-muted-foreground" aria-label="Not allowed" data-testid={`role-permission-${r.role_key}-${p.permission}`} data-allowed="false">–</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              )),
            ])}
          </tbody>
        </table>
      </div>
      <StepDialog open={reviewing} onClose={() => setReviewing(false)} title="Review the changes" confirmLabel={`Save ${changeCount} ${changeCount === 1 ? "change" : "changes"}`}
        onConfirm={save} testId="roles-review-dialog"
        steps={[{ name: "Review", question: "These changes take effect at once for everyone who holds each role, and are recorded in the audit trail.", ready: changeCount > 0, body: (
          <ul className="space-y-3 text-sm" data-testid="roles-review-list">
            {changes.map((c) => (
              <li key={c.role.role_key}>
                <div className="font-medium">{c.role.name} <span className="font-normal text-muted-foreground">· {c.role.member_count} {c.role.member_count === 1 ? "person" : "people"}</span></div>
                {c.gains.length > 0 && <div className="text-foreground">Will be allowed: {c.gains.join("; ")}</div>}
                {c.losses.length > 0 && <div className="text-destructive">Will no longer be allowed: {c.losses.join("; ")}</div>}
              </li>
            ))}
          </ul>
        ) }]} />
      <StepDialog open={adding} onClose={() => setAdding(false)} title="Add a role" confirmLabel="Add the role" testId="role-add-dialog"
        onConfirm={async () => { await apiFetch("/api/admin/roles", json("POST", { name: name.trim() })); await refresh(); toast(`Role “${name.trim()}” added`); }}
        steps={[{ name: "Name", question: "Name it. It starts with only “Add and change content”; choose more with Edit permissions.", ready: name.trim().length >= 2, body: (
          <Input placeholder="e.g. Docketing clerk" aria-label="Name of a new role" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} data-testid="role-new-name" />
        ) }]} />
    </div>
  );
}
