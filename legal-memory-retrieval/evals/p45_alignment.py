"""Score section coverage and a frozen, hand-reviewed sample on the Codex clone."""

import argparse
import json
import random
import subprocess
from collections import defaultdict
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.km.history import _execution
from app.retrieval.version_timeline import VersionBlock, build_change_records

OUT = Path(__file__).with_name("version_history_2026-11-28")
BASE = "a90ea5ea"
PATH = "legal-memory-retrieval/app/retrieval/version_timeline.py"


def prior():
    import sys
    from types import ModuleType

    module = ModuleType("_p45_prior_alignment")
    sys.modules[module.__name__] = module
    exec(subprocess.check_output(["git", "show", f"{BASE}:{PATH}"], text=True), module.__dict__)
    return module


def load(conn):
    return conn.execute("""
        WITH roster AS (
            SELECT document_id FROM document_versions WHERE deleted_at IS NULL
            GROUP BY document_id HAVING count(*) >= 2 AND count(DISTINCT content_sha256) >= 2
        )
        SELECT d.document_id, d.title, v.version_number, v.version_status, v.created_at,
               b.section_id, b.section_title, b.text, b.text_hash, b.sequence, b.block_type
        FROM roster r JOIN documents d USING (document_id)
        JOIN document_versions v USING (document_id)
        LEFT JOIN document_blocks b ON b.version_id = v.version_id AND length(b.text) >= 24
          AND coalesce(b.block_type, '') NOT IN ('header', 'footer', 'page_number')
        WHERE v.deleted_at IS NULL
        ORDER BY d.document_id, v.version_number, b.sequence, b.block_id
    """).fetchall()


def run(conn, rows):
    old = prior()
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["document_id"]].append(row)
    results = {}
    for doc, group in grouped.items():
        candidate, baseline = [], []
        for row in group:
            if not row["text"]:
                continue
            values = {
                "version_number": row["version_number"],
                "version_status": row["version_status"] or "",
                "recorded_at": row["created_at"].isoformat(),
                "section_id": row["section_id"] or "",
                "text": row["text"],
                "text_hash": row["text_hash"],
            }
            if len(row["text"]) >= 80:
                baseline.append(old.VersionBlock(**values))
            if row["block_type"] != "heading":
                candidate.append(VersionBlock(**values, sequence=row["sequence"], heading=row["section_title"] or ""))
        clauses = build_change_records(candidate)
        results[doc] = (group[0]["title"], old.build_change_records(baseline),
                        clauses or _execution(conn, doc), bool(clauses))
    return results


def signature(a, b):
    return [a.version_number, a.text_hash, b.version_number, b.text_hash]


def pairs(records):
    for r in records:
        for left, right in zip(r.steps, r.steps[1:]):
            if " ".join(left.text.split()) != " ".join(right.text.split()):
                yield left, right


def sample(results):
    rng = random.Random(4517)
    groups = {"recovered": [], "existing": []}
    for doc, (title, baseline, candidate, _) in results.items():
        if not candidate:
            continue
        eligible = list(pairs(candidate))
        if not eligible:
            continue
        a, b = rng.choice(eligible)
        groups["existing" if baseline else "recovered"].append(
            {"document_id": doc, "title": title, "pair": signature(a, b),
             "sections": [a.section_id, b.section_id], "before": a.text, "after": b.text}
        )
    picked = []
    for arm, cohort in groups.items():
        n = min(len(cohort), 15 if arm == "recovered" else 30 - len(picked))
        picked.extend({"cohort": arm, **row} for row in rng.sample(cohort, n))
    return picked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--sample", action="store_true", help="Print the deterministic sample for review")
    args = parser.parse_args()
    with psycopg.connect(args.dsn, row_factory=dict_row) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            if conn.execute("SELECT current_database() AS name").fetchone()["name"] != "legal_memory_p45_codex":
                parser.error("Use legal_memory_p45_codex")
            results = run(conn, load(conn))
    counts = {
        "documents": len(results),
        "baseline_with_records": sum(bool(old) for _, old, _, _ in results.values()),
        "candidate_with_records": sum(bool(new) for _, _, new, _ in results.values()),
        "candidate_with_clause_records": sum(c for _, _, _, c in results.values()),
        "no_records": [doc for doc, (_, _, new, _) in results.items() if not new],
    }
    if args.sample:
        print(json.dumps({**counts, "sample": sample(results)}, indent=2))
        return
    audit = json.loads((OUT / "e5_hand_check.json").read_text())
    by_doc = {doc: {tuple(signature(a, b)) for a, b in pairs(new)}
              for doc, (_, _, new, _) in results.items()}
    counts["hand_checked"] = len(audit)
    counts["correct_chains"] = sum(row["same_clause"] and tuple(row["pair"]) in by_doc[row["document_id"]] for row in audit)
    counts["hand_check_errors"] = [row for row in audit if not row["same_clause"]
                                  or tuple(row["pair"]) not in by_doc[row["document_id"]]]
    result = json.dumps(counts, indent=2)
    (OUT / "e5_results.json").write_text(result + "\n")
    print(result)


if __name__ == "__main__":
    main()
