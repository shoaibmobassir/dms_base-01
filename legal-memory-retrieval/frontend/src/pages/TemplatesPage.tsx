import { useWorkspaceItems } from "@/api/workspaces";
import { ContainerBrowser } from "@/components/browser/ContainerBrowser";
import { PageHeader } from "@/components/common/primitives";
import { usePageTitle } from "@/lib/use-page-title";

/** The firm's templates and precedents: approved starting points that are copied, never edited in place. */
export function TemplatesPage() {
  usePageTitle("Firm templates");
  const root = useWorkspaceItems("firm", "templates", { folder: "" });
  return (
    <div className="space-y-6" data-testid="templates-page">
      <PageHeader
        compact
        title="Firm templates"
        subtitle="Approved starting points and precedents. Using one makes your own copy in a matter, a project or your library; the template itself never changes. Knowledge managers keep this list."
      />
      <ContainerBrowser kind="firm" id="templates" label="Firm templates" level={root.data?.my_level} />
    </div>
  );
}
