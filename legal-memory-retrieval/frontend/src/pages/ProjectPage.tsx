import { useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import { archiveProject, deleteProject, useProject, useWorkspaceItems, workspaceHref, type ProjectDetail } from "@/api/workspaces";
import { ContainerBrowser } from "@/components/browser/ContainerBrowser";
import { useConfirm } from "@/components/common/Confirm";
import { DetailSkeleton, EmptyState, Icon, PageHeader } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { EditProjectDialog, ProjectMembersDialog } from "@/components/workbench/ProjectDialogs";
import { useApp } from "@/context/AppContext";
import { usePageTitle } from "@/lib/use-page-title";
import { cn } from "@/lib/utils";

/**
 * A project: what it is for, who is in it, the matter it relates to, and its documents in the same browser as a
 * matter. The tabbed workbench is one click away ("Open in tabs") for side-by-side work.
 */
export function ProjectPage() {
  const { id = "" } = useParams();
  const project = useProject(id);
  usePageTitle(project.data?.title ?? "Project");
  if (project.isError) {
    return (
      <div className="py-16">
        <EmptyState icon="folder_off" title="Project not found" description="It does not exist, or you are not one of its people."
          action={<Button asChild variant="outline"><Link to="/projects">Your projects</Link></Button>} />
      </div>
    );
  }
  if (!project.data) return <DetailSkeleton />;
  return <ProjectView project={project.data} />;
}

function ProjectView({ project: p }: { project: ProjectDetail }) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const { toast } = useApp();
  const [people, setPeople] = useState(false);
  const [editing, setEditing] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const archived = !!p.archived_at;
  const manage = p.my_level === "manage";
  const contents = useWorkspaceItems("project", p.project_id, { folder: "", recursive: true });
  const empty = !!contents.data && contents.data.total === 0 && contents.data.folders.length === 0;
  const owner = p.members.find((m) => m.role === "owner" && m.principal_type === "member");
  const refresh = () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes(p.project_id) || q.queryKey.includes("projects") });

  const archive = async () => {
    if (!archived && !(await confirm({ title: "Archive this project?", description: "It becomes read-only and moves to Archived. Owners can restore it.", confirmLabel: "Archive project" }))) return;
    try {
      await archiveProject(p.project_id, !archived);
      await refresh();
      toast(archived ? "Project restored" : "Project archived");
    } catch (err) {
      toast(firmError(err));
    }
  };
  const remove = async () => {
    const ok = await confirm({ title: `Delete “${p.title}”?`, description: "The project and its people are removed. This cannot be undone.", confirmLabel: "Delete project", destructive: true });
    if (!ok) return;
    try {
      await deleteProject(p.project_id);
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("projects") });
      toast("Project deleted");
      setDeleted(true);
    } catch (err) {
      toast(firmError(err));
    }
  };
  if (deleted) return <Navigate to="/projects" replace />;

  const level = archived ? "read" : p.my_level;
  return (
    <div className="space-y-6" data-testid="project-page">
      <PageHeader
        compact
        title={<span data-testid="project-title-heading">{p.title}</span>}
        subtitle={p.description || undefined}
        actions={
          <>
            <Button variant="outline" onClick={() => setPeople(true)} data-testid="project-people">
              <People members={p.members} />
              {manage && !archived ? "Share" : "People"}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon" aria-label="More project actions" data-testid="project-more">
                  <Icon name="more_horiz" style={{ fontSize: 18 }} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                <DropdownMenuItem asChild>
                  <Link to={workspaceHref("project", p.project_id)} data-testid="project-open-tabs">
                    <Icon name="tab" style={{ fontSize: 16 }} /> Open documents in tabs
                  </Link>
                </DropdownMenuItem>
                {manage && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => setEditing(true)} data-testid="project-edit">
                      <Icon name="edit" style={{ fontSize: 16 }} /> Edit details
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => void archive()} data-testid="project-archive">
                      <Icon name={archived ? "unarchive" : "archive"} style={{ fontSize: 16 }} /> {archived ? "Restore project" : "Archive project"}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => void remove()} disabled={!empty} className={cn(empty && "text-destructive")} data-testid="project-delete">
                      <Icon name="delete" style={{ fontSize: 16 }} />
                      <span className="flex flex-col">
                        Delete project
                        {!empty && <span className="text-xs text-muted-foreground">Empty it first: move, file or remove its documents</span>}
                      </span>
                    </DropdownMenuItem>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      >
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted-foreground">
          {p.matter && (
            <Link to={`/matters/${encodeURIComponent(p.matter.matter_id)}`} className="inline-flex min-w-0 items-center gap-1.5 rounded-full bg-wine-soft px-2.5 py-0.5 text-wine hover:underline"
              data-testid="project-matter">
              <Icon name="gavel" style={{ fontSize: 14 }} /> <span className="truncate">{p.matter.title}</span>
            </Link>
          )}
          <span>{owner?.name ? (p.my_role === "owner" ? "You own this project" : `Owner ${owner.name}`) : null}</span>
          {archived && <span className="rounded-full bg-warning-soft px-2.5 py-0.5 text-warning-ink" data-testid="project-archived">Archived · read only</span>}
        </div>
        {!archived && p.my_level === "read" && (
          <p className="mt-3 flex items-center gap-2 text-sm text-muted-foreground" data-testid="project-access-line">
            <Icon name="visibility" style={{ fontSize: 16 }} />
            You can read this project. To add documents, ask {owner?.name ?? "its owner"} to make you an editor.
          </p>
        )}
      </PageHeader>

      <ContainerBrowser kind="project" id={p.project_id} label={p.title} level={level} />

      <ProjectMembersDialog project={p} open={people} onOpenChange={setPeople} />
      {editing && <EditProjectDialog project={p} open={editing} onOpenChange={setEditing} />}
    </div>
  );
}

/** Up to three people's initials, overlapping, then "+n". */
function People({ members }: { members: ProjectDetail["members"] }) {
  const shown = members.slice(0, 3);
  return (
    <span className="mr-1 flex items-center" aria-hidden>
      {shown.map((m, i) => (
        <span key={`${m.principal_type}:${m.principal_id}`}
          className={cn("flex h-7 w-7 items-center justify-center rounded-full border-2 border-card bg-wine-soft text-xs font-semibold text-wine", i > 0 && "-ml-2")}>
          {m.principal_type === "team" ? <Icon name="group" style={{ fontSize: 13 }} /> : initials(m.name ?? m.principal_id)}
        </span>
      ))}
      {members.length > 3 && <span className="ml-1 text-xs text-muted-foreground">+{members.length - 3}</span>}
    </span>
  );
}

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("");
