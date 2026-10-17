import { Link } from "react-router-dom";
import { useAccessCatalog, useMyAccess, useMyMatters } from "@/api/access";
import { EmptyState, SectionLabel, StatusLabel, TableSkeleton } from "@/components/common/primitives";
import { cn } from "@/lib/utils";

const LEVEL_WORDS: Record<string, string> = {
  manage: "Manage: read, change and decide who else may",
  edit: "Edit: read and change",
  read: "Read only",
  none: "No access",
};

/** Settings → My access: what I may do in the firm and on which matters, and why. Read from the same rules the
 *  server enforces, so it never promises more than is allowed. */
export function MyAccess() {
  const access = useMyAccess();
  const catalog = useAccessCatalog();
  const matters = useMyMatters();

  if (access.isPending || catalog.isPending) return <TableSkeleton rows={4} />;
  const roles = (catalog.data?.roles ?? []).filter((r) => access.data?.roles.includes(r.role_key));
  const perms = new Set(access.data?.permissions ?? []);
  const allowed = (catalog.data?.permissions ?? []).filter((p) => perms.has(p.permission) || perms.has("*"));
  const myTeams = matters.data?.teams ?? [];

  return (
    <section className="max-w-3xl space-y-6" id="access" data-testid="my-access">
      <div>
        <SectionLabel>My access</SectionLabel>
        <p className="text-sm text-muted-foreground">
          What you may do across the firm comes from your roles. What you can open comes from your place on each matter: being on its team, a
          grant in your name, or a team you belong to. Roles alone never open a matter.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-border bg-card p-4" data-testid="my-roles">
          <div className="meta-label mb-2">Your roles</div>
          {roles.length ? (
            <ul className="space-y-2">
              {roles.map((r) => (
                <li key={r.role_key}>
                  <div className="text-sm font-semibold text-ink">{r.name}</div>
                  <div className="text-xs text-muted-foreground">{r.description}</div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No firm role yet. Ask an administrator.</p>
          )}
          {myTeams.length > 0 && (
            <div className="mt-3 text-xs text-muted-foreground">Teams: {myTeams.join(", ")}</div>
          )}
        </div>
        <div className="rounded-lg border border-border bg-card p-4" data-testid="my-permissions">
          <div className="meta-label mb-2">So you may</div>
          {allowed.length ? (
            <ul className="space-y-1 text-sm">
              {allowed.map((p) => (
                <li key={p.permission} title={p.help}>
                  <span className="text-ink">{p.label}</span> <span className="text-xs text-muted-foreground">· {p.area}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">Open what you are given access to. You cannot add or change anything.</p>
          )}
          {matters.data && !matters.data.can_edit_content && (
            <p className="mt-3 rounded-md bg-secondary/60 px-2 py-1.5 text-xs text-muted-foreground" data-testid="my-read-only">
              Your roles do not allow adding or changing content, so every matter is read-only for you.
            </p>
          )}
        </div>
      </div>

      <div className="space-y-2">
        <div className="meta-label">Your matters</div>
        {matters.isPending ? (
          <TableSkeleton rows={3} />
        ) : !matters.data?.items.length ? (
          <EmptyState icon="folder_off" title="You are not on any matter yet" description="Matters open to the whole firm are still yours to read." />
        ) : (
          <ul className="divide-y divide-border rounded-md border border-border" data-testid="my-matters">
            {matters.data.items.map((m) => (
              <li key={m.matter_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm">
                <div className="min-w-0">
                  <Link to={`/matters/${m.matter_id}`} className="hover:text-wine">
                    <span className="font-mono-id text-xs text-muted-foreground">{m.matter_number || m.matter_code}</span> {m.title}
                  </Link>
                  <div className="text-xs text-muted-foreground">{m.client_name} · {m.reason}</div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusLabel status={m.status} />
                  <span
                    title={LEVEL_WORDS[m.level]}
                    className={cn("rounded-full border px-2 py-0.5 text-xs",
                      m.level === "manage" ? "border-wine bg-wine-soft text-wine" : m.level === "edit" ? "border-border text-ink" : "border-border text-muted-foreground")}
                    data-testid={`my-level-${m.matter_id}`}
                  >
                    {m.level === "manage" ? "Manage" : m.level === "edit" ? "Edit" : m.level === "read" ? "Read" : "None"}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
        {matters.data && (
          <p className="text-xs text-muted-foreground" data-testid="my-matter-counts">
            {matters.data.firm_wide_matters} matter{matters.data.firm_wide_matters === 1 ? " is" : "s are"} open to the whole firm.
            {matters.data.screened_from > 0 &&
              ` You are screened from ${matters.data.screened_from} matter${matters.data.screened_from === 1 ? "" : "s"} (ethical walls); they do not appear anywhere for you.`}
          </p>
        )}
      </div>
    </section>
  );
}
