-- Plan 33: a document's versions say what its status says. Before this, an Executed agreement held a "draft"
-- version and every later version stayed "developing" for good (app/documents/version_state.py keeps them in step
-- from now on). Bring existing rows in line once; a version a person marked official keeps that mark.
UPDATE document_versions v
   SET version_status = CASE lower(d.status)
                          WHEN 'executed' THEN 'executed' WHEN 'superseded' THEN 'superseded' ELSE 'final' END
  FROM documents d
 WHERE d.current_version_id = v.version_id AND NOT coalesce(v.is_official, false)
   AND lower(d.status) IN ('final', 'filed', 'executed', 'superseded')
   AND v.version_status IS DISTINCT FROM CASE lower(d.status)
                          WHEN 'executed' THEN 'executed' WHEN 'superseded' THEN 'superseded' ELSE 'final' END;

UPDATE document_versions v
   SET version_status = 'superseded'
  FROM documents d
 WHERE d.document_id = v.document_id AND v.version_id <> d.current_version_id AND NOT coalesce(v.is_official, false)
   AND v.version_status IN ('developing', 'draft', 'final', 'executed');
