"""Compare within-opinion rerankers on identical authorized candidate sets."""
from __future__ import annotations

import argparse
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from app.db.connection import connect
from app.db.firm_context import use_firm
from app.documents.opinions import Opinion
from app.grounding import Source
from app.grounding.verify import rank_candidates
from app.km import decisions
from app.km.answer import gather_evidence
from app.km.evidence import passage_block
from app.km.intent import asks_about_reasoning
from ask_competitor_benchmark import read, write
from ask_phase2 import FIRMS, verify_fixture_database
from ask_public_rulings import flat

_DISPOSITION = re.compile(r"\b(?:dispos\w*|outcome|orders?|allow\w*|dismiss\w*|remand\w*|affirm\w*|costs)\b", re.I)


def focus(question, row):
    """Give the reranker the most topically relevant sentence and nearby context."""
    text = row["text"]
    hit = rank_candidates(question, [Source(row["chunk_id"], row["document_id"], "", text)], 1)
    if not hit:
        return row
    _, start, end, _ = hit[0]
    return {**row, "text": text[max(0, start - 200):max(end, start + 470)]}


def select(scored, limit, per_doc, *, distinct_pages=False):
    counts, pages, deferred, chosen = Counter(), set(), [], []
    for hit in scored:
        key = hit["document_id"], hit["page_number"]
        if distinct_pages and key in pages:
            deferred.append(hit)
        elif counts[key[0]] < per_doc:
            chosen.append(hit)
            counts[key[0]] += 1
            pages.add(key)
        if len(chosen) == limit:
            return chosen
    for hit in deferred:
        document = hit["document_id"]
        if counts[document] < per_doc:
            chosen.append(hit)
            counts[document] += 1
        if len(chosen) == limit:
            break
    return chosen


def measure(suite, cases, *, disposition_trial=False, lexical_coverage=False):
    verify_fixture_database()
    firm, reader = FIRMS[suite]
    active = ContextVar("rank_trials")
    original = decisions.rank_passages
    fetch = decisions._fetch

    def coverage(conn, sql, params):
        if "AS lexical_rank" in sql:
            changes = (
                ("to_tsquery('english', %(tsq)s) AS terms",
                 "to_tsquery('english', %(tsq)s) AS terms, "
                 "tsvector_to_array(to_tsvector('simple', %(tsq)s)) AS query_words"),
                ("ORDER BY _lex DESC, chunk_index) AS lexical_rank",
                 "ORDER BY _covered DESC, _lex DESC, chunk_index) AS lexical_rank"),
                ("ts_rank_cd(c.tsv, q.terms, 32) AS _lex",
                 "cardinality(ARRAY(SELECT token FROM unnest(q.query_words) AS token "
                 "WHERE token = ANY(tsvector_to_array(c.tsv)))) AS _covered, "
                 "ts_rank_cd(c.tsv, q.terms, 32) AS _lex"),
            )
            for old, new in changes:
                if sql.count(old) != 1:
                    raise ValueError("The production opinion query changed. Update the lexical coverage trial.")
                sql = sql.replace(old, new, 1)
        return fetch(conn, sql, params)

    def rank(question, rows, *, limit, per_doc, ce_chars):
        record = active.get()
        meta = {row["chunk_id"]: row for row in rows}
        prefix = original(question, [dict(row) for row in rows], limit=len(rows), per_doc=len(rows), ce_chars=ce_chars)
        if disposition_trial:
            operative = [hit for hit in prefix if meta[hit["chunk_id"]]["decision_kind"] == "Operative order"]
            desired = operative[:2] if _DISPOSITION.search(question) and not asks_about_reasoning(question) else []
            ordered = desired + [hit for hit in prefix if hit not in desired]
            variants = {"operative_priority": select(ordered, limit, per_doc),
                        "no_document_cap": select(prefix, limit, limit),
                        "operative_no_cap": select(ordered, limit, limit)}
        else:
            windows = original(question, [focus(question, row) for row in rows],
                               limit=len(rows), per_doc=len(rows), ce_chars=ce_chars)
            variants = {"distinct_pages": select(prefix, limit, per_doc, distinct_pages=True),
                        "focused_windows": select(windows, limit, per_doc),
                        "focused_distinct_pages": select(windows, limit, per_doc, distinct_pages=True)}
        for name, hits in variants.items():
            record.setdefault(name, [])
            for hit in hits:
                src = meta[hit["chunk_id"]]
                label = Opinion(src["opinion_role"], src["opinion_author"]).label
                section = " · ".join(dict.fromkeys(v for v in (label, src["decision_kind"], hit["section_title"]) if v))
                record[name].append({**hit, "text": src["text"], "deciding_role": label, "section_title": section})
        return select(prefix, limit, per_doc)

    def check(case):
        trace = {}
        token = active.set(trace)
        start = time.perf_counter()
        try:
            with use_firm(firm), connect() as conn:
                gathered = gather_evidence(conn, case["question"], reader, case.get("scope"))
        finally:
            active.reset(token)

        def match(passages):
            context = replace(gathered, passages=passages).context()[0]
            for hit in passages:
                if hit["document_id"] not in case["gold_ids"]:
                    continue
                block = passage_block(hit)
                if block in context and any(hit["page_number"] == page and re.search(pattern, flat(block.split("\n", 1)[1]))
                                            for page, pattern in case["page_patterns"]):
                    return True
            return False

        return {"id": case["id"], "role": case["role"], "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
                "current": match(gathered.passages),
                **{name: match(passages) for name, passages in trace.items()}}

    if lexical_coverage:
        with patch.object(decisions, "_fetch", coverage), ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(check, cases))
    with patch.object(decisions, "rank_passages", rank), ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(check, cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("independent-judgment", "bulk-judgment"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument("--disposition-trial", action="store_true")
    variants.add_argument("--lexical-coverage-trial", action="store_true")
    args = parser.parse_args()
    manifest = read(args.root / "manifest.json")
    rows = measure(args.suite, manifest["cases"], disposition_trial=args.disposition_trial,
                   lexical_coverage=args.lexical_coverage_trial)
    if args.lexical_coverage_trial:
        for row in rows:
            row["lexical_coverage"] = row.pop("current")
    keys = {key for row in rows for key, value in row.items() if type(value) is bool}
    summary = {key: sum(row.get(key, False) for row in rows) for key in sorted(keys)}
    write(args.out, {"manifest": manifest["sha256"], "cases": len(rows), "summary": summary, "rows": rows})
    print(summary)
