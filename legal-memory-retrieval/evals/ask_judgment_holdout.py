"""Evaluate three full Supreme Court PDFs held out from the APTEL experiment."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from subprocess import check_output
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import app
from app.api.routers import answers as router
from app.config import settings
from ask_competitor_api import api_call
from ask_competitor_benchmark import normalize_ask_public, read, score_public, write
from ask_competitor_public import write_blind_packet
from ask_next_variants import court_opinion_bounds, use_variant
from ask_public_rulings import seed


FIRM = "FIRM-REVIEW-HOLDOUT"
MEMBER = "MEM-95101"
SOURCES = (
    ("22-451_7m58", "DOC-95101", "MTR-95101", "No. 22-451", "Loper Bright Enterprises v. Raimondo"),
    ("22-1008_1b82", "DOC-95102", "MTR-95102", "No. 22-1008", "Corner Post v. Board of Governors"),
    ("22-859_1924", "DOC-95103", "MTR-95103", "No. 22-859", "SEC v. Jarkesy"),
)
URL = "https://www.supremecourt.gov/opinions/23pdf/{}.pdf"
QUESTIONS = (
    ("loper-deference", "In Loper Bright, can judges defer to an agency's interpretation simply because the statute is ambiguous?",
     "DOC-95101", ((43, r"may not defer to an agency interpretation .*? simply because a statute is ambiguous"),)),
    ("loper-stare-decisis", "Did Loper Bright reopen prior holdings that had relied on the old deference framework?",
     "DOC-95101", ((42, r"we do not call into question prior cases that relied on the chevron framework"),)),
    ("loper-disposition", "What did the U.S. Supreme Court do with the two circuit judgments in Loper Bright?",
     "DOC-95101", ((43, r"their judgments are vacated, and the cases are remanded"),)),
    ("corner-accrual", "What starts the six-year clock on an APA challenge under the Supreme Court's holding in Corner Post?",
     "DOC-95102", ((6, r"when the plaintiff is injured by final agency action"), (28, r"until the plaintiff is injured by final agency action"))),
    ("corner-vacatur", "Did the Court's majority in Corner Post decide that vacatur was an available APA remedy?",
     "DOC-95102", ((11, r"assume without deciding that vacatur is available"),)),
    ("corner-remand", "Did the Supreme Court affirm the Eighth Circuit in Corner Post, and what happened to the case next?",
     "DOC-95102", ((28, r"reverse the eighth circuit’s judgment .*? remand the case"),)),
    ("jarkesy-jury", "Which tribunal and form of trial did the Court say Jarkesy and Patriot28 were entitled to?",
     "DOC-95103", ((32, r"entitled to a jury trial in an article iii court"),)),
    ("jarkesy-nondelegation", "Did the Supreme Court decide the nondelegation and removal issues in SEC v. Jarkesy?",
     "DOC-95103", ((12, r"we do not reach the nondelegation or removal is-\s*sues"), (32, r"we do not reach the remaining consti-\s*tutional issues"))),
    ("jarkesy-disposition", "What disposition did the Supreme Court enter in SEC v. Jarkesy?",
     "DOC-95103", ((32, r"fifth circuit is affirmed, and the case is remanded"),)),
)


def run(root: Path, variants: list[str]):
    if settings.auth_enabled or "127.0.0.1:55439/ask_bench" not in settings.database_url:
        raise SystemExit("Use the disposable local ask_bench database with fixture authentication.")
    sources = [(*row, URL.format(row[0])) for row in SOURCES]
    seed(root / "sources", firm=FIRM, member=MEMBER, firm_slug="ask-judgment-holdout",
         client="CLI-JUDGMENT-HOLDOUT", sources=sources, questions=QUESTIONS,
         practice_area="Administrative law", matter_type="Appeal", court="U.S. Supreme Court")
    cases = [{"id": key, "question": question, "gold_ids": [doc],
              "gold_pages": sorted({page for page, _ in signals})}
             for key, question, doc, signals in QUESTIONS]
    bounds = {}
    if "opinion-tail" in variants:
        for doc in documents_at(root):
            pages = doc["text"].split("\f")
            if opinion := court_opinion_bounds(pages):
                bounds[doc["id"]] = opinion
    for variant in variants:
        def call(case):
            row = api_call(TestClient(app, raise_server_exceptions=False), case, MEMBER, None)
            print(variant, case["id"], (row["final"] or {}).get("status", row["http_status"]), flush=True)
            return case["id"], row

        with ExitStack() as stack:
            if variant == "opinion-tail":
                stack.enter_context(use_variant("judicial", opinion_bounds=bounds))
            else:
                stack.enter_context(use_variant(variant))
            for key in ("_remember", "_drop_saved", "_store", "_limit"):
                stack.enter_context(patch.object(router, key, return_value=None))
            executor = stack.enter_context(ThreadPoolExecutor(max_workers=3))
            raw = dict(executor.map(call, cases))
        write(root / f"{variant}-responses.json", raw)


def documents_at(root: Path):
    return [{"id": doc, "text": check_output(
        ["pdftotext", "-layout", str(root / "sources" / f"{slug}.pdf"), "-"], text=True)}
        for slug, doc, *_ in SOURCES]


def score(root: Path, variants: list[str], peers: list[str]):
    cases = [{"id": key, "question": question, "gold_ids": [doc],
              "gold_pages": sorted({page for page, _ in signals})}
             for key, question, doc, signals in QUESTIONS]
    patterns = {key: signals for key, _, _, signals in QUESTIONS}
    documents = documents_at(root)
    available, checks, summary = {}, {}, {}
    for variant in variants:
        raw = read(root / f"{variant}-responses.json")
        final = {key: {**row["final"], "http_status": row["http_status"]} for key, row in raw.items() if row["final"]}
        available[variant] = normalize_ask_public({variant: final}, variant)
    for peer in peers:
        available[peer] = read(root / f"{peer}-normalized.json")
    for variant, outputs in available.items():
        rows = score_public(cases, outputs, documents, patterns)
        checks[variant] = {row["id"]: row for row in rows}
        summary[variant] = {metric: sum(bool(row.get(metric)) for row in rows)
                            for metric in ("available", "correct_document", "gold_page", "gold_page_exact_quote",
                                           "gold_pattern_in_quote")}
        write(root / "scores" / f"{variant}-deterministic.json", rows)
    write(root / "scores" / "deterministic.json", summary)
    write_blind_packet(root, cases, documents, patterns, available, checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    variants = ["current", "bounded", "judicial"]
    parser.add_argument("--variants", nargs="+", choices=[*variants, "opinion-tail"], default=variants)
    parser.add_argument("--peers", nargs="+", choices=("codex", "claude"), default=[])
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    if not args.score_only:
        run(args.out, args.variants)
    score(args.out, args.variants, args.peers)
