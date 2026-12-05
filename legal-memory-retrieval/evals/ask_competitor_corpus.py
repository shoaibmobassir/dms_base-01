"""Prepare public and synthetic file-agent inputs from disposable fixture exports."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from ask_aster_evidence import cases as aster_cases
from ask_competitor_benchmark import DENIED, digest, read, write


def read_jsonl(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def document(root, row):
    identifier = row["id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
        raise ValueError(f"Invalid fixture identifier {identifier!r}")
    folder = root / "documents"
    folder.mkdir(parents=True, exist_ok=True)
    body = row.get("body", row.get("text")) or ""
    metadata = {k: row[k] for k in ("id", "title", "matter", "doc_type", "status") if k in row}
    (folder / f"{identifier}.txt").write_text(json.dumps(metadata, ensure_ascii=False) + "\n\n" + body)
    return metadata


def jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def prepare(args):
    manifest = read(args.manifest)
    output = args.out
    output.mkdir(exist_ok=False)
    harbour = output / "harbour"
    harbour.mkdir()
    fixture_ids = {r["document_id"] for r in read_jsonl(args.harbour_source_manifest)}
    exported = read_jsonl(args.exports / "harbour-snapshot/documents.jsonl")
    docs = [document(harbour, r) for r in exported if r["id"] in fixture_ids]
    matters = read_jsonl(args.exports / "harbour-snapshot/matters.jsonl")
    safe_ids = {r["id"] for r in docs + matters}
    relationships = [r for r in read_jsonl(args.exports / "harbour-snapshot/relationships.jsonl")
                     if r["source_id"] in safe_ids and r["target_id"] in safe_ids]
    jsonl(harbour / "documents.jsonl", docs)
    jsonl(harbour / "matters.jsonl", matters)
    jsonl(harbour / "relationships.jsonl", relationships)
    print(f"Harbour: {len(docs)} public fixture documents, {len(matters)} visible matters, "
          f"{len(relationships)} visible edges.")

    todos, matters_by_title, members = aster_cases()
    aster = {"A-" + digest([r["kind"], r["question"]])[:12]: r for r in todos}
    aster_docs = read_jsonl(args.exports / "aster_sources.jsonl")
    assert len(aster_docs) == 1122, "Use the audited synthetic Aster snapshot."
    by_member = {}
    for case in manifest["cases"]:
        if case["suite"] != "aster" or case["type"] in DENIED:
            continue
        original = aster[case["id"]]
        member = members[original["as_member"]]
        scope = matters_by_title.get(original["matter_title"])
        root = output / f"aster-{member}"
        if member not in by_member:
            root.mkdir()
            permitted = [
                row for row in aster_docs
                if (not row["restricted"] or member in row["allowed"])
                and member not in row["denied"]
                and (row["visible"] is None or member in row["visible"])
            ]
            jsonl(root / "documents.jsonl", [document(root, r) for r in permitted])
            by_member[member] = {r["id"] for r in permitted}
        if set(case["gold_ids"]) - by_member[member]:
            raise ValueError(f"Reference document not visible to the fixture caller for {case['id']}")
        case.update(workspace=root.name, scope=scope)
    write(args.runnable_manifest, manifest)
    print(f"Aster: {len(by_member)} separate member workspaces.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--exports", type=Path, required=True)
    p.add_argument("--harbour-source-manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--runnable-manifest", type=Path, required=True)
    prepare(p.parse_args())
