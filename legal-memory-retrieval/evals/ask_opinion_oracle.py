"""Measure answer quality on retrieval misses with one labeled passage supplied."""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from unittest.mock import patch

from app.db.firm_context import firm_scope
from app.documents.opinions import Opinion
from app.km import answer
from app.km.passages import _FROM, _SELECT
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from ask_competitor_benchmark import read, write
from ask_phase2 import run, verify_fixture_database
from ask_public_rulings import flat


def run_oracle(suite, root, context):
    verify_fixture_database()
    manifest = read(root / "manifest.json")
    if manifest["sha256"] != read(context / "manifest.json")["sha256"]:
        raise ValueError("The context and answer trial must use the same manifest.")
    context_rows = read(context / "scores/writer-context.json")["deciding_passages"]["per_case"]
    missed = {row["id"] for row in context_rows if not row["gold_in_writer_context"]}
    if not missed:
        raise SystemExit("There are no writer-context misses in this cohort.")
    metadata = {"manifest": manifest["sha256"], "diagnostic": "labeled passage supplied", "requested": sorted(missed)}
    marker = root / "oracle-input.json"
    if marker.exists():
        if read(marker) != metadata:
            raise ValueError("The oracle outputs belong to a different diagnostic run.")
    else:
        if any((root / "quote-backed-claims").glob("*.json")):
            raise ValueError("Choose a fresh directory for the oracle outputs.")
        write(marker, metadata)
    cases = {case["question"]: case for case in manifest["cases"] if case["id"] in missed}
    original = answer.gather_evidence

    def with_label(conn, question, member_id, scope):
        gathered = original(conn, question, member_id, scope)
        case = cases.get(question)
        if not case or gathered.sc.unresolved or not gathered.check_holding:
            return gathered
        rows = _fetch(conn, f"""
            SELECT {_SELECT}, c.opinion_role, c.opinion_author
            {_FROM}
            WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL}
              AND c.document_id = ANY(%(docs)s) AND c.page_number = ANY(%(pages)s)
              AND c.version_id IS NOT DISTINCT FROM d.current_version_id
              AND NOT coalesce(c.is_parent, false) AND d.archived_at IS NULL
              AND (%(matters)s::text[] IS NULL OR c.matter_id = ANY(%(matters)s))
            ORDER BY c.chunk_index, c.chunk_id
            """, {"member_id": member_id, "docs": case["gold_ids"], "pages": case["gold_pages"],
                   "matters": gathered.sc.matter_ids or None})
        for hit in rows:
            if not hit["opinion_role"] or not any(
                hit["page_number"] == page and re.search(pattern, flat(hit["text"]))
                for page, pattern in case["page_patterns"]
            ):
                continue
            label = Opinion(hit["opinion_role"], hit["opinion_author"]).label
            gathered.passages = [{**hit, "deciding_role": label, "section_title": label}] + [
                other for other in gathered.passages if other["chunk_id"] != hit["chunk_id"]
            ][:9]
            gathered.base["hits"] = gathered.passages
            gathered.timings["oracle_passage_supplied"] = True
            gathered.done = False
            break
        return gathered

    with patch.object(answer, "gather_evidence", with_label):
        run(suite, root, "quote-backed-claims", 3, missed, first_pass=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("independent-judgment", "bulk-judgment"))
    parser.add_argument("root", type=Path, help="A dedicated oracle output directory with a copy of the manifest")
    parser.add_argument("--context", type=Path, required=True)
    args = parser.parse_args()
    run_oracle(args.suite, args.root, args.context)
