"""Run the Ask the Firm evidence benchmark on a disposable, migrated Postgres database."""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import answer, decisions, passages
from app.retrieval.engine_v2 import _get_embedder
from ask_decisions_probe import combine, lookup, normalize, INTENT

DATA = json.loads(Path(__file__).with_name("ask_decisions_cases.json").read_text())
FIRM = "FIRM-00001"
MEMBER = "MEM-92001"
HIDDEN = {"DOC-92016", "DOC-92017", "DOC-92018"}
MODES = ("baseline", "normalize", "indexed", "hybrid-indexed", "strong-blend", "production")
GOLD_TEXT = {row[0]: row[3] for row in DATA["documents"]}


def doc_id(key):
    return f"DOC-92{int(key):03}"


def vector(value):
    return "[" + ",".join(f"{x:.7f}" for x in value) + "]"


def seed(noise):
    """Use production indexes, constraints and ACL triggers with synthetic documents."""
    with use_firm(FIRM), connect("system") as conn:
        if not conn.info.dbname.startswith("ask_bench"):
            raise SystemExit("Seeding requires a disposable database named ask_bench*")
        conn.execute("DELETE FROM chunks WHERE document_id LIKE 'DOC-92___' OR document_id LIKE 'BENCH-%'")
        conn.execute("DELETE FROM documents WHERE document_id LIKE 'DOC-92___' OR document_id LIKE 'BENCH-%'")
        conn.execute("DELETE FROM matters WHERE matter_id LIKE 'MTR-2092-A%'")
        conn.execute(
            "INSERT INTO firms (firm_id,slug,name) VALUES ('FIRM-BENCH-OTHER','bench-other','Other Benchmark Firm') "
            "ON CONFLICT DO NOTHING"
        )
        for member, name in [(MEMBER, "Benchmark Reader"), ("MEM-92002", "Benchmark Insider")]:
            conn.execute("INSERT INTO members (member_id,name,role) VALUES (%s,%s,'Associate') ON CONFLICT DO NOTHING",
                         (member, name))
        for firm in (FIRM, "FIRM-BENCH-OTHER"):
            conn.execute("INSERT INTO clients (client_id, name, firm_id) VALUES (%s,'Benchmark Client',%s) "
                         "ON CONFLICT DO NOTHING", ("CLI-" + firm, firm))
        matters = {}
        for record in DATA["documents"]:
            matters.setdefault(record[1], (record[0], record[4] if len(record) == 5 else None))
        for title, (key, visibility) in matters.items():
            mid = f"MTR-2092-{key}"
            firm = "FIRM-BENCH-OTHER" if visibility == "tenant" else FIRM
            conn.execute(
                "INSERT INTO matters (matter_id,matter_code,title,client_id,practice_area,matter_type,firm_id) "
                "VALUES (%s,%s,%s,%s,'Disputes','Arbitration',%s) ON CONFLICT DO NOTHING",
                (mid, mid, title, "CLI-" + firm, firm),
            )
            conn.execute(
                "INSERT INTO permissions (matter_id,restricted,allowed_members,firm_id) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (matter_id) DO UPDATE SET restricted=EXCLUDED.restricted,allowed_members=EXCLUDED.allowed_members",
                (mid, visibility == "wall", ["MEM-92002"] if visibility == "wall" else [], firm),
            )
        conn.execute(
            """
            INSERT INTO matters (matter_id,matter_code,title,client_id,practice_area,matter_type)
            SELECT 'MTR-2092-A' || m, 'MTR-2092-A' || m, 'Archive File ' || m, %s, 'Disputes', 'Archive'
            FROM generate_series(0, (%s - 1) / 100) AS m
            ON CONFLICT DO NOTHING
            """,
            ("CLI-" + FIRM, noise),
        )
        conn.execute(
            """
            INSERT INTO permissions (matter_id)
            SELECT matter_id FROM matters WHERE matter_id LIKE 'MTR-2092-A%'
            ON CONFLICT DO NOTHING
            """
        )
        samples = [
            "The claimant submits that the flood was held to be a force majeure event under the access road clause.",
            "Force majeure events include flooding and access disruption. The agreement requires written notice of each event.",
            "Seasonal flooding and force majeure are disputed. The claimant denies the requirement to protect work.",
            "The respondent argued that the liquidated damages provision was enforceable and denied it was a penalty.",
            "We researched whether acceptance of rent waived forfeiture and whether the court may rule on the point.",
            "Counsel contended that the arbitration agreement survived termination of the supply contract.",
            "A draft discussed the limitation period for a latent defect and whether delivery started time running.",
            "Counsel argued that the rail embargo was held to be force majeure and asked for relief.",
            "The claimant argued the warehouse operator breached its duty to secure the loading bay.",
            "The submissions state that the demurrage claim was dismissed following a settlement waiver.",
            "Research asks if email correspondence may constitute valid service of a statutory notice.",
            "The board held a meeting on the leasing policy and reviewed annual service fees payable to vendors.",
            "The parties exchanged detailed correspondence about document retention and disclosure obligations.",
            "Review the balance sheets and the insurance documents attached to the quarterly reconciliation.",
            "The provider must give reasonable notice before deploying changes to the accounting service.",
            "The schedule contains technical specifications, milestone dates and a procurement register.",
            "Prior to closing, the directors shall execute the resolutions in the prescribed form.",
            "The register shows the work completed and the quality inspection procedures in place.",
            "The minutes record a dispute over late payments and an agreement to arrange a follow-up call.",
            "The debtor contests the valuation given to the equipment in the disclosure schedule.",
        ]
        encoded = _get_embedder().encode([d[3] for d in DATA["documents"]] + samples)
        for record, embedding in zip(DATA["documents"], encoded):
            key, matter, kind, text, *access = record
            visibility = access[0] if access else None
            firm = "FIRM-BENCH-OTHER" if visibility == "tenant" else FIRM
            mid = "MTR-2092-" + matters[matter][0]
            did = doc_id(key)
            conn.execute(
                "INSERT INTO documents (document_id,matter_id,matter_code,title,document_type,body,firm_id,visible_to) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (did, mid, mid, f"{kind} — {matter}", kind, text, firm,
                 ["MEM-92002"] if visibility == "private" else None),
            )
            conn.execute(
                "INSERT INTO chunks (chunk_id,document_id,matter_id,chunk_index,text,tsv,embedding,page_number,firm_id) "
                "VALUES (%s,%s,%s,0,%s,to_tsvector('english',%s),%s::vector,3,%s)",
                (did + "-C000", did, mid, text, text, vector(embedding), firm),
            )
        conn.execute(
            """
            INSERT INTO documents (document_id,matter_id,title,document_type,body)
            SELECT 'BENCH-' || n, 'MTR-2092-A' || ((n - 1) / 100), 'Archive File ' || n,
                (ARRAY['Statement of Claim','Research Memo','Client Email','Contract'])[1 + n %% 4],
                (%s::text[])[1 + n %% cardinality(%s::text[])]
            FROM generate_series(1,%s) AS n
            """,
            (samples, samples, noise),
        )
        conn.execute(
            """
            INSERT INTO chunks (chunk_id,document_id,matter_id,chunk_index,text,tsv,embedding,page_number)
            SELECT document_id || '-C' || part, document_id, matter_id, part, body || ' ' || qualifier,
                to_tsvector('english',body || ' ' || qualifier),
                CASE WHEN part=0 AND n <= 10000 THEN (%s::text[])[1 + n %% %s]::vector END, part + 1
            FROM documents
            CROSS JOIN LATERAL (SELECT substring(document_id, 7)::int AS n) a
            CROSS JOIN (VALUES (0,'Background and facts.'),(1,'The exhibit was submitted in evidence.'),
                               (2,'Please refer to the closing bundle.')) AS s(part, qualifier)
            WHERE document_id LIKE 'BENCH-%%'
            """,
            ([vector(x) for x in encoded[len(DATA["documents"]):]], len(samples)),
        )
        conn.execute("ANALYZE chunks")
        conn.execute("ANALYZE documents")


