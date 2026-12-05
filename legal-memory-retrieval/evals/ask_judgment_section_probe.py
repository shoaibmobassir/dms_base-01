"""Compare PDF-tail and opinion-tail page recall. This does not run the writer."""
from __future__ import annotations

import argparse
from pathlib import Path
from subprocess import check_output

from ask_competitor_benchmark import write
from ask_judgment_holdout import QUESTIONS, SOURCES
from ask_next_variants import court_opinion_bounds


def measure(sources: Path):
    bounds = {}
    for slug, doc, *_ in SOURCES:
        raw = check_output(["pdftotext", "-layout", str(sources / f"{slug}.pdf"), "-"], text=True)
        pages = [page for page in raw.split("\f") if page.strip()]
        opinion = court_opinion_bounds(pages)
        if opinion is None:
            raise ValueError(f"{slug} does not contain a contiguous, labeled opinion of the Court")
        bounds[doc] = {
            "opinion_of_the_court": list(opinion),
            "file_tail": [len(pages) - 1, len(pages)],
            "opinion_tail": list(range(max(opinion[0], opinion[1] - 1), opinion[1] + 1)),
        }
    rows = []
    for key, _, doc, patterns in QUESTIONS:
        gold = {page for page, _ in patterns}
        scores = {name: bool(gold.intersection(bounds[doc][name])) for name in ("file_tail", "opinion_tail")}
        rows.append({"id": key, "document_id": doc, "gold_pages": sorted(gold), **scores})
    return {
        "opinion_bounds": bounds,
        "recall": {name: sum(row[name] for row in rows) for name in ("file_tail", "opinion_tail")},
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    write(args.out, measure(args.sources))
