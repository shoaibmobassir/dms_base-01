"""Export only the local public and synthetic fixtures used by the file agents."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from ask_competitor_benchmark import write


EXPORTS = (
    ("ask_bench_regression", "FIRM-00001", "harbour-snapshot/documents.jsonl", """
     SELECT json_build_object('id',d.document_id,'title',d.title,'matter',d.matter_id,
       'doc_type',d.document_type,'status',d.status,'text',d.body)
     FROM documents d JOIN permissions p USING(matter_id)
     WHERE (NOT p.restricted OR 'MEM-00001'=ANY(p.allowed_members))
       AND NOT 'MEM-00001'=ANY(p.denied_members)
       AND (d.visible_to IS NULL OR 'MEM-00001'=ANY(d.visible_to)) AND d.archived_at IS NULL
     ORDER BY d.document_id
    """),
    ("ask_bench_regression", "FIRM-00001", "harbour-snapshot/matters.jsonl", """
     SELECT json_build_object('id',m.matter_id,'code',m.matter_code,'title',m.title,'client',c.name,
       'court',m.court,'practice_area',m.practice_area,'status',m.status,'opposing_party',m.opposing_party)
     FROM matters m JOIN clients c USING(client_id) JOIN permissions p USING(matter_id)
     WHERE (NOT p.restricted OR 'MEM-00001'=ANY(p.allowed_members))
       AND NOT 'MEM-00001'=ANY(p.denied_members)
     ORDER BY m.matter_id
    """),
    ("ask_bench_regression", "FIRM-00001", "harbour-snapshot/relationships.jsonl", """
     SELECT json_build_object('source_id',source_id,'relation',rel_type,'target_id',target_id)
     FROM relationships ORDER BY source_id,rel_type,target_id
    """),
    ("ask_bench", "FIRM-REVIEW-ASTER", "aster_sources.jsonl", """
     SELECT json_build_object('id',d.document_id,'matter',d.matter_id,'title',d.title,'status',d.status,
       'body',d.body,'scope',m.title,'restricted',p.restricted,'allowed',p.allowed_members,
       'denied',p.denied_members,'visible',d.visible_to)
     FROM documents d JOIN permissions p USING(matter_id) JOIN matters m USING(matter_id)
     WHERE d.archived_at IS NULL AND d.document_id LIKE 'DOC-ASTER-%'
     ORDER BY d.document_id
    """),
    ("ask_bench", "FIRM-REVIEW-PUBLIC", "public_sources.jsonl", """
     SELECT json_build_object('id',document_id,'title',title,'text',body)
     FROM documents WHERE document_id IN ('DOC-93054','DOC-93254') ORDER BY document_id
    """),
)


def export(container, output):
    output.mkdir(exist_ok=False)
    counts = {}
    for database, firm, name, query in EXPORTS:
        sql = f"SET app.firm_id='{firm}';\n{query}"
        response = subprocess.run(
            ["docker", "exec", container, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
             "-U", "precentis_app", "-d", database, "-c", sql],
            check=True, capture_output=True,
        ).stdout
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response)
        counts[name] = {"rows": len(response.splitlines()), "sha256": hashlib.sha256(response).hexdigest()}
    if counts["aster_sources.jsonl"]["rows"] != 1122 or counts["public_sources.jsonl"]["rows"] != 2:
        raise SystemExit("Unexpected source count. Restore the audited disposable fixture databases.")
    archive = output / "public"
    archive.mkdir()
    for line in (output / "public_sources.jsonl").read_text().splitlines():
        row = json.loads(line)
        pages = [f"--- PDF PAGE {i} ---\n{page}" for i, page in enumerate(row["text"].split("\f"), 1)
                 if page.strip()]
        (archive / f"{row['id']}.txt").write_text(row["title"] + "\n" + "\n".join(pages))
    write(output / "export_manifest.json", counts)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="precentis-ask-bench")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(export(args.container, args.out))
