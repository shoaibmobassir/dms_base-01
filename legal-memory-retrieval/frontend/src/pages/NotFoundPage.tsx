import { useLocation } from "react-router-dom";
import { NotFoundState } from "@/components/common/WayOn";
import { usePageTitle } from "@/lib/use-page-title";

/** An address the app does not know: the same not-found as a missing record, naming the address. */
export function NotFoundPage() {
  usePageTitle("Not found");
  const { pathname } = useLocation();
  return (
    <div data-testid="not-found">
      <NotFoundState title="There is nothing at this address" description={`“${pathname}” is not a page here. The link may be old, or mistyped.`} />
    </div>
  );
}
