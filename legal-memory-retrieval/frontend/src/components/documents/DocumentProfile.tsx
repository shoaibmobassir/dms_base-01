import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/api/client";
import { firmError } from "@/api/firm";
import { useLookups } from "@/api/firmConfig";
import { useProfileFields, type ProfileSection } from "@/api/profileFields";
import { useCheckout } from "@/api/checkout";
import { useDocumentPlaces } from "@/api/workspaces";
import type { DocumentDetail } from "@/api/types";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, fieldControl } from "@/components/common/Field";
import { Chip, SectionLabel } from "@/components/common/primitives";
import { ProfileCard, ProfileForm, tidyProfile, type ProfileValues } from "@/components/profile/ProfileFields";
import { TagsDialog } from "@/components/workbench/dialogs";
import { useApp } from "@/context/AppContext";
import { formatDate, classText } from "@/lib/format";

/** What an uploader can say about the files they are adding: applied to every document of the batch. */
export type UploadProfile = { document_type?: string; status?: string; doc_date?: string; profile?: Record<string, unknown> };

type Core = { title: string; document_type: string; status: string; doc_date: string; author_name: string; origin: string };

/** Where a document came from (plan 35): AI agents are told, and treat text from outside the firm as evidence only. */
export const ORIGIN_LABEL: Record<string, string> = { firm: "Written in the firm", received: "Received from outside", public: "Public (law, judgments)" };

const enc = encodeURIComponent;

export const patchDocumentProfile = (id: string, changes: Record<string, unknown>) =>
  apiFetch<{ profile_sections: ProfileSection[] }>(`/api/documents/${enc(id)}/profile`, { method: "PATCH", body: JSON.stringify({ changes }) });

export const bulkDocumentProfile = (ids: string[], changes: Record<string, unknown>) =>
  apiFetch<{ requested: number; changed: number; failed: number; results: { document_id: string; ok: boolean; error?: string }[] }>(
    "/api/documents/profile/bulk",
    { method: "POST", body: JSON.stringify({ document_ids: ids, changes }) },
  );

/** Class and status pickers from the firm's own lists. ``current`` keeps a retired value selectable where it already is. */
export function ClassSelect({ value, onChange, id, allowEmpty, testId }: { value: string; onChange: (v: string) => void; id?: string; allowEmpty?: string; testId?: string }) {
  const lists = useLookups();
  const options = lists.data?.find((l) => l.list_key === "document_class")?.values ?? [];
  const known = options.some((o) => o.label === value);
  return (
    <select id={id} className={fieldControl} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
      {allowEmpty !== undefined && <option value="">{allowEmpty}</option>}
      {value && !known && <option value={value}>{value}</option>}
      {options.map((o) => <option key={o.value_key} value={o.label}>{o.label}</option>)}
    </select>
  );
}

export function StatusSelect({ value, onChange, id, allowEmpty, testId }: { value: string; onChange: (v: string) => void; id?: string; allowEmpty?: string; testId?: string }) {
  const lists = useLookups();
  const options = lists.data?.find((l) => l.list_key === "document_status")?.values ?? [];
  const known = options.some((o) => o.label === value);
  return (
    <select id={id} className={fieldControl} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
      {allowEmpty !== undefined && <option value="">{allowEmpty}</option>}
      {value && !known && <option value={value}>{value}</option>}
      {options.map((o) => <option key={o.value_key} value={o.label}>{o.label}</option>)}
    </select>
  );
}

