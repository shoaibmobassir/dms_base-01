"""Review evidence produced by Ask the Firm against frozen Harbour search labels."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import answer, decisions
from app.km.evidence import passage_block

FIRM = "FIRM-00001"
DATASET = Path(__file__).with_name("independent_retrieval.jsonl")


def ordered_unique(ids) -> list[str]:
    return list(dict.fromkeys(identifier for identifier in ids if identifier))


def grade(conn, case: dict) -> dict:
    started = time.perf_counter()
    gathered = answer.gather_evidence(conn, case["question"], case["as_member"])
    context, _, _ = gathered.context()
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    hits = gathered.passages
    documents = ordered_unique(hit["document_id"] for hit in hits)
    matters = ordered_unique(
        [*gathered.sc.matter_ids, *(card["matter_id"] for card in gathered.cards),
         *(hit.get("matter_id") for hit in hits), *(candidate["matter_id"] for candidate in gathered.candidates)]
    )
    target = case["gold_target"]
    gold = set(case["expected_documents"] if target == "document" else case["expected_matters"])
    ranking = documents if target == "document" else matters
    rank = next((i for i, identifier in enumerate(ranking, 1) if identifier in gold), None)
    # A matter-card file list can name a document. Only a passage block exposes its content.
    visible = gold & set(ranking)
    if target == "document":
        in_context = any(
            passage_block(hit).splitlines()[0] in context for hit in hits if hit["document_id"] in gold
        )
    elif target == "matter":
        in_context = any(f"[{identifier}]" in context for identifier in visible)
    else:
        in_context = None
    return {
        "id": case["question_id"], "type": case["type"], "query": case["question"],
        "target": target, "rank": rank, "in_context": in_context,
        "gold": sorted(gold), "top": ranking[:5], "ms": elapsed,
        "decision_hits": gathered.timings.get("engine", {}).get("decision_hits", 0),
        "unrelated_context_present": bool(context) if target == "absent" else None,
    }


def summary(rows: list[dict]) -> dict:
    def metrics(items):
        normal = [row for row in items if row["target"] != "absent"]
        times = sorted(row["ms"] for row in items)
        return {
            "cases": len(items), "answerable": len(normal),
            "hit_at_1": sum(row["rank"] == 1 for row in normal),
            "hit_at_5": sum(0 < (row["rank"] or 0) <= 5 for row in normal),
            "in_context": sum(row["in_context"] for row in normal),
            "negative_with_context": sum(bool(row["unrelated_context_present"]) for row in items),
            "decision_fast_path": sum(bool(row["decision_hits"]) for row in items),
            "p50_ms": round(statistics.median(times), 1),
            "p95_ms": round(times[math.ceil(len(times) * 0.95) - 1], 1),
        }

    slices = defaultdict(list)
    for row in rows:
        slices[row["type"]].append(row)
    return {"overall": metrics(rows), "slices": {label: metrics(items) for label, items in slices.items()}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--related-panel-only", action="store_true")
    args = parser.parse_args()
    cases = [json.loads(line) for line in DATASET.read_text().splitlines() if line]
    if args.related_panel_only:
        reports = []
        with use_firm(FIRM), connect() as conn:
            for case in cases:
                if case["type"] != "related_matter":
                    continue
                gathered = answer.gather_evidence(conn, case["question"], case["as_member"])
                panel = [row["matter_id"] for row in (gathered.panel or {}).get("matters", [])]
                gold = case["expected_matters"]
                reports.append({"id": case["question_id"], "gold": gold, "panel": panel,
                                "match": bool(set(panel) & set(gold))})
        args.out.write_text(json.dumps(reports, indent=2) + "\n")
        return
    with use_firm(FIRM), connect() as conn:
        firms = conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"]
        if firms < 3081:
            raise SystemExit("The Harbour source corpus must be seeded before running this eval.")
        grade(conn, cases[-1])  # warm the model and per-firm resolver before timing
    results = {"release": [], "current": []}
    for i, case in enumerate(cases):
        order = ("release", "current") if i % 2 else ("current", "release")
        for mode in order:
            with use_firm(FIRM), connect() as conn:
                if mode == "release":
                    with patch.object(decisions, "decision_passages", return_value=[]), patch.object(
                        answer, "normalize_legal_spelling", lambda question: question,
                    ):
                        row = grade(conn, case)
                else:
                    row = grade(conn, case)
            results[mode].append(row)
        if (i + 1) % 20 == 0:
            print(f"{i + 1}/{len(cases)} reviewed", flush=True)
    report = {
        "dataset": DATASET.name, "documents": firms, "unique_questions": len(cases),
        "summary": {key: summary(rows) for key, rows in results.items()}, "rows": results,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
