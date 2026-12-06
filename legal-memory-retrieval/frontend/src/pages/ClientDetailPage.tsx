import { searchHref } from "@/lib/searchLinks";
import { ClientContacts, ClientGroup, MergeClientDialog, MergedBanner } from "@/components/clients/ClientExtras";
import { ProfileCard, ProfileDialog } from "@/components/profile/ProfileFields";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { can, useMyAccess } from "@/api/access";
import { deleteClientNote, firmError, updateClient } from "@/api/firm";
import { AddNoteDialog, EditClientDialog } from "@/components/clients/ClientEditors";
import { useConfirm } from "@/components/common/Confirm";
import { NewMatterDialog } from "@/components/matter/MatterEditors";
import { useApp } from "@/context/AppContext";
import { useQueryClient } from "@tanstack/react-query";
import { useClient } from "@/api/resources";
import { useSurface } from "@/api/surface";
import { ClientInvoices } from "@/components/ops/ClientInvoices";
import type { ClientNote } from "@/api/types";
import { DataTable } from "@/components/common/DataTable";
import { Action, EmptyState, MonoId, PageHeader, SectionLabel, StatusLabel, DetailSkeleton } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";
import { QueryState } from "@/components/common/QueryState";

const NOTE_GROUPS: { kind: ClientNote["kind"]; label: string }[] = [
  { kind: "prefers", label: "Prefers" },
  { kind: "avoid", label: "Avoid" },
  { kind: "terms", label: "Commercial terms" },
];

