"""Score before/after live runs on the frozen exact-title and Aster cases."""
from __future__ import annotations

import argparse
from pathlib import Path

from ask_competitor_benchmark import read, write
from ask_competitor_score import ask_grades, aster_texts, metric_rows, title_equivalence


def compare(run, cases, directories):
    texts = aster_texts(run) if cases[0]["suite"] == "aster" else {}
    grades = {name: ask_grades(run, cases, texts, folder=folder) for name, folder in directories.items()}
    result = {"scores": {name: metric_rows(cases, rows) for name, rows in grades.items()}, "cases": grades}
    if cases[0]["type"] == "document_name":
        result["title_equivalence"] = title_equivalence(run, cases, grades)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    manifest = read(args.run / "scores/runnable.json")
    rows = manifest["cases"]
    titles = compare(args.run, [c for c in rows if c["type"] == "document_name"], {
        "baseline": "ask-harbour-pilot", "exact_indexed": "ask-harbour-exact-indexed",
    })
    aster = compare(args.run, [c for c in rows if c["suite"] == "aster"], {
        "baseline": "ask-aster-pilot", "expanded_citation_ids": "ask-aster-citation-current",
    })
    write(args.out, {"manifest_sha256": manifest["sha256"], "titles": titles, "aster": aster})
    print({key: value["scores"] for key, value in (("titles", titles), ("aster", aster))})
