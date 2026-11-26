"""Score the experiment slices against the frozen manifest and saved API responses."""
from __future__ import annotations

import argparse
import statistics
from collections import Counter
from pathlib import Path

from ask_competitor_benchmark import read, write
from ask_competitor_score import ask_grades, aster_texts, metric_rows


def score(root: Path, baseline: Path):
    manifest = read(root / "scores/runnable.json")
    comparison = read(root / "scores/live-comparison.json")
    previous = read(baseline)
    if comparison["manifest_sha256"] != previous["manifest_sha256"]:
        raise ValueError("The baseline and rerun question manifests differ.")
    cases = manifest["cases"]
    texts = aster_texts(root)
    study = {}
    for folder, subset in (
        ("graph-only", [r for r in cases if r["type"] == "related_matter"]),
        ("verbatim-fields", [r for r in cases if r["suite"] == "aster" and r["target"] == "fact"
                            and r["expected"] == "answered"]),
        ("aster-clean-only", [r for r in cases if r["suite"] == "aster" and r["expected"] == "insufficient"]),
        ("harbour-clean-only", [r for r in cases if r["suite"] == "harbour" and r["expected"] == "insufficient"]),
    ):
        grades = ask_grades(root, subset, texts, folder=folder)
        result = metric_rows(subset, grades)
        if result["completed"] != len(subset):
            raise ValueError(f"Incomplete outcome coverage for {folder}: {result['completed']}/{len(subset)}")
        study[folder] = {
            "metrics": result,
            "cases": grades,
            "preliminary_evidence_present": sum(
                any((read(root / folder / f"{r['id']}.json").get("evidence") or {}).values()) for r in subset
            ) if folder.endswith("clean-only") else None,
        }

    previous_ask = {**previous["per_case"]["ask"], **previous["ask_remainder_by_case"]}
    current_ask = {**comparison["per_case"]["ask"], **comparison["ask_remainder_by_case"]}
    excluded = set(comparison["eligible_harbour"]["excluded_case_ids"])
    rank_changes = []
    harbour = {}
    for case in cases:
        key = case["id"]
        if case["suite"] != "harbour" or case["target"] not in {"document", "matter"} or key in excluded:
            continue
        old = previous_ask[key]
        new = current_ask[key]
        metrics = harbour.setdefault(case["type"], Counter())
        metrics.update({"size": 1, "old_top_1": old["top_1"], "new_top_1": new["top_1"],
                        "old_top_5": old["top_5"], "new_top_5": new["top_5"]})
        if old["rank"] != new["rank"]:
            rank_changes.append({"id": key, "type": case["type"], "before": old["rank"], "after": new["rank"]})
    scale = read(root / "scores/graph-scale.json")
    return {
        "manifest_sha256": comparison["manifest_sha256"],
        "harbour_by_type": harbour,
        "harbour_rank_changes": rank_changes,
        "variant_scores": study,
        "scale": {name: {"median_ms": statistics.median(result["execution_ms"]),
                         "max_ms": max(result["execution_ms"]), "indexes": result["indexes"]}
                  for name, result in scale.items() if name != "distractor_edges"},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    write(args.out, score(args.run, args.baseline))