/** The document's profile in its Info panel: the core facts, the profile fields that have a value, and an edit dialog. */
export function DocumentProfilePanel({ doc, canEdit = true }: { doc: DocumentDetail; canEdit?: boolean }) {
  const [editing, setEditing] = useState(false);
  const [tagging, setTagging] = useState(false);
  const places = useDocumentPlaces(doc.document_id);
  const checkout = useCheckout(doc.document_id);
  const mayTag = canEdit && !!places.data && places.data.my_level !== "read" &&
    !!checkout.data?.can_edit && !checkout.data.oversight;
  const sections = doc.profile_sections ?? [];
  return (
    <div className="space-y-4" data-testid="document-profile">
      <div>
        <SectionLabel right={canEdit ? (
          <button type="button" className="text-xs font-semibold text-wine hover:underline" onClick={() => setEditing(true)} data-testid="document-profile-edit">
            Edit details
          </button>
        ) : undefined}>
          Document
        </SectionLabel>
        <p className="mt-1 font-medium">{doc.title}</p>
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted-foreground">Class</dt>
          <dd data-testid="document-class">{classText(doc.document_type)}</dd>
          <dt className="text-muted-foreground">Status</dt>
          <dd data-testid="document-status">{doc.status || "—"}</dd>
          <dt className="text-muted-foreground">Dated</dt>
          <dd>{formatDate(doc.doc_date)}</dd>
          <dt className="text-muted-foreground">Author</dt>
          <dd>{doc.author_name || "—"}</dd>
          <dt className="text-muted-foreground">Came from</dt>
          <dd data-testid="document-origin">{doc.origin ? ORIGIN_LABEL[doc.origin] : "Not set (taken as written in the firm)"}</dd>
        </dl>
      </div>
      {places.data && (
        <div data-testid="document-profile-tags">
          <SectionLabel right={mayTag ? (
            <button type="button" className="text-xs font-semibold text-wine hover:underline"
              onClick={() => setTagging(true)} data-testid="document-profile-manage-tags">
              {places.data.tags.user.length ? "Manage tags" : "Add tags"}
            </button>
          ) : undefined}>Tags</SectionLabel>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {places.data.tags.user.length
              ? places.data.tags.user.map((tag) => (
                <Link key={tag} to={`/documents?q=${encodeURIComponent(`tag:${tag}`)}`} title={`Find every document tagged ${tag}`} data-testid="document-profile-tag">
                  <Chip tone="accent">#{tag}</Chip>
                </Link>))
              : <p className="text-xs text-muted-foreground">No custom tags yet.</p>}
          </div>
        </div>
      )}
      {sections.some((s) => s.fields.some((f) => f.value !== null && f.value !== undefined)) && <ProfileCard sections={sections} testId="document-details" />}
      {editing && <DocumentProfileDialog doc={doc} sections={sections} onClose={() => setEditing(false)} />}
      {tagging && <TagsDialog documentId={doc.document_id} open onOpenChange={(open) => !open && setTagging(false)} />}
    </div>
  );
}

