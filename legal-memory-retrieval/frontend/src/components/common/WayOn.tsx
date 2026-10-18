import { Link, useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";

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
