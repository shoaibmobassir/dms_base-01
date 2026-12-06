import { searchHref } from "@/lib/searchLinks";
import { Button } from "@/components/ui/button";
import { can, useMyAccess } from "@/api/access";
import { MatterNotes, downloadZip } from "@/components/matter/MatterNotes";
import { MatterDocumentBrowser } from "@/components/matter/MatterDocumentBrowser";
import { FollowButton } from "@/pages/UpdatesPage";
import { ExportMatterItem, MatterRecordBanner } from "@/components/matter/RecordStatus";
import { MatterTemplateDialog } from "@/components/matter/MatterTemplate";
import { apiFetch } from "@/api/client";
import { firmError, updateMatter, relatedSuggestions, linkMatter } from "@/api/firm";
import { useFirmWrite } from "@/components/matter/MatterEditors";
import { ProfileCard, ProfileDialog } from "@/components/profile/ProfileFields";
import { ArchiveMatterAction, ArchivedMatterBanner, PendingMatterBanner } from "@/components/matter/MatterLifecycle";
import { IfFeature } from "@/components/common/IfFeature";
import { useMatterAccessStatus } from "@/api/access";
import { ApiError } from "@/api/client";
import { LockedMatter } from "@/components/access/LockedMatter";
import { MatterAccessTab } from "@/components/access/MatterAccessTab";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient, useQuery } from "@tanstack/react-query";
import {
  setPinned,
  usePinnedMatters,
  useDeadlines,
  useDocuments,
  useMatter,
  useMatterArguments,
  useMatterRelated,
  useMatterTimeline,
} from "@/api/resources";
import type { MatterDetail } from "@/api/types";
import { DataTable } from "@/components/common/DataTable";
import { useStartConversation } from "@/components/chat/useStartConversation";
import { dueLabel, formatDate, isOverdue } from "@/lib/format";
import { ClientLink } from "@/components/common/EntityLink";
import { Action, EmptyState, Icon, MonoId, PageHeader, SectionLabel, StatusLabel, DetailSkeleton } from "@/components/common/primitives";
import { QueryState } from "@/components/common/QueryState";
import { UploadFlow, type UploadStart } from "@/components/documents/UploadFlow";
import { CreateDialog } from "@/pages/CalendarPage";
import { useConfirm } from "@/components/common/Confirm";
import { useApp } from "@/context/AppContext";
import { cn } from "@/lib/utils";
import { containerHref, useProjectList, type Level } from "@/api/workspaces";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import {
  ArgumentDialog,
  CloseMatterDialog,
  EditMatterDialog,
  DeleteMatterDialog,
  ReopenMatterDialog,
  LinkMatterDialog,
  TeamEditor,
  TimelineEntryDialog,
  useDeleteArgument,
  useDeleteTimelineEntry,
  useUnlinkMatter,
} from "@/components/matter/MatterEditors";
import type { MatterArgument, TimelineEvent } from "@/api/types";

import { useSurface } from "@/api/surface";
import { MatterReadiness } from "@/components/ops/MatterReadiness";
import { MatterDeadlines } from "@/components/ops/MatterDeadlines";
import { MatterBilling, PendingTime, PreviousWork } from "@/components/ops/MatterWork";

const TABS = ["Overview", "Documents", "Timeline", "Deadlines", "Billing", "People", "Notes", "Arguments", "Related", "Access"] as const;
type Tab = (typeof TABS)[number];

export function MatterDetailPage() {
  const { id = "" } = useParams();
  const matter = useMatter(id);

  if (matter.isError && matter.error instanceof ApiError && matter.error.status === 404) {
    return <LockedMatter matterId={id} />;
  }
  return (
    <QueryState query={matter} loading={<DetailSkeleton />}>
      {(detail) => <MatterView key={detail.matter.matter_id} detail={detail} />}
    </QueryState>
  );
}

