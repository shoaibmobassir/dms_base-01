import { useCatalog } from "@/api/connectors";
import { SectionLabel } from "@/components/common/primitives";

/**
 * Admin → Integrations → Systems. For the administrator: which of the firm's systems this server's Nango has set up, and
 * for the rest, exactly what to register and the one command that adds it. Client secrets never pass through this page.
 */
export function SystemsAdmin() {
  const catalog = useCatalog();
  if (!catalog.data) return null;
  const rows = catalog.data.items.filter((i) => i.nango_provider && i.use !== "soon");
  const soon = catalog.data.items.filter((i) => i.use === "soon").map((i) => i.label);
  const later = catalog.data.items.filter((i) => i.use === "elsewhere");
  return (
    <section className="max-w-3xl" data-testid="admin-systems">
      <SectionLabel>Connected systems</SectionLabel>
      <p className="mb-3 text-sm text-muted-foreground">
        Each system needs the firm's own app registered in that system's console, then added to Nango.
        {catalog.data.callback_url && (
          <>
            {" "}
            Register this redirect address in every console: <code className="rounded bg-secondary px-1">{catalog.data.callback_url}</code>
          </>
        )}
      </p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="bg-secondary/40 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-3 py-2 font-medium">System</th>
              <th className="px-3 py-2 font-medium">In Nango</th>
              <th className="px-3 py-2 font-medium">Permissions to ask for</th>
              <th className="px-3 py-2 font-medium">Add it</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.key} data-testid="admin-system-row" data-key={r.key}>
                <td className="px-3 py-2 font-medium">{r.label}</td>
                <td className="px-3 py-2">{r.ready ? <span className="text-success">Set up</span> : <span className="text-muted-foreground">Not yet</span>}</td>
                <td className="max-w-[16rem] break-words px-3 py-2 text-xs text-muted-foreground">{r.scopes || "The app's defaults"}</td>
                <td className="px-3 py-2 text-xs">
                  {r.ready ? (
                    "—"
                  ) : (
                    <>
                      <code className="rounded bg-secondary px-1">scripts/nango_setup.py add {r.key}</code>
                      {r.guide && (
                        <>
                          {" "}
                          <a className="text-wine underline-offset-2 hover:underline" href={r.guide} target="_blank" rel="noreferrer">
                            how to register
                          </a>
                        </>
                      )}
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Sign-in works through Nango but reading is not built yet: {soon.join(", ")}.
      </p>
      <details className="mt-2 text-xs text-muted-foreground">
        <summary className="cursor-pointer">Not available through Nango ({later.length})</summary>
        <ul className="mt-1.5 space-y-0.5">
          {later.map((l) => (
            <li key={l.key}>
              <span className="text-foreground">{l.label}</span>: {l.route}
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}
