-- Where a version was copied from (plan 38, phase 1). Additive; safe to re-run.
--
--   copied_from_document_id / copied_from_version_id
--       set on a version made by copying another document: a copy into another matter or folder (its first
--       version) or "replace with another document's content" (copy-from). The history shows "Copied from …" to
--       people who can read the source. The copy stays independent: nothing syncs.

ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS copied_from_document_id TEXT;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS copied_from_version_id TEXT;

-- Copies made before this: the first version of a copied document, and copy-from versions recorded as events.
UPDATE document_versions v SET copied_from_document_id = d.derived_from_document_id,
                               copied_from_version_id = d.derived_from_version_id
FROM documents d
WHERE v.document_id = d.document_id AND v.copied_from_document_id IS NULL AND d.derived_from_document_id IS NOT NULL
  AND v.origin = 'copy' AND v.version_number = 1;

UPDATE document_versions v SET copied_from_document_id = e.detail->>'source_document_id',
                               copied_from_version_id = e.detail->>'source_version_id'
FROM document_events e
WHERE e.action = 'version.copy_from' AND e.version_id = v.version_id AND v.copied_from_document_id IS NULL;
