import { Link, useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/common/primitives";

/** What to offer when a record cannot be shown: the places a person was most likely heading. */
export function WayOn({ here }: { here?: "matters" | "documents" | "clients" | "people" }) {
  const all = [
    { key: "matters", to: "/matters", label: "Matters" },
    { key: "documents", to: "/documents", label: "Documents" },
    { key: "clients", to: "/clients", label: "Clients" },
    { key: "people", to: "/people", label: "People" },
  ] as const;
  const { pathname } = useLocation();
  const from = here ?? all.find((a) => pathname.startsWith(`/${a.key}`))?.key;
  const first = all.find((a) => a.key === from) ?? all[0];
  return (
    <div className="flex flex-wrap justify-center gap-2" data-testid="way-on">
      <Button asChild><Link to={first.to}>Back to {first.label.toLowerCase()}</Link></Button>
      <Button asChild variant="outline"><Link to="/">Home</Link></Button>
    </div>
  );
}

/** One "not found" for every record and address: same icon, words, spacing and way on. */
export function NotFoundState({ title = "Not found", what, here, description }: {
  title?: string; what?: string; here?: "matters" | "documents" | "clients" | "people"; description?: string;
}) {
  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-16" data-testid="not-found-state">
      <h1 className="sr-only">{title}</h1>
      <EmptyState icon="search_off" title={title}
        description={description ?? `${what ?? "It"} does not exist, or it is outside what you may see. The link may be old.`}
        action={<WayOn here={here} />} />
    </div>
  );
}