def _rank(hits, key):
    if key is None:
        return None
    document_id, text = doc_id(key), GOLD_TEXT[key]
    return next((i for i, hit in enumerate(hits, 1)
                 if hit["document_id"] == document_id and text in hit["text"]), None)


def evaluate(mode, question):
    scope = {"type": "matter", "value": question["scope"]} if question.get("scope") else None
    member = question.get("member", MEMBER)
    decision_lookup = decisions.decision_passages
    unscoped = answer._unscoped_passages
    used = []

    def prototype_lookup(conn, query, member_id, *, matter_ids=None):
        if mode == "strong-blend":
            return decision_lookup(conn, query, member_id, matter_ids=matter_ids)
        return lookup(conn, query, member_id, matter_ids=matter_ids, authority=True)

    def augment(conn, query, member_id):
        preferred = prototype_lookup(conn, query, member_id)
        used.extend(preferred)
        if mode == "indexed" and INTENT.search(query):
            return preferred[:12], {}
        original, timings = unscoped(conn, query, member_id)
        if mode == "strong-blend":
            return decisions.merge_decision_passages(preferred, original, limit=12, per_doc=3), timings
        return combine(preferred, original), timings

    def scoped_augment(conn, query, matter_ids, member_id, **kwargs):
        preferred = prototype_lookup(conn, query, member_id, matter_ids=matter_ids)
        used.extend(preferred)
        if mode == "indexed" and INTENT.search(query):
            return preferred[:12]
        original = passages.scoped_passages(conn, query, matter_ids, member_id, **kwargs)
        if mode == "strong-blend":
            return decisions.merge_decision_passages(
                preferred, original, limit=kwargs.get("limit", 14), per_doc=kwargs.get("per_doc", 4)
            )
        return combine(preferred, original)

    with use_firm(FIRM), connect() as conn, ExitStack() as stack:
        if mode != "production":
            stack.enter_context(patch.object(decisions, "decision_passages", return_value=[]))
        if mode == "baseline":
            stack.enter_context(patch.object(answer, "normalize_legal_spelling", lambda query: query))
        elif mode in {"normalize", "indexed", "hybrid-indexed"}:
            stack.enter_context(patch.object(answer, "normalize_legal_spelling", normalize))
        if mode in {"indexed", "hybrid-indexed", "strong-blend"}:
            stack.enter_context(patch.object(answer, "_unscoped_passages", augment))
            stack.enter_context(patch.object(answer, "_scoped_passages", scoped_augment))
        start = time.perf_counter()
        gathered = answer.gather_evidence(conn, question["q"], member, scope)
        context, _, _ = gathered.context()
        elapsed = (time.perf_counter() - start) * 1000
    primary = question.get("primary")
    rank = _rank(gathered.passages, primary)
    primary_text = GOLD_TEXT.get(primary)
    permitted_hidden = {doc_id("00016"), doc_id("00017")} if member == "MEM-92002" else set()
    forbidden = HIDDEN - permitted_hidden
    return {
        "id": question["id"],
        "slice": question["slice"],
        "ms": round(elapsed, 2),
        "rank": rank,
        "requires_evidence": primary is not None,
        "in_context": bool(primary_text and primary_text in context),
        "recall_at_12": (sum(_rank(gathered.passages[:12], k) is not None for k in question["gold"])
                         / len(question["gold"]) if question["gold"] else None),
        "leak": sorted((forbidden & {hit["document_id"] for hit in gathered.passages}) |
                       {did for did in forbidden if f"[{did}" in context}),
        "top": [hit["document_id"] for hit in gathered.passages[:5]],
        "probe_hits": len(used) or gathered.timings.get("engine", {}).get("decision_hits", 0),
        "scope": gathered.sc.kind,
        "engine": gathered.timings.get("engine", {}),
    }


