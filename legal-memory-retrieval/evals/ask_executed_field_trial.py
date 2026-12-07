"""Test exact labeled-field extraction without a generative writer."""
from __future__ import annotations

import argparse
from pathlib import Path

from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km.executed_fields import lookup
from app.km.scope import resolve_scope
from ask_aster_evidence import FIRM, UNRELATED_FIRM
from ask_competitor_api import optional_scope
from ask_competitor_benchmark import read, write
from ask_competitor_cli import grade
from ask_competitor_score import aster_texts
from ask_phase2 import verify_fixture_database

def probe(conn, query, reader, scope):
    if not scope:
        return None
    scoped = resolve_scope(conn, query, {"type": "matter", "value": scope}, reader)
    if scoped.kind != "matter" or len(scoped.matter_ids) != 1:
        return None
    result = lookup(conn, scoped.question, reader, scoped.matter_ids[0], matter_title=scoped.matters[0].title)
    if result:
        value, cite, _ = result
        return {"status": "answered", "answer": value, "ranked_ids": [],
                "citations": [{"source_id": cite["document_id"], "page": cite["page"], "quote": cite["quote"]}]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    verify_fixture_database()
    manifest = read(args.reference / "scores/runnable.json")
    cases = [c for c in manifest["cases"] if c["suite"] == "aster"]
    outputs = {}
    for case, reader, scope in optional_scope(cases, "aster"):
        with use_firm(UNRELATED_FIRM if reader == "MEM-92001" else FIRM), connect() as conn:
            result = probe(conn, case["question"], reader, scope)
        if result:
            outputs[case["id"]] = result
    graded = grade(cases, outputs, aster_texts(args.reference))
    facts = [r for r in graded if r.get("available") and "expected_value_present" in r]
    nonfacts = {c["id"] for c in cases if c["expected"] != "answered"}
    supported = [r["id"] for r in facts if r["expected_value_present"] and r["exact_executed_citation"]]
    result = {"manifest_sha256": manifest["sha256"], "requested": len(cases), "answered": len(outputs),
              "value_and_exact_quote": len(supported), "supported_ids": supported,
              "answered_control_ids": sorted(nonfacts & outputs.keys()),
              "wrong_answer_ids": sorted(outputs.keys() - set(supported) - nonfacts)}
    write(args.out, result)
    print({key: value for key, value in result.items() if key != "supported_ids"})
