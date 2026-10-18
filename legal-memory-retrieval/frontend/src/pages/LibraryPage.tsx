import { can, useMyAccess } from "@/api/access";
import { ContainerBrowser } from "@/components/browser/ContainerBrowser";
import { PageHeader } from "@/components/common/primitives";
import { usePageTitle } from "@/lib/use-page-title";

/** My library: a person's own files that belong to no matter yet, plus files colleagues shared with them. */
export function LibraryPage() {
  usePageTitle("My library");
  const access = useMyAccess();
  // A person whose roles allow no new content can still open what is shared with them, but adds nothing here.
  const canAdd = can(access.data, "content.edit");
  return (
    <div className="space-y-6" data-testid="library-page">
      <PageHeader
        compact
        title="My library"
        subtitle="Drafts, notes and research that do not belong to a matter yet. They are yours: the people you share a file with can open it, and Risk & compliance can read any file to check the firm's obligations (each look is recorded). They are never in firm search or Ask the Firm. Move a file to a matter when it is ready."
      />
      <ContainerBrowser kind="library" id="me" label="My library" level={access.data ? (canAdd ? "manage" : "read") : undefined} />
    </div>
  );
}
