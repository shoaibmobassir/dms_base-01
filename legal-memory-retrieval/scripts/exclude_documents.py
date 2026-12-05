#!/usr/bin/env python3
"""Take documents a firm must not keep out of it completely: personal papers swept up in an imported archive
(operator use, plan 39).

    python scripts/exclude_documents.py --firm FIRM-00003 --name-regex '<regex>' [--id-markers] \
        [--matter MTR-…] [--root /import/vinvere] [--apply]

A document is chosen when its file name matches NAME_REGEX (case-insensitive), or, with --id-markers, when it is
short (a few chunks) and its text reads as an identity or school paper (Aadhaar, PAN, voter roll, board mark
sheet…). Without --apply it only lists them. With --apply each one is deleted with its text, vectors and versions,
its upload record and the stored original (unless another upload still uses the same file), and the deletion is
audited. With --root, the chosen files' paths are added to ROOT/_excluded.txt so scripts/import_folder.py never
files them again (a line is the matter's title and the file's path inside it).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402

# Text that identity and school papers carry and case papers rarely do on their own (checked on short documents only).
ID_MARKERS = re.compile(
    r"unique identification authority|permanent account number|income tax department"
    r"|central board of secondary education|statement of marks|marks statement|secondary school examination"
    r"|electoral roll|election commission of india|elector'?s photo identity|government of india.{0,40}\bdob\b"
    r"|republic of india.{0,40}passport", re.I | re.S)


def candidates(conn, matter: str | None) -> list[dict]:
    return conn.execute(
        """SELECT d.document_id, d.title, f.relative_path, f.storage_uri, f.batch_id, m.title AS matter_title,
                  (SELECT count(*) FROM chunks c WHERE c.document_id = d.document_id) AS chunks,
                  (SELECT string_agg(c.text, ' ') FROM (SELECT text FROM chunks c WHERE c.document_id = d.document_id
                                                         ORDER BY c.chunk_index LIMIT 6) c) AS head
           FROM documents d JOIN upload_batch_files f ON f.document_id = d.document_id
           LEFT JOIN matters m ON m.matter_id = d.matter_id
           WHERE (%(m)s::text IS NULL OR d.matter_id = %(m)s)""", {"m": matter}).fetchall()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firm", required=True)
    ap.add_argument("--name-regex", default="")
    ap.add_argument("--id-markers", action="store_true", help="also short documents whose text reads as an ID or school paper")
    ap.add_argument("--max-chunks", type=int, default=6, help="'short' for --id-markers")
    ap.add_argument("--matter")
    ap.add_argument("--root", help="import root: record the excluded paths in ROOT/_excluded.txt")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    name = re.compile(a.name_regex, re.I) if a.name_regex else None
    if not name and not a.id_markers:
        sys.exit("give --name-regex and/or --id-markers")

    with use_firm(a.firm), connect() as conn:
        chosen = []
        for r in candidates(conn, a.matter):
            base = (r["relative_path"] or r["title"] or "").rsplit("/", 1)[-1]
            why = "name" if name and (name.search(base) or name.search(r["title"] or "")) else None
            if not why and a.id_markers and r["chunks"] <= a.max_chunks and ID_MARKERS.search(r["head"] or ""):
                why = f"text: {ID_MARKERS.search(r['head']).group(0)[:40]!r}"
            if why:
                chosen.append({**r, "why": why})
        for r in chosen:
            print(f"{r['document_id']}  {r['relative_path']}  [{r['why']}]")
        print(f"{len(chosen)} documents {'to delete' if a.apply else 'would be deleted (dry run)'}")
        if not a.apply or not chosen:
            return 0
        ids = [r["document_id"] for r in chosen]
        uris = {r["storage_uri"] for r in chosen if r["storage_uri"]}
        with conn.transaction():
            conn.execute("DELETE FROM chunks WHERE document_id = ANY(%s)", (ids,))
            conn.execute("UPDATE documents SET current_version_id = NULL WHERE document_id = ANY(%s)", (ids,))
            conn.execute("UPDATE document_versions SET parent_version_id = NULL WHERE document_id = ANY(%s)", (ids,))
            conn.execute("DELETE FROM document_versions WHERE document_id = ANY(%s)", (ids,))
            for r in chosen:
                conn.execute("DELETE FROM upload_batch_files WHERE batch_id = %s AND relative_path = %s", (r["batch_id"], r["relative_path"]))
                conn.execute(
                    """UPDATE upload_batches SET total_files = greatest(total_files - 1, 0),
                              manifest = (SELECT coalesce(jsonb_agg(e), '[]'::jsonb) FROM jsonb_array_elements(manifest) e
                                          WHERE e->>'relative_path' IS DISTINCT FROM %s)
                       WHERE batch_id = %s AND jsonb_typeof(manifest) = 'array'""", (r["relative_path"], r["batch_id"]))
            removed = conn.execute("DELETE FROM documents WHERE document_id = ANY(%s)", (ids,)).rowcount
            for uri in uris:
                if not conn.execute("SELECT 1 FROM upload_batch_files WHERE storage_uri = %s LIMIT 1", (uri,)).fetchone():
                    conn.execute("DELETE FROM blobs WHERE storage_uri = %s", (uri,))
        from app.audit import events as audit

        audit.record("document.exclude", member_id=None, object_type="firm", object_id=a.firm,
                     detail={"documents": removed, "paths": [r["relative_path"] for r in chosen][:500]})
    # The stored original goes too, unless an upload anywhere (another firm included) still points at it.
    from app.storage.object_store import get_object_store

    store = get_object_store()
    gone = 0
    with connect("system") as sysconn:
        for uri in uris:
            if not sysconn.execute("SELECT 1 FROM upload_batch_files WHERE storage_uri = %s LIMIT 1", (uri,)).fetchone():
                try:
                    store.delete(uri)
                    gone += 1
                except Exception as exc:  # noqa: BLE001 — a missing file is already gone
                    print(f"  could not delete {uri}: {exc}")
    if a.root:
        with (Path(a.root) / "_excluded.txt").open("a") as out:
            out.writelines(f"{r['matter_title']}\t{r['relative_path']}\n" for r in chosen)
    print(f"deleted {removed} documents and {gone} stored files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