export function ClientDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const client = useClient(id);
  const surface = useSurface();
  const access = useMyAccess();
  const mayEdit = can(access.data, "clients.create");
  const [editing, setEditing] = useState(false);
  const [noting, setNoting] = useState(false);
  const [details, setDetails] = useState(false);
  const [newMatter, setNewMatter] = useState(false);
  const [merging, setMerging] = useState(false);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const removeNote = async (noteId: string) => {
    if (!(await confirm({ title: "Remove this note?", confirmLabel: "Remove note" }))) return;
    try {
      await deleteClientNote(id, noteId);
      await queryClient.invalidateQueries({ queryKey: [identityKey, "client", id] });
    } catch (err) {
      toast(firmError(err));
    }
  };

  return (
    <QueryState query={client} loading={<DetailSkeleton />}>
      {(c) => (
        <div className="space-y-6">
          <PageHeader
            compact
            title={c.name}
            subtitle={`${c.matters.length} matter${c.matters.length === 1 ? "" : "s"} you can open${c.matters.some((m) => (m.status ?? "Open") === "Open") ? `, ${c.matters.filter((m) => (m.status ?? "Open") === "Open").length} open` : ""}`}
            actions={
              <>
                <Action to={searchHref(surface, { client: c.name })} primary icon="manage_search">
                  Ask about this client
                </Action>
                {can(access.data, "matters.create") && c.status !== "inactive" && c.status !== "declined" && (
                  <Action to={surface.matter_ops && (c.status ?? "active") === "active" ? `/ops/new?client=${encodeURIComponent(c.client_id)}` : undefined} onClick={surface.matter_ops && (c.status ?? "active") === "active" ? undefined : () => setNewMatter(true)} icon="add" testId="client-new-matter">
                    New matter
                  </Action>
                )}
                {mayEdit && (
                  <Action onClick={() => setEditing(true)} icon="edit" testId="client-edit">
                    Edit
                  </Action>
                )}
                {mayEdit && !c.merged_into && (
                  <Action onClick={() => setMerging(true)} icon="merge" testId="client-merge">
                    Merge
                  </Action>
                )}
              </>
            }
          >
            <div className="mt-3 flex flex-wrap items-center gap-4 text-sm text-muted-foreground">
              <MonoId className="text-sm" data-testid="client-number">{c.client_number ? `No. ${c.client_number}` : ""}</MonoId>
              {(c.former_numbers?.length ?? 0) > 0 && <span className="text-xs">formerly {c.former_numbers!.join(", ")}</span>}
              {c.industry && <span>{c.industry}</span>}
              {c.headquarters && <span>{c.headquarters}</span>}
              {c.status && c.status !== "active" && (
                <span className="rounded bg-warning-soft px-1.5 text-warning-ink" data-testid="client-standing">{c.status.replace(/_/g, " ")}</span>
              )}
            </div>
          </PageHeader>

          <section>
            <SectionLabel>Matters</SectionLabel>
            <DataTable
              testId="client-matters"
              getRowKey={(m) => m.matter_id}
              onRowClick={(m) => navigate(`/matters/${m.matter_id}`)}
              rows={c.matters}
              empty={<EmptyState title="No matters for this client that you can open" />}
              columns={[
                {
                  key: "matter",
                  header: "Matter",
                  render: (m) => (
                    <div>
                      <div className="font-mono-id text-xs text-muted-foreground">{m.matter_number || m.matter_code}</div>
                      <div>{m.title}</div>
                    </div>
                  ),
                },
                { key: "practice", header: "Practice", render: (m) => m.practice_area },
                { key: "opened", header: "Opened", render: (m) => <span className="whitespace-nowrap tabular-nums">{formatDate(m.opened_date)}</span> },
                { key: "status", header: "Status", align: "right", render: (m) => <StatusLabel status={m.status || "Open"} /> },
              ]}
            />
          </section>

          {surface.matter_ops && ["billing.manage", "finance.manage", "ops.firm_view"].some((permission) => can(access.data, permission)) && <ClientInvoices id={c.client_id} />}

          <section>
            <SectionLabel
              right={mayEdit ? (
                <button type="button" onClick={() => setNoting(true)} className="text-xs font-semibold text-wine hover:underline" data-testid="client-add-note">
                  Add a note
                </button>
              ) : undefined}
            >
              Observed preferences
            </SectionLabel>
            {c.notes.length === 0 ? (
              <EmptyState icon="psychology" title="Nothing recorded yet" description="No notes on this client that you can see." />
            ) : (
              <div className="grid gap-6 md:grid-cols-3" data-testid="client-notes">
                {NOTE_GROUPS.map((g) => {
                  const notes = c.notes.filter((n) => n.kind === g.kind);
                  if (notes.length === 0) return null;
                  return (
                    <div key={g.kind}>
                      <div className="meta-label mb-2">{g.label}</div>
                      <ul className="space-y-3">
                        {notes.map((n) => (
                          <li key={n.note_id} className="group text-sm leading-relaxed">
                            {n.text}
                            {mayEdit && (
                              <button type="button" onClick={() => void removeNote(n.note_id)} aria-label="Remove note" className="ml-1.5 text-xs text-muted-foreground opacity-0 hover:text-destructive focus:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
                                Remove
                              </button>
                            )}
                            <div className="mt-0.5 text-xs text-muted-foreground">
                              {[n.author_name, n.source_matter_number || n.source_matter_code].filter(Boolean).join(" · ")}
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <MergedBanner into={c.merged_into} />
          <div className="grid gap-8 md:grid-cols-2">
            <ClientGroup client={c} canEdit={mayEdit && !c.merged_into} />
            <ClientContacts client={c} canEdit={mayEdit && !c.merged_into} />
          </div>
          {merging && (
            <MergeClientDialog client={{ client_id: c.client_id, client_number: c.client_number ?? null, name: c.name }} onClose={() => setMerging(false)}
              onMerged={(into) => { setMerging(false); navigate(`/clients/${encodeURIComponent(into.client_id)}`); }} />
          )}

          {(c.profile_sections?.length ?? 0) > 0 && (
            <ProfileCard sections={c.profile_sections ?? []} canEdit={mayEdit} onEdit={() => setDetails(true)} testId="client-details" />
          )}
          {details && (
            <ProfileDialog open onClose={() => setDetails(false)} title="Client details" sections={c.profile_sections ?? []}
              onSave={async (changes) => {
                try {
                  await updateClient(c.client_id, { profile: changes });
                  await queryClient.invalidateQueries({ queryKey: [identityKey, "client", id] });
                  toast("Details saved");
                  return null;
                } catch (err) {
                  return firmError(err);
                }
              }} />
          )}

          {editing && <EditClientDialog client={c} onClose={() => setEditing(false)} />}
          {noting && <AddNoteDialog client={c} onClose={() => setNoting(false)} />}
          {newMatter && <NewMatterDialog open defaultClientId={c.client_id} onClose={() => setNewMatter(false)} onCreated={(mid) => { setNewMatter(false); navigate(`/matters/${mid}`); }} />}
        </div>
      )}
    </QueryState>
  );
}
