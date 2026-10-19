import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { useFirmRoles, type FirmRole } from "@/api/access";
import { useConfirm } from "@/components/common/Confirm";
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
  const [busy, setBusy] = useState<string | null>(null);
  const [name, setName] = useState("");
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
  const toggle = async (role: FirmRole, permission: string) => {
    const on = role.permissions.includes(permission);
    const next = on ? role.permissions.filter((p) => p !== permission) : [...role.permissions, permission];
    const known = new Set((catalog.data ?? []).map((p) => p.permission));
    const label = (catalog.data ?? []).find((p) => p.permission === permission)?.label ?? permission;
    // Changing a role changes what everyone who holds it may do: ask when anyone does.
    if (role.member_count > 0) {
      const ok = await confirm({
        title: `${on ? "Stop allowing" : "Allow"} “${label}” for ${role.name}?`,
        description: `It changes straight away for the ${role.member_count} ${role.member_count === 1 ? "person" : "people"} with this role. It is recorded in the audit trail.`,
        confirmLabel: on ? "Stop allowing" : "Allow",
        destructive: on,
      });
      if (!ok) return;
    }
    void act(`${role.role_key}:${permission}`, () =>
      apiFetch(`/api/admin/roles/${encodeURIComponent(role.role_key)}/permissions`, json("PUT", { permissions: next.filter((p) => known.has(p)) })),
      `${role.name}: “${label}” ${on ? "no longer allowed" : "allowed"}`);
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
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[900px] border-collapse text-sm">
          <thead>
            <tr className="border-b border-border bg-secondary/50 text-left">
              <th className="sticky left-0 z-10 min-w-[16rem] bg-secondary px-3 py-2 font-medium">Permission</th>
              {list.map((r) => (
                <th key={r.role_key} className="px-2 py-2 text-center align-bottom font-medium" title={r.description}>
                  <span className="block text-xs leading-tight">{r.name}</span>
                  <span className="block text-xs font-normal text-muted-foreground">{r.member_count} {r.member_count === 1 ? "person" : "people"}</span>
                  {canEdit && r.is_system === false && r.member_count === 0 && (
                    <button type="button" className="text-xs font-normal text-destructive hover:underline" data-testid={`role-delete-${r.role_key}`}
                      onClick={() => void act(r.role_key, () => apiFetch(`/api/admin/roles/${encodeURIComponent(r.role_key)}`, json("DELETE")), `Role “${r.name}” deleted`)}>
                      Delete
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
                    const on = r.permissions.includes(p.permission);
                    const key = `${r.role_key}:${p.permission}`;
                    return (
                      <td key={r.role_key} className="px-2 py-2 text-center">
                        {canEdit ? (
                          <input type="checkbox" checked={on} disabled={busy === key} onChange={() => void toggle(r, p.permission)}
                            aria-label={`${r.name}: ${p.label}`} data-testid={`role-permission-${r.role_key}-${p.permission}`} />
                        ) : on ? (
                          <Icon name="check" className="text-wine" style={{ fontSize: 16 }} aria-label="Allowed" />
                        ) : (
                          <span className="text-muted-foreground" aria-label="Not allowed">–</span>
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
      {canEdit && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
          e.preventDefault();
          if (name.trim().length >= 2) void act("new", () => apiFetch("/api/admin/roles", json("POST", { name: name.trim() })).then(() => setName("")), "Role added");
        }}>
          <Input className="h-9 w-64" placeholder="Name of a new role" aria-label="Name of a new role" maxLength={60} value={name}
            onChange={(e) => setName(e.target.value)} data-testid="role-new-name" />
          <Button type="submit" size="sm" disabled={name.trim().length < 2 || busy === "new"} data-testid="role-new-submit">Add role</Button>
        </form>
      )}
    </div>
  );
}