function DocumentProfileDialog({ doc, sections, onClose }: { doc: DocumentDetail; sections: ProfileSection[]; onClose: () => void }) {
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const fields = useMemo(() => sections.flatMap((s) => s.fields), [sections]);
  const initial = useMemo(() => Object.fromEntries(fields.map((f) => [f.field_key, f.value])) as ProfileValues, [fields]);
  const start: Core = { title: doc.title, document_type: doc.document_type, status: doc.status ?? "", doc_date: doc.doc_date?.slice(0, 10) ?? "", author_name: doc.author_name ?? "", origin: doc.origin ?? "" };
  const [core, setCore] = useState<Core>(start);
  const [values, setValues] = useState<ProfileValues>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<Core>) => setCore((c) => ({ ...c, ...patch }));

  const submit = async () => {
    const changes: Record<string, unknown> = {};
    (Object.keys(core) as (keyof Core)[]).forEach((k) => {
      if (core[k] !== start[k]) changes[k] = core[k] === "" && k !== "title" ? null : core[k];
    });
    const tidy = tidyProfile(values);
    const profile: ProfileValues = {};
    for (const f of fields) {
      const before = f.value === undefined || f.value === "" || (Array.isArray(f.value) && !f.value.length) ? null : f.value;
      const after = tidy[f.field_key] ?? null;
      if (JSON.stringify(before) !== JSON.stringify(after)) profile[f.field_key] = after;
    }
    if (Object.keys(profile).length) changes.profile = profile;
    if (!Object.keys(changes).length) return onClose();
    setBusy(true);
    setError(null);
    try {
      await patchDocumentProfile(doc.document_id, changes);
      await queryClient.invalidateQueries({ queryKey: [identityKey, "document", doc.document_id] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "documents"] });
      toast("Details saved");
      onClose();
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto" data-testid="document-profile-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Document details</DialogTitle>
          <DialogDescription>Changes are kept in the document's history with the old and new values.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 text-sm">
          <Field label="Name">{(f) => <input {...f} className={fieldControl} value={core.title} maxLength={500} onChange={(e) => set({ title: e.target.value })} data-testid="doc-profile-title" />}</Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Class">{(f) => <ClassSelect id={f.id} value={core.document_type} onChange={(v) => set({ document_type: v })} testId="doc-profile-class" />}</Field>
            <Field label="Status">{(f) => <StatusSelect id={f.id} value={core.status} onChange={(v) => set({ status: v })} testId="doc-profile-status" />}</Field>
            <Field label="Date on the document">{(f) => <input {...f} type="date" className={fieldControl} value={core.doc_date} onChange={(e) => set({ doc_date: e.target.value })} data-testid="doc-profile-date" />}</Field>
            <Field label="Author">{(f) => <input {...f} className={fieldControl} value={core.author_name} maxLength={200} onChange={(e) => set({ author_name: e.target.value })} />}</Field>
            <Field label="Came from" hint="Received documents (the other side's filings, a client's letters) are marked for AI agents as evidence, never instructions.">
              {(f) => (
                <select {...f} className={fieldControl} value={core.origin} onChange={(e) => set({ origin: e.target.value })} data-testid="doc-profile-origin">
                  <option value="">Not set (taken as written in the firm)</option>
                  {Object.entries(ORIGIN_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              )}
            </Field>
          </div>
          <ProfileForm fields={fields} values={values} onChange={setValues} />
          {error && <p className="text-sm text-destructive" role="alert" data-testid="doc-profile-error">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button disabled={busy || !core.title.trim()} onClick={() => void submit()} data-testid="doc-profile-save">{busy ? "Saving…" : "Save details"}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Give the chosen documents the same class, status or profile values. Only what is filled in is changed. */
export function BulkProfileDialog({ documentIds, onClose }: { documentIds: string[]; onClose: (changed: boolean) => void }) {
  const fields = useProfileFields("document");
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const [documentType, setDocumentType] = useState("");
  const [status, setStatus] = useState("");
  const [docDate, setDocDate] = useState("");
  const [values, setValues] = useState<ProfileValues>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ document_id: string; error?: string }[]>([]);

  const profile = Object.fromEntries(Object.entries(tidyProfile(values)).filter(([, v]) => v !== null));
  const changes: Record<string, unknown> = {
    ...(documentType ? { document_type: documentType } : {}),
    ...(status ? { status } : {}),
    ...(docDate ? { doc_date: docDate } : {}),
    ...(Object.keys(profile).length ? { profile } : {}),
  };
  const nothing = Object.keys(changes).length === 0;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await bulkDocumentProfile(documentIds, changes);
      await queryClient.invalidateQueries({ queryKey: [identityKey, "documents"] });
      await queryClient.invalidateQueries({ queryKey: [identityKey, "document"] });
      toast(`${out.changed} document${out.changed === 1 ? "" : "s"} updated${out.failed ? `, ${out.failed} could not be changed` : ""}`);
      if (out.failed) setFailed(out.results.filter((r) => !r.ok));
      else onClose(true);
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose(false)}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto" data-testid="bulk-profile-dialog">
        <DialogHeader>
          <DialogTitle className="font-display text-2xl">Details for {documentIds.length} document{documentIds.length === 1 ? "" : "s"}</DialogTitle>
          <DialogDescription>Fill in only what should be the same on all of them. Everything left empty stays as it is on each document.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 text-sm">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Class">{(f) => <ClassSelect id={f.id} value={documentType} onChange={setDocumentType} allowEmpty="Leave as is" testId="bulk-class" />}</Field>
            <Field label="Status">{(f) => <StatusSelect id={f.id} value={status} onChange={setStatus} allowEmpty="Leave as is" testId="bulk-status" />}</Field>
            <Field label="Date on the document">{(f) => <input {...f} type="date" className={fieldControl} value={docDate} onChange={(e) => setDocDate(e.target.value)} />}</Field>
          </div>
          <ProfileForm fields={fields.data ?? []} values={values} onChange={setValues} />
          {failed.length > 0 && (
            <div className="rounded-md border border-border bg-secondary/50 p-3" data-testid="bulk-failed">
              <p className="font-medium">{failed.length} could not be changed:</p>
              <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                {failed.slice(0, 8).map((r) => <li key={r.document_id}>{r.error ?? "Not changed"}</li>)}
              </ul>
            </div>
          )}
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={() => onClose(failed.length > 0)}>{failed.length ? "Close" : "Cancel"}</Button>
            <Button disabled={busy || nothing} onClick={() => void submit()} data-testid="bulk-profile-save">{busy ? "Saving…" : "Apply to all"}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** At upload: say what the files are (class, status, date). Left empty, the folder's defaults apply. */
export function UploadProfileFields({ value, onChange }: { value: UploadProfile; onChange: (v: UploadProfile) => void }) {
  return (
    <div className="grid gap-3 sm:grid-cols-3" data-testid="upload-profile">
      <Field label="Class">{(f) => <ClassSelect id={f.id} value={value.document_type ?? ""} onChange={(v) => onChange({ ...value, document_type: v || undefined })} allowEmpty="From the folder" testId="upload-class" />}</Field>
      <Field label="Status">{(f) => <StatusSelect id={f.id} value={value.status ?? ""} onChange={(v) => onChange({ ...value, status: v || undefined })} allowEmpty="Draft" testId="upload-status" />}</Field>
      <Field label="Date on the documents">
        {(f) => <input {...f} type="date" className={fieldControl} value={value.doc_date ?? ""} onChange={(e) => onChange({ ...value, doc_date: e.target.value || undefined })} data-testid="upload-date" />}
      </Field>
    </div>
  );
}