function PinAction({ matterId }: { matterId: string }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const pinned = usePinnedMatters();
  const isPinned = (pinned.data ?? []).some((p) => p.matter_id === matterId);
  const [busy, setBusy] = useState(false);
  const toggle = async () => {
    setBusy(true);
    try {
      await setPinned(matterId, !isPinned);
      await queryClient.invalidateQueries({ queryKey: [identityKey, "pinned-matters"] });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update pin");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" onClick={busy ? undefined : () => void toggle()} data-testid="matter-pin" aria-pressed={isPinned}
      title={isPinned ? "Unpin from the sidebar" : "Pin to the sidebar"} aria-label={isPinned ? "Unpin this matter from the sidebar" : "Pin this matter to the sidebar"}
      className={cn("inline-flex min-h-9 items-center gap-1.5 rounded-md border border-border px-2.5 py-2 text-sm hover:bg-secondary", isPinned ? "bg-wine-soft text-wine" : "bg-card")}>
      <Icon name="push_pin" style={{ fontSize: 18 }} /> <span className="hidden 2xl:inline">{isPinned ? "Unpin" : "Pin"}</span>
    </button>
  );
}

function AssistantMenuItem({ matterId }: { matterId: string }) {
  const { start } = useStartConversation();
  return (
    <DropdownMenuItem onSelect={() => start(matterId)} data-testid="matter-assistant">
      <Icon name="edit_note" style={{ fontSize: 16 }} /> Draft with the Assistant
    </DropdownMenuItem>
  );
}

function MatterView({ detail }: { detail: MatterDetail }) {
  const surface = useSurface();
  const { matter: m, team } = detail;
  // The open tab lives in the URL: it survives a reload, the back button and a shared link.
  const [params, setParams] = useSearchParams();
  const status = useMatterAccessStatus(m.matter_id, true);
  const { matter_ops: ops } = useSurface();
  const myAccess = useMyAccess();
  const tabs = TABS.filter((t) =>
    (t !== "Access" || (status.data?.can_manage_access ?? status.data?.level === "manage")) && (t !== "Billing" || ops),
  );
  const asked = params.get("tab");
  const tab: Tab = tabs.find((t) => t.toLowerCase() === asked) ?? "Overview";
  const setTab = (next: Tab) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (next === "Overview") out.delete("tab");
        else out.set("tab", next.toLowerCase());
        return out;
      },
      { replace: true },
    );
  const level = detail.my_level ?? "read";
  const able = detail.abilities;
  const canEdit = able ? able.edit : level === "edit" || level === "manage";
  const mayEditContent = can(myAccess.data, "content.edit");
  const canManage = able ? able.manage : level === "manage";
  // Closing, reopening and archiving stay with the matter's managers while it is read-only.
  const canSeeBilling = level === "manage" || can(myAccess.data, "ops.firm_view");
  const canLifecycle = able ? able.lifecycle : canManage;
  const canDelete = !!able?.delete;
  const [deleting, setDeleting] = useState(false);
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [closing, setClosing] = useState(false);
  const [reopening, setReopening] = useState(false);
  const [templating, setTemplating] = useState(false);
  const [adding, setAdding] = useState(false);
  const addDocuments = () => {
    setTab("Documents");
    setAdding(true);
  };
  const lead = team.find((t) => /lead/i.test(t.role_on_matter) && t.active !== false);
  const closed = m.status === "Closed";
  const pending = m.status === "Pending";
  const archived = m.status === "Archived";

  return (
    <div className="space-y-4 sm:space-y-8">
      <PageHeader
        compact
        inline
        title={m.title}
        subtitle={m.client_name ? <ClientLink id={m.client_id} name={m.client_name} /> : undefined}
        actions={
          <>
            {canEdit && !m.filing_block && (
              <Action onClick={addDocuments} primary icon="upload" testId="matter-add-documents">
                Add documents
              </Action>
            )}
            <IfFeature feature="ask">
              {/* On a phone Ask is in the bottom bar; the header keeps one row. */}
              <Action to={searchHref(surface, { matterId: m.matter_id, matterRef: m.matter_number || m.matter_code })} primary={!canEdit} icon="manage_search" testId="matter-ask"
                className={canEdit ? "max-sm:hidden" : undefined}>
                Ask about this matter
              </Action>
            </IfFeature>
            <FollowButton type="matter" id={m.matter_id} following={!!m.following} iconOnly />
            <PinAction matterId={m.matter_id} />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button type="button" aria-label="More actions" data-testid="matter-more"
                  className="inline-flex h-9 items-center rounded-md border border-border bg-card px-2 hover:bg-secondary">
                  <Icon name="more_horiz" style={{ fontSize: 18 }} />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                <DropdownMenuItem asChild data-testid="matter-workbench">
                  <Link to={`/work/matter/${encodeURIComponent(m.matter_id)}`}>
                    <Icon name="tab" style={{ fontSize: 16 }} /> Open documents in tabs
                  </Link>
                </DropdownMenuItem>
                {canEdit && (
                  <IfFeature feature="assistant">
                    <AssistantMenuItem matterId={m.matter_id} />
                  </IfFeature>
                )}
                {(canManage || canDelete || canLifecycle) && <DropdownMenuSeparator />}
                {canManage && (
                  <DropdownMenuItem onSelect={() => setEditing(true)} data-testid="matter-edit">
                    <Icon name="edit" style={{ fontSize: 16 }} /> Edit details
                  </DropdownMenuItem>
                )}
                {canLifecycle && (
                  <ExportMatterItem matterId={m.matter_id}>
                    {(run, exporting) => (
                      <>
                        <DropdownMenuItem onSelect={() => run()} disabled={exporting} data-testid="matter-export">
                          <Icon name="folder_zip" style={{ fontSize: 16 }} /> Export the client file
                        </DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => run(true)} disabled={exporting} data-testid="matter-export-all-versions">
                          <Icon name="verified" style={{ fontSize: 16 }} />
                          <span>Export every version, with a signed manifest
                            <span className="block text-xs font-normal text-muted-foreground">For hand-over or a dispute: proves what each version said</span></span>
                        </DropdownMenuItem>
                      </>
                    )}
                  </ExportMatterItem>
                )}
                {canManage && !closed && !archived && (
                  <DropdownMenuItem onSelect={() => setTemplating(true)} data-testid="matter-template">
                    <Icon name="create_new_folder" style={{ fontSize: 16 }} /> Folders from a template
                  </DropdownMenuItem>
                )}
                {canManage && !closed && !pending && !archived && (
                  <DropdownMenuItem onSelect={() => setClosing(true)} data-testid="matter-close">
                    <Icon name="task_alt" style={{ fontSize: 16 }} /> Close matter
                  </DropdownMenuItem>
                )}
                {canDelete && (
                  <DropdownMenuItem onSelect={() => setDeleting(true)} className="text-destructive" data-testid="matter-delete">
                    <Icon name="delete" style={{ fontSize: 16 }} /> Delete matter
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      >
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 sm:mt-4 sm:gap-4">
          {m.matter_number && <MonoId className="text-sm" data-testid="matter-number">No. {m.matter_number}</MonoId>}
          {m.matter_code && m.matter_code !== m.matter_number && (
            <MonoId className="hidden text-sm sm:inline" data-testid="matter-reference">{m.matter_number ? `Ref ${m.matter_code}` : m.matter_code}</MonoId>
          )}
          <StatusLabel status={m.status || "Open"} />
          {m.restricted && (
            m.access_mode === "restricted" ? (
              <span className="inline-flex items-center gap-1 text-sm text-muted-foreground" title="Only the people named on its Access tab can open it; even the matter's team needs to be named" data-testid="matter-team-only">
                <Icon name="shield_lock" style={{ fontSize: 14 }} aria-hidden /> Named people only
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-sm text-muted-foreground" title="Only people on the matter, or given access to it, can open it" data-testid="matter-team-only">
                <Icon name="lock" style={{ fontSize: 14 }} aria-hidden /> Team only
              </span>
            )
          )}
          <span className="hidden text-sm text-muted-foreground sm:inline">
            {[m.practice_area, m.court || m.jurisdiction].filter(Boolean).join(" · ")}
          </span>
        </div>
        {ops && canEdit && m.status === "Open" && <Action to={`/time?new=1&matter=${encodeURIComponent(m.matter_id)}`} icon="schedule">Record time</Action>}
        {!canEdit && !closed && !archived && (
          // One small badge, its reason on hover or focus, not a sentence on every visit (plan 29 W8).
          <span tabIndex={0} data-testid="matter-access-line"
            title={mayEditContent
              ? `You can read this matter. To add or change documents, ask ${lead ? lead.name : "the matter's lead"} to add you to the team.`
              : "You can read this matter. Your roles allow reading only, anywhere in the firm."}
            className="mt-2 inline-flex w-fit items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground sm:mt-3">
            <Icon name="visibility" style={{ fontSize: 13 }} aria-hidden /> Read only
            <span className="sr-only">
              {mayEditContent ? `: ask ${lead ? lead.name : "the matter's lead"} to add you to the team to add or change documents.` : ": your roles allow reading only."}
            </span>
          </span>
        )}
      </PageHeader>

      {closed && (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-border bg-secondary/50 px-4 py-3 text-sm" data-testid="matter-closed-banner">
          <Icon name="task_alt" className="text-muted-foreground" />
          <span className="min-w-0 flex-1">
            Closed{m.closed_date ? ` on ${formatDate(m.closed_date)}` : ""}.{m.outcome ? ` Outcome: ${m.outcome.trim().replace(/[.]?$/, ".")}` : ""}
            {able?.read_only && <span data-testid="matter-read-only"> It is read-only until it is reopened.</span>}
          </span>
          {canLifecycle && (
            <Action onClick={() => setReopening(true)} icon="undo" testId="matter-reopen">
              Reopen
            </Action>
          )}
          {canLifecycle && <ArchiveMatterAction detail={detail} />}
        </div>
      )}
      <MatterRecordBanner record={m.record} />
      {pending && <PendingMatterBanner detail={detail} canManage={canManage} />}
      {archived && <ArchivedMatterBanner detail={detail} canManage={canLifecycle} />}

      <div className="sticky top-0 z-10 -mx-6 border-b border-border bg-background px-6 lg:-mx-10 lg:px-10">
        {/* On a narrow screen the row scrolls; the fading edge says there is more. */}
        <div className="flex gap-1 overflow-x-auto [mask-image:linear-gradient(to_right,black_85%,transparent)] md:[mask-image:none]" role="tablist" aria-label="Parts of this matter"
          onKeyDown={(e) => {
            // One Tab stop for the strip; arrows, Home and End move between the parts.
            const i = tabs.indexOf(tab);
            const to = e.key === "ArrowRight" ? (i + 1) % tabs.length : e.key === "ArrowLeft" ? (i - 1 + tabs.length) % tabs.length
              : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : -1;
            if (to < 0) return;
            e.preventDefault();
            setTab(tabs[to]);
            requestAnimationFrame(() => document.getElementById(`matter-tab-${tabs[to].toLowerCase()}`)?.focus());
          }}>
          {tabs.map((t) => (
            <button
              key={t}
              id={`matter-tab-${t.toLowerCase()}`}
              type="button"
              role="tab"
              aria-selected={tab === t}
              aria-controls="matter-tabpanel"
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
              data-testid={`matter-tab-${t.toLowerCase()}`}
              className={cn(
                "relative whitespace-nowrap px-3 py-3 text-sm font-medium transition-colors",
                tab === t ? "text-wine" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t}
              {tab === t && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-wine" />}
            </button>
          ))}
        </div>
      </div>

      <div className="animate-fade" role="tabpanel" id="matter-tabpanel" aria-labelledby={`matter-tab-${tab.toLowerCase()}`}>
        {tab === "Overview" && <Overview detail={detail} onTab={setTab} ops={ops} canTransfer={canEdit && m.status === "Open"} canManage={canManage} />}
        {tab === "Billing" && <MatterBilling key={m.matter_id} matter={m} canSeeMoney={canSeeBilling} canEdit={canEdit && !closed && !archived} />}
        {tab === "Documents" && m.filing_block && canEdit && !pending && (
          <p className="mb-3 rounded-md border border-border bg-secondary/50 px-3 py-2 text-sm text-muted-foreground" data-testid="matter-filing-block">{m.filing_block}</p>
        )}
        {tab === "Documents" && <DocumentsTab matter={m} level={m.filing_block ? "read" : canManage ? "manage" : canEdit ? "edit" : "read"} adding={adding} setAdding={setAdding} />}
        {tab === "Timeline" && <TimelineTab matterId={m.matter_id} canEdit={canEdit} />}
        {tab === "Deadlines" && <div className="space-y-4">
          {ops && <MatterDeadlines id={m.matter_id} canEdit={canEdit && !closed && !archived} />}
          <DeadlinesTab matterId={m.matter_id} canEdit={canEdit} />
        </div>}
        {tab === "People" && <TeamEditor matterId={m.matter_id} team={team} canManage={canManage} />}
        {tab === "Arguments" && <ArgumentsTab matterId={m.matter_id} canEdit={canEdit} />}
        {tab === "Notes" && <MatterNotes matterId={m.matter_id} canEdit={canEdit} />}
        {tab === "Related" && <RelatedTab matterId={m.matter_id} canEdit={canManage} />}
        {tab === "Access" && <MatterAccessTab matterId={m.matter_id} />}
      </div>
      {editing && <EditMatterDialog detail={detail} open onClose={() => setEditing(false)} />}
      {templating && <MatterTemplateDialog matterId={m.matter_id} matterType={m.matter_type} open onClose={() => setTemplating(false)} />}
      {closing && <CloseMatterDialog detail={detail} open onClose={() => setClosing(false)} />}
      {reopening && <ReopenMatterDialog detail={detail} open onClose={() => setReopening(false)} />}
      {deleting && <DeleteMatterDialog detail={detail} open onClose={() => setDeleting(false)} onDeleted={() => navigate("/matters", { replace: true })} />}
    </div>
  );
}

/** The matter's profile fields (case number, bench, opposing counsel, the firm's own fields…), with an edit dialog. */
function MatterDetailsCard({ detail, canManage }: { detail: MatterDetail; canManage: boolean }) {
  const m = detail.matter;
  const [editing, setEditing] = useState(false);
  const { run } = useFirmWrite(m.matter_id);
  const sections = detail.profile_sections ?? [];
  if (!sections.length) return null;
  return (
    <>
      <ProfileCard sections={sections} canEdit={canManage && m.status !== "Archived"} onEdit={() => setEditing(true)} testId="matter-details" />
      {editing && (
        <ProfileDialog open onClose={() => setEditing(false)} title="Matter details" sections={sections} applies={m.matter_type}
          onSave={async (changes) => {
            let problem: string | null = null;
            try {
              await updateMatter(m.matter_id, { profile: changes }, m.row_version);
              await run(async () => undefined, "Details saved");
            } catch (err) {
              problem = firmError(err);
            }
            return problem;
          }} />
      )}
    </>
  );
}

function Overview({ detail, onTab, ops, canTransfer, canManage: manages }: {
  detail: MatterDetail; onTab: (t: Tab) => void; ops: boolean; canTransfer: boolean; canManage: boolean
}) {
  const { matter: m, team } = detail;
  // People whose time on the matter has ended are not its team; the People tab lists them as former members.
  const current = team.filter((t) => t.active !== false);
  const former = team.length - current.length;
  const canManage = detail.my_level === "manage";
  const docs = useDocuments({ matter_id: m.matter_id, limit: 1 });
  const upcoming = useDeadlines({ status: "open", matter_id: m.matter_id });
  const openDeadlines = upcoming.data ?? [];
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <div className="flex flex-wrap gap-x-8 gap-y-2 text-sm" data-testid="matter-glance">
          <button type="button" onClick={() => onTab("Documents")} className="hover:text-wine">
            <span className="font-display text-2xl text-ink">{docs.data?.total ?? "·"}</span>{" "}
            <span className="text-muted-foreground">{docs.data?.total === 1 ? "document" : "documents"}</span>
          </button>
          <button type="button" onClick={() => onTab("Deadlines")} className="hover:text-wine">
            <span className="font-display text-2xl text-ink">{upcoming.data ? openDeadlines.length : "·"}</span>{" "}
            <span className="text-muted-foreground">
              open {openDeadlines.length === 1 ? "deadline" : "deadlines"}
              {openDeadlines.some((d) => isOverdue(d.due)) && <span className="text-destructive"> ({openDeadlines.filter((d) => isOverdue(d.due)).length} missed)</span>}
            </span>
          </button>
        </div>

        {ops && <PreviousWork matter={m} />}
        {ops && canTransfer && <PendingTime matterId={m.matter_id} canManage={manages} />}
        {openDeadlines.length > 0 && (
          <section data-testid="matter-coming-up">
            <SectionLabel right={<button type="button" onClick={() => onTab("Deadlines")} className="text-xs font-semibold text-wine hover:underline">All deadlines</button>}>
              Deadlines
            </SectionLabel>
            <ul className="divide-y divide-border border-y border-border">
              {[...openDeadlines.filter((d) => isOverdue(d.due)), ...openDeadlines.filter((d) => !isOverdue(d.due))].slice(0, 4).map((d) => {
                const missed = isOverdue(d.due);
                return (
                  <li key={d.id} className="flex items-baseline justify-between gap-4 py-2.5 text-sm">
                    <span className="flex min-w-0 items-center gap-1.5">
                      {missed && <Icon name="error" className="shrink-0 text-destructive" style={{ fontSize: 16 }} aria-label="Missed" />}
                      <span className="truncate">{d.title}</span>
                    </span>
                    <span className="flex shrink-0 flex-col items-end tabular-nums text-muted-foreground sm:flex-row sm:gap-1">
                      <span>{formatDate(d.due)}</span>
                      <span className={missed ? "font-medium text-destructive" : "text-muted-foreground"}>{missed ? `missed, ${dueLabel(d.due)}` : dueLabel(d.due)}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <MatterDetailsCard detail={detail} canManage={canManage} />

        <section>
          <SectionLabel>Facts</SectionLabel>
          {m.facts.length === 0 ? (
            <p className="text-sm text-muted-foreground">No facts recorded for this matter.</p>
          ) : (
            <ul className="max-w-prose space-y-3 text-[15px] leading-relaxed text-foreground">
              {m.facts.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          )}
        </section>

        {m.legal_issues.length > 0 && (
          <section>
            <SectionLabel>Legal issues</SectionLabel>
            <div className="flex flex-wrap gap-1.5">
              {m.legal_issues.map((k) => (
                <span key={k} className="rounded-full bg-secondary px-2.5 py-0.5 text-xs">
                  {k}
                </span>
              ))}
            </div>
          </section>
        )}
      </div>

      <div className="space-y-5">
        {ops && <MatterReadiness matterId={m.matter_id} />}
        <section>
          <SectionLabel>Parties</SectionLabel>
          <dl className="divide-y divide-border border-y border-border text-sm">
            <Field label="Client">{m.client_name}</Field>
            <Field label="Opposing party">{m.opposing_party}</Field>
            <Field label="Forum">{m.court}</Field>
            <Field label="Jurisdiction">{m.jurisdiction}</Field>
            <Field label="Opened">{formatDate(m.opened_date, "")}</Field>
            {m.closed_date && <Field label="Closed">{formatDate(m.closed_date)}</Field>}
            {m.outcome && <Field label="Outcome">{m.outcome}</Field>}
          </dl>
        </section>
        <section>
          <SectionLabel right={<button type="button" onClick={() => onTab("People")} className="text-xs font-semibold text-wine hover:underline">{canManage ? "Manage" : "All people"}</button>}>
            Team
          </SectionLabel>
          <div className="divide-y divide-border border-y border-border">
            {current.length === 0 && <p className="py-3 text-sm text-muted-foreground">No team recorded.</p>}
            {[...current]
              .sort((a, b) => Number(b.role_on_matter?.toLowerCase() === "lead") - Number(a.role_on_matter?.toLowerCase() === "lead"))
              .map((tm) => (
                <div key={tm.member_id} className="py-2.5 text-sm" data-testid="matter-team-member">
                  <Link to={`/people/${tm.member_id}`} className="font-medium hover:text-wine">
                    {tm.name}
                  </Link>
                  {tm.role_on_matter?.toLowerCase() === "lead" && (
                    <span className="ml-1.5 rounded bg-wine px-1 py-px align-middle text-xs font-semibold text-primary-foreground">Lead</span>
                  )}
                  <div className="text-xs text-muted-foreground">{[tm.role, tm.office].filter(Boolean).join(" · ")}</div>
                </div>
              ))}
          </div>
          {former > 0 && (
            <button type="button" onClick={() => onTab("People")} className="mt-1.5 text-xs text-muted-foreground hover:text-wine hover:underline">
              {former === 1 ? "1 former member" : `${former} former members`}
            </button>
          )}
        </section>
        <IfFeature feature="projects">
          <MatterProjects matterId={m.matter_id} />
        </IfFeature>
      </div>
    </div>
  );
}

/** Projects linked to this matter that the reader is in (a project's people may differ from the matter's team). */
function MatterProjects({ matterId }: { matterId: string }) {
  const projects = useProjectList({ matterId });
  const items = projects.data?.items ?? [];
  return (
    <section data-testid="matter-projects">
      <SectionLabel right={<Link to="/projects?new=1" className="text-xs font-semibold text-wine hover:underline">New project</Link>}>
        Projects
      </SectionLabel>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No projects of yours are linked to this matter.</p>
      ) : (
        <ul className="divide-y divide-border border-y border-border">
          {items.map((p) => (
            <li key={p.project_id} className="py-2.5 text-sm">
              <Link to={containerHref("project", p.project_id)} className="flex items-center gap-2 font-medium hover:text-wine">
                <Icon name="folder_special" className="shrink-0 text-muted-foreground" style={{ fontSize: 16 }} />
                <span className="truncate">{p.title}</span>
              </Link>
              <div className="pl-6 text-xs text-muted-foreground">{p.document_count} {p.document_count === 1 ? "document" : "documents"} · {p.member_count} {p.member_count === 1 ? "person" : "people"}</div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-3 py-2.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="col-span-2">{children || "—"}</dd>
    </div>
  );
}

function DocumentsTab({ matter, level, adding, setAdding }: {
  matter: MatterDetail["matter"]; level: Level; adding: boolean; setAdding: (v: boolean) => void;
}) {
  const canEdit = level !== "read";
  const { toast } = useApp();
  // The folder open when Add documents was chosen (from the list, or the folder in the address): the files go there.
  const [folder, setFolder] = useState<string | null>(null);
  const [how, setHow] = useState<{ start?: UploadStart; files?: File[] }>({});
  const openFolder = new URLSearchParams(useLocation().search).get("folder");
  return (
    <div className="space-y-4">
      {adding && (
        <UploadFlow
          matter={{ matter_id: matter.matter_id, matter_code: matter.matter_code, title: matter.title }}
          folder={folder ?? openFolder}
          start={how.start}
          initialFiles={how.files}
          onClose={() => { setAdding(false); setFolder(null); setHow({}); }}
        />
      )}
      <MatterDocumentBrowser
        matterId={matter.matter_id}
        title={matter.title}
        level={level}
        onAdd={canEdit ? (f, h) => { setFolder(f); setHow(h ?? {}); setAdding(true); } : undefined}
        extra={
          <button type="button" className="inline-flex items-center gap-1 font-medium text-wine hover:underline" data-testid="matter-documents-zip"
            onClick={() => { toast("Putting the zip together…"); void downloadZip(matter.matter_id).catch((err) => toast(firmError(err))); }}>
            <Icon name="folder_zip" style={{ fontSize: 15 }} /> Download all as a zip
          </button>
        }
      />
    </div>
  );
}

function TimelineTab({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const timeline = useMatterTimeline(matterId);
  const [dialog, setDialog] = useState<{ entry?: TimelineEvent } | null>(null);
  const removeEntry = useDeleteTimelineEntry(matterId);
  const confirm = useConfirm();
  const remove = async (eventId: string) => {
    if (await confirm({ title: "Remove this timeline entry?", description: "It is removed for everyone on the matter.", confirmLabel: "Remove entry" })) await removeEntry(eventId);
  };
  return (
    <div className="space-y-4">
      {canEdit && (
        <Action onClick={() => setDialog({})} icon="add" testId="timeline-add">
          Add to the timeline
        </Action>
      )}
      <QueryState query={timeline} isEmpty={(t) => t.length === 0} empty={<EmptyState icon="timeline" title="Nothing on the timeline yet" />}>
        {(events) => (
          <ol className="relative space-y-6 border-l border-border pl-6" data-testid="matter-timeline">
            {events.map((e) => (
              <li key={e.event_id ?? `${e.doc_id}-${e.date}`} className="group relative" data-testid={e.source === "entry" ? "timeline-entry" : undefined}>
                <span className={cn("absolute -left-[27px] top-1 h-3 w-3 rounded-full border-2 bg-background",
                  e.source === "entry" ? "border-warning/60" : "border-wine")} />
                <div className="text-xs font-semibold text-wine">{e.date ? formatDate(e.date) : "Undated"}</div>
                {e.doc_id ? (
                  <Link to={`/documents/${e.doc_id}`} className="mt-0.5 block text-base text-foreground hover:text-wine">{e.event}</Link>
                ) : (
                  <div className="mt-0.5 text-base text-foreground">{e.event}</div>
                )}
                {e.detail && <p className="mt-0.5 text-sm text-muted-foreground">{e.detail}</p>}
                <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                  {[e.doc_type, e.author].filter(Boolean).join(" · ")}
                  {canEdit && e.source === "entry" && e.event_id && (
                    <span className="opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100">
                      <button type="button" className="underline" onClick={() => setDialog({ entry: e })}>Edit</button>{" "}
                      <button type="button" className="underline" onClick={() => void remove(e.event_id!)}>Delete</button>
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
      </QueryState>
      {dialog && <TimelineEntryDialog matterId={matterId} entry={dialog.entry} open onClose={() => setDialog(null)} />}
    </div>
  );
}

function DeadlinesTab({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const deadlines = useDeadlines({ status: "all", matter_id: matterId });
  const [adding, setAdding] = useState(false);
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const [busyId, setBusyId] = useState<string | null>(null);
  const setStatus = async (d: { id: string; title: string }, status: "open" | "done") => {
    setBusyId(d.id);
    try {
      await apiFetch(`/api/calendar/deadlines/${encodeURIComponent(d.id)}`, { method: "PATCH", body: JSON.stringify({ status }) });
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("deadlines") || q.queryKey.includes("calendar") || q.queryKey.includes("my-work") });
      toast(status === "done" ? `“${d.title}” marked done` : `“${d.title}” reopened`,
        status === "done" ? { action: { label: "Undo", onClick: () => void setStatus(d, "open") } } : undefined);
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusyId(null);
    }
  };
  return (
    <div className="space-y-4">
      {canEdit && (
        <Action onClick={() => setAdding(true)} icon="gavel" testId="matter-add-deadline">
          Add court date
        </Action>
      )}
      {adding && <CreateDialog kind="deadline" defaultMatter={matterId} onClose={() => setAdding(false)} />}
    <QueryState query={deadlines} isEmpty={(d) => d.length === 0} empty={<EmptyState icon="event" title="No deadlines on this matter" description={canEdit ? "Add the court dates and filing deadlines the team must keep." : undefined} />}>
      {(rows) => (
        <DataTable
          testId="matter-deadlines"
          rows={rows}
          getRowKey={(d) => d.id}
          columns={[
            { key: "due", header: "Due", render: (d) => {
              const missed = d.status !== "done" && isOverdue(d.due);
              return (
                <div>
                  <div className="whitespace-nowrap tabular-nums">{formatDate(d.due)}</div>
                  <div className={missed ? "text-xs font-medium text-destructive" : "text-xs text-muted-foreground"}>{missed ? `missed, ${dueLabel(d.due)}` : dueLabel(d.due)}</div>
                </div>
              );
            } },
            { key: "title", header: "Deadline", render: (d) => d.title },
            { key: "owner", secondary: true, header: "Owner", render: (d) => d.owner_name || "—" },
            { key: "status", header: "Status", align: "right", render: (d) => {
              const missed = d.status !== "done" && isOverdue(d.due);
              return (
                <span className="inline-flex items-center justify-end gap-3">
                  {missed ? (
                    <span className="inline-flex items-center gap-1 text-destructive"><Icon name="error" style={{ fontSize: 15 }} aria-hidden /> Open</span>
                  ) : (
                    <StatusLabel status={d.status === "done" ? "Done" : "Open"} />
                  )}
                  {canEdit && (
                    <button type="button" disabled={busyId === d.id} data-testid={d.status === "done" ? "deadline-reopen" : "deadline-done"}
                      onClick={(e) => { e.stopPropagation(); void setStatus(d, d.status === "done" ? "open" : "done"); }}
                      className="rounded px-2 py-1 text-xs font-medium text-wine hover:bg-secondary disabled:opacity-50">
                      {d.status === "done" ? "Reopen" : "Mark done"}
                    </button>
                  )}
                </span>
              );
            } },
          ]}
        />
      )}
    </QueryState>
    </div>
  );
}

function ArgumentsTab({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const args = useMatterArguments(matterId);
  const [dialog, setDialog] = useState<{ arg?: MatterArgument } | null>(null);
  const removeArgument = useDeleteArgument(matterId);
  const confirm = useConfirm();
  const remove = async (argumentId: string) => {
    if (await confirm({ title: "Delete this argument?", description: "It is removed from the matter and from the firm's argument bank.", confirmLabel: "Delete argument" })) await removeArgument(argumentId);
  };
  return (
    <div className="space-y-4">
      {canEdit && (
        <Action onClick={() => setDialog({})} icon="add" testId="argument-add">
          Record an argument
        </Action>
      )}
      <QueryState query={args} isEmpty={(a) => a.length === 0} empty={<EmptyState icon="balance" title="No arguments recorded" />}>
        {(rows) => (
          <div className="space-y-px" data-testid="matter-arguments">
            {rows.map((a) => (
              <div key={a.argument_id} className="group border-b border-border py-4">
                <div className="text-base text-foreground">{a.issue}</div>
                {a.position && <div className="mt-0.5 text-xs text-wine">Position: {a.position}</div>}
                <p className="mt-1 text-sm text-muted-foreground">{a.argument}</p>
                {a.outcome && <p className="mt-1 text-xs text-muted-foreground">Outcome: {a.outcome}</p>}
                {canEdit && (
                  <div className="mt-1 text-xs text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100">
                    <button type="button" className="underline" onClick={() => setDialog({ arg: a })}>Edit</button>{" "}
                    <button type="button" className="underline" onClick={() => void remove(a.argument_id)}>Delete</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </QueryState>
      {dialog && <ArgumentDialog matterId={matterId} arg={dialog.arg} open onClose={() => setDialog(null)} />}
    </div>
  );
}

/** Related matters. canEdit here means "manages this matter": only its managers link and unlink (plan 29 Q3). */
function RelatedTab({ matterId, canEdit }: { matterId: string; canEdit: boolean }) {
  const navigate = useNavigate();
  const related = useMatterRelated(matterId);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const suggestions = useQuery({ queryKey: [identityKey, "matter", matterId, "related-suggestions"], queryFn: () => relatedSuggestions(matterId), enabled: canEdit });
  const link = async (other: { matter_id: string; title: string }) => {
    try {
      await linkMatter(matterId, other.matter_id, "related", "");
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes(matterId) });
      toast(`Linked to ${other.title}`);
    } catch (err) {
      toast(firmError(err));
    }
  };
  const [linking, setLinking] = useState(false);
  const unlinkMatter = useUnlinkMatter(matterId);
  const confirm = useConfirm();
  const unlink = async (otherId: string) => {
    if (await confirm({ title: "Remove this link?", description: "The two matters stay as they are; only the link between them is removed.", confirmLabel: "Remove link" })) await unlinkMatter(otherId);
  };
  return (
    <div className="space-y-4">
      {canEdit && (
        <Action onClick={() => setLinking(true)} icon="add_link" testId="related-add">
          Link a matter
        </Action>
      )}
      {canEdit && (suggestions.data?.length ?? 0) > 0 && (
        <section className="rounded-lg border border-border bg-card p-3" data-testid="related-suggestions">
          <h2 className="text-sm font-semibold">Matters that may belong with this one</h2>
          <p className="mb-2 text-xs text-muted-foreground">Among the matters you can open: same client, same other side or a similar title. A link is shown only to people who can open both.</p>
          <ul className="divide-y divide-border">
            {suggestions.data!.map((r) => (
              <li key={r.matter_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="min-w-0">
                  <Link to={`/matters/${encodeURIComponent(r.matter_id)}`} className="block text-sm hover:text-wine hover:underline">{r.title}</Link>
                  <span className="block text-xs text-muted-foreground">{[r.matter_number, r.client_name, r.why].filter(Boolean).join(" · ")}</span>
                </span>
                <Button size="sm" variant="outline" onClick={() => void link(r)} data-testid="related-suggestion-link">Link</Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <QueryState query={related} isEmpty={(r) => r.length === 0} empty={<EmptyState icon="join_inner" title="No related matters yet"
        description="Link a matter that belongs with this one, for example an appeal and the case below, or two sides of one deal." />}>
        {(rows) => (
          <DataTable
            testId="matter-related"
            rows={rows}
            getRowKey={(r) => r.matter_id}
            onRowClick={(r) => navigate(`/matters/${r.matter_id}`)}
            columns={[
              {
                key: "matter",
                header: "Matter",
                render: (r) => (
                  <div>
                    <div className="font-mono-id text-xs text-muted-foreground">{r.matter_number || r.matter_code}</div>
                    <div>{r.title}</div>
                  </div>
                ),
              },
              {
                key: "why",
                header: "Relation",
                render: (r) => (
                  <span className="text-sm text-muted-foreground">
                    {(r.relation ?? "").replace(/_/g, " ")}
                    {r.manual && <span className="ml-1 rounded bg-secondary px-1 text-xs">linked</span>}
                    {r.note && <span className="block text-xs">{r.note}</span>}
                  </span>
                ),
              },
              { key: "client", header: "Client", render: (r) => r.client_name || "—" },
              {
                key: "status",
                header: "Status",
                align: "right",
                render: (r) => (
                  <span className="inline-flex items-center gap-2">
                    <StatusLabel status={r.status || "Open"} />
                    {canEdit && r.manual && (
                      <button type="button" aria-label="Remove link" className="rounded p-0.5 hover:bg-secondary"
                        onClick={(ev) => { ev.stopPropagation(); void unlink(r.matter_id); }}>
                        <Icon name="link_off" style={{ fontSize: 16 }} />
                      </button>
                    )}
                  </span>
                ),
              },
            ]}
          />
        )}
      </QueryState>
      {linking && <LinkMatterDialog matterId={matterId} open onClose={() => setLinking(false)} />}
    </div>
  );
}
