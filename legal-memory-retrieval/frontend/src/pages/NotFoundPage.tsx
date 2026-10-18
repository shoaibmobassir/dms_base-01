import { Link, useLocation } from "react-router-dom";
import { EmptyState } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { usePageTitle } from "@/lib/use-page-title";

/** An address the app does not know. Say so, instead of quietly showing Home. */
export function NotFoundPage() {
  usePageTitle("Not found");
  const { pathname } = useLocation();
  return (
    <div className="py-16" data-testid="not-found">
      <h1 className="sr-only">Page not found</h1>
      <EmptyState
        icon="explore_off"
        title="There is nothing at this address"
        description={`“${pathname}” is not a page here. The link may be old, or mistyped.`}
        action={
          <div className="flex flex-wrap justify-center gap-2">
            <Button asChild><Link to="/">Go to Home</Link></Button>
            <Button asChild variant="outline"><Link to="/matters">Matters</Link></Button>
            <Button asChild variant="outline"><Link to="/documents">Documents</Link></Button>
          </div>
        }
      />
    </div>
  );
}