def summary(rows):
    eligible = [row for row in rows if row["requires_evidence"]]
    times = sorted(row["ms"] for row in rows)
    return {
        "questions": len(rows), "answerable": len(eligible),
        "top1": sum(row["rank"] == 1 for row in eligible),
        "top5": sum((row["rank"] or 999) <= 5 for row in eligible),
        "in_context": sum(row["in_context"] for row in eligible),
        "recall_at_12": round(statistics.mean(row["recall_at_12"] for row in eligible), 3),
        "mrr": round(statistics.mean(1 / row["rank"] if row["rank"] else 0 for row in eligible), 3),
        "leaks": sum(bool(row["leak"]) for row in rows),
        "p50_ms": round(statistics.median(times), 1),
        "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 1),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, help="number of archive distractor documents (three passages each)")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=["baseline", "production"])
    parser.add_argument("--repeat", type=int, default=1, help="interleaved runs per question and mode")
    parser.add_argument("--check", action="store_true", help="apply the evidence and access regression gates")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.repeat < 1 or (args.seed is not None and args.seed < 0):
        parser.error("--repeat must be positive and --seed must be nonnegative")
    if args.check and "production" not in args.modes:
        parser.error("--check requires production in --modes")
    if args.seed is not None:
        seed(args.seed)

    # Warm process-local models and pools before measuring. Redis is disabled by the benchmark launcher.
    evaluate("baseline", DATA["questions"][0])
    with use_firm(FIRM), connect() as conn:
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM matters) AS matters, "
            "(SELECT count(*) FROM documents) AS documents, count(*) AS chunks, "
            "count(embedding) AS embedded_chunks FROM chunks"
        ).fetchone()
        postgres = conn.execute("SHOW server_version").fetchone()["server_version"]

    rows = {mode: [] for mode in args.modes}
    rng = random.Random(20261118)
    for trial in range(1, args.repeat + 1):
        for question in DATA["questions"]:
            order = list(args.modes)
            rng.shuffle(order)
            for mode in order:
                item = {**evaluate(mode, question), "trial": trial}
                rows[mode].append(item)
                print(trial, mode, item["id"], item["rank"], item["in_context"], item["ms"], flush=True)
    report = {"corpus": counts, "postgres": postgres, "reranker": settings.rerank_model,
              "unique_questions": len(DATA["questions"]), "trials_per_question": args.repeat,
              "summary": {mode: summary(items) for mode, items in rows.items()}, "rows": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))
    if args.check:
        regression_cases = {"flood-reported", "flood-negative", "flood-scope", "ld-typo", "embargo",
                            "negligence", "demurrage", "email", "screened-insider"}
        failed = {
            row["id"] for row in rows["production"]
            if (row["id"] in regression_cases and not row["in_context"])
            or row["leak"] or (row["id"] == "screened" and row["top"])
        }
        if failed:
            raise SystemExit("Evidence or access regression: " + ", ".join(sorted(failed)))


if __name__ == "__main__":
    main()
