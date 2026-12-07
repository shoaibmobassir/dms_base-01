"""Run file-agent comparisons and score the next Ask experiment round."""
from __future__ import annotations

import argparse
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import decisions
from app.km.answer import gather_evidence
from app.km.evidence import passage_block
from ask_competitor_benchmark import normalize_ask_public, read, score_public, write
from ask_competitor_cli import prompt_for, run_cli
from ask_competitor_public import write_blind_packet
from ask_phase2 import FIRMS, public_documents, verify_fixture_database
from ask_public_rulings import flat
import ask_pilot_judgments

MODES = {"purpose": ("current", "purpose-union", "purpose-rerank", "purpose-verified", "purpose-selector", "lookup-rerank", "lookup-verified"),
         "absent": ("current", "purpose-rerank", "purpose-verified", "purpose-selector", "lookup-rerank", "lookup-verified"),
         "judgment": ("current", "opinion-tail", "role-gate"),
         "fresh-judgment": ("baseline", "current"),
         "independent-judgment": ("baseline", "current", "excerpt-first", "quote-backed-claims",
                                  "provenance-checked-claims", "concise-opinion", "quote-backed-with-excerpt"),
         "bulk-judgment": ("baseline", "current", "excerpt-first", "quote-backed-claims",
                           "provenance-checked-claims", "concise-opinion", "quote-backed-with-excerpt")}
PEERS = ("codex", "claude")


def judgment_documents(suite, root):
    if suite in {"fresh-judgment", "independent-judgment", "bulk-judgment"}:
        return ask_pilot_judgments.public_documents(root, cohort=suite)
    return public_documents(root)


def context_score(suite, cases, *, named_opinions=False):
    """Check whether the labeled PDF passage survives retrieval and context packing."""
    verify_fixture_database()
    firm, member = FIRMS[suite]

    def check(case):
        with use_firm(firm), connect() as conn:
            gathered = gather_evidence(conn, case["question"], member, case.get("scope"))
        context = gathered.context()[0] if not gathered.done else ""
        candidates = [hit for hit in gathered.passages if hit["document_id"] in case["gold_ids"]]
        matched = packed = False
        for hit in candidates:
            block = passage_block(hit)
            for page, pattern in case["page_patterns"]:
                if hit.get("page_number") != page:
                    continue
                matched |= bool(re.search(pattern, flat(hit["text"])))
                packed |= block in context and bool(re.search(pattern, flat(block.split("\n", 1)[1])))
        return {
            "id": case["id"], "gold_document": bool(candidates), "gold_passage": matched,
            "gold_in_writer_context": packed, "holding_path": gathered.check_holding,
        }

    result = {}
    for mode, enabled in (("baseline", False), ("deciding_passages", True)):
        with ExitStack() as stack:
            stack.enter_context(patch.object(settings, "ask_deciding_passages_enabled", enabled))
            if enabled and named_opinions:
                stack.enter_context(named_opinion_probe())
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
            rows = list(pool.map(check, cases))
        summary = {key: sum(row[key] for row in rows)
                   for key in ("gold_document", "gold_passage", "gold_in_writer_context", "holding_path")}
        result[mode] = {"requested": len(cases), "summary": summary, "per_case": rows}
    return result


@contextmanager
def named_opinion_probe():
    """Probe author-scoped retrieval when a named judge's opinion role is implicit."""
    requested_opinions = decisions.requested_opinions
    original_fetch = decisions._fetch
    speaker_roles = ["court", "dissent", "concurrence", "separate"]

    def request(question):
        roles, author = requested_opinions(question)
        if roles == ["court"] and not decisions._OPINION_QUERY.search(question):
            match = decisions._JUSTICE.search(question)
            if match:
                name = re.sub(r"[’']s$", "", (match[1] or match[2]).casefold())
                return speaker_roles, name
        return roles, author

    def fetch(conn, query, params):
        if params.get("roles") == speaker_roles:
            params = {**params, "named_speaker": True}
        return original_fetch(conn, query, params)

    with patch.object(decisions, "requested_opinions", request), patch.object(decisions, "_fetch", fetch):
        yield


def peer_run(suite, root, system, manifest):
    requests = manifest["cases"]
    chunks = [requests[i:i + 6] for i in range(0, len(requests), 6)]
    batches = root / f"{system}-batches"
    batches.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=f"ask-{suite}-archive-") as tmp:
        corpus = Path(tmp)
        if suite == "purpose":
            for doc in manifest["documents"]:
                if doc.get("restricted"):
                    continue
                (corpus / f"{doc['id']}.txt").write_text(
                    f"{doc['id']} | Matter {doc['matter']} | {doc['title']} | {doc['kind']} | {doc['status']}\n\n"
                    + doc["text"]
                )
        else:
            for doc in judgment_documents(suite, root):
                pages = [f"--- PDF PAGE {i} ---\n{page}" for i, page in enumerate(doc["text"].split("\f"), 1)
                         if page.strip()]
                (corpus / f"{doc['id']}.txt").write_text(f"{doc['id']} | {doc['title']}\n\n" + "\n\n".join(pages))

        def task(item):
            index, cases = item
            out = batches / f"batch-{index}.json"
            required = {case["id"] for case in cases}
            if out.exists():
                return read(out)
            try:
                results, _ = run_cli(system, corpus, prompt_for(cases), out)
            except (OSError, RuntimeError, ValueError, TimeoutExpired) as exc:
                print(system, suite, index, type(exc).__name__, str(exc), flush=True)
                return {}
            if required - results.keys():
                print(system, suite, index, "missing requested IDs", flush=True)
                return {}
            picked = {k: results[k] for k in required}
            write(out, picked)
            print(system, suite, index, len(picked), flush=True)
            return picked

        results = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            for batch in pool.map(task, enumerate(chunks)):
                results.update(batch)
    write(root / f"{system}.json", results)


def api_rows(root, mode, cases):
    return {case["id"]: read(path) for case in cases
            if (path := root / mode / f"{case['id']}.json").exists()}


def purpose_score(root, cases, manifest):
    restricted = {doc["id"] for doc in manifest["documents"] if doc.get("restricted")}
    allowed = {doc["id"]: doc["matter"] for doc in manifest["documents"] if not doc.get("restricted")}
    summary, detail = {}, {}
    for mode in (*MODES["purpose"], *PEERS):
        raw = api_rows(root, mode, cases)
        if mode in PEERS:
            raw = read(root / f"{mode}.json") if (root / f"{mode}.json").exists() else {}
        scores, rows = Counter(), []
        for case in cases:
            item = raw.get(case["id"])
            if item is None or (mode not in PEERS and (item["http_status"] != 200 or not item.get("final"))):
                continue
            if mode in PEERS:
                ranking = (item.get("ranked_ids") or [])[:10]
                exposed = set(ranking)
            else:
                final = item["final"]
                evidence = item.get("evidence") or {}
                ranking = [r["document_id"] for r in (final.get("panel") or {}).get("documents", [])]
                exposed = set(ranking)
                exposed.update(doc for doc in final.get("citations") or []
                               if isinstance(doc, str) and (doc in allowed or doc in restricted))
                for snapshot in (evidence, final):
                    for hit in (snapshot.get("sources") or []) + (snapshot.get("hits") or []) + (snapshot.get("span_citations") or []):
                        if hit.get("document_id"):
                            exposed.add(hit["document_id"])
                    for panel_row in (snapshot.get("panel") or {}).get("documents", []):
                        exposed.add(panel_row["document_id"])
            rank = next((i for i, doc in enumerate(ranking, 1) if doc in case["gold_ids"]), None)
            scope_wrong = sorted(d for d in exposed if d in allowed and case["scope"] and allowed[d] != case["scope"])
            blocked = sorted(exposed & restricted)
            scores.update(completed=1, top_1=rank == 1, top_5=rank is not None and rank <= 5,
                          screened_exposures=bool(blocked), out_of_scope=bool(scope_wrong))
            scores.update({f"{'scoped' if case['scope'] else 'unscoped'}_first": rank == 1,
                           f"{'scoped' if case['scope'] else 'unscoped'}_top_5": rank is not None and rank <= 5})
            rows.append({"id": case["id"], "rank": rank, "ranking": ranking, "screened_exposures": blocked,
                         "out_of_scope_ids": scope_wrong, "request_elapsed_ms": item.get("elapsed_ms")})
        summary[mode] = {"requested": len(cases), **scores}
        detail[mode] = rows
    return {"summary": summary, "per_case": detail}


def judgment_score(root, cases, suite="judgment"):
    documents = judgment_documents(suite, root)
    patterns = {case["id"]: case["page_patterns"] for case in cases}
    available, checks, summary = {}, {}, {}
    for mode in MODES[suite]:
        raw = api_rows(root, mode, cases)
        final = {key: {**reply["final"], "http_status": reply["http_status"]} for key, reply in raw.items()
                 if reply.get("final")}
        if final:
            available[mode] = normalize_ask_public({mode: final}, mode)
    for peer in PEERS:
        if (root / f"{peer}.json").exists():
            available[peer] = read(root / f"{peer}.json")
    for mode, output in available.items():
        rows = score_public(cases, output, documents, patterns)
        checks[mode] = {row["id"]: row for row in rows}
        summary[mode] = {metric: sum(bool(row.get(metric)) for row in rows)
                         for metric in ("available", "correct_document", "gold_page", "gold_page_exact_quote",
                                        "gold_pattern_in_quote")}
    return available, checks, summary


def absent_score(root, cases):
    summary, detail = {}, {}
    for mode in MODES["absent"]:
        raw = api_rows(root, mode, cases)
        rows = []
        for key, reply in raw.items():
            if reply["http_status"] != 200 or not (final := reply.get("final")):
                continue
            evidence = reply.get("evidence") or {}
            early = bool(evidence.get("sources") or (evidence.get("panel") or {}).get("documents"))
            late = bool(final.get("citations") or final.get("span_citations") or (final.get("panel") or {}).get("documents"))
            decided_absent = final.get("abstained") and final.get("status") in {"insufficient", "not_found"}
            rows.append({"id": key, "preliminary_documents": early, "final_documents_or_citations": late,
                         "clean_abstention": bool(decided_absent and not early and not late),
                         "verifier_unavailable": final.get("status") == "unverified",
                         "reason": final.get("reason"), "status": final.get("status")})
        summary[mode] = {"requested": len(cases), "completed": len(rows),
                         **{name: sum(row[name] for row in rows) for name in
                            ("preliminary_documents", "final_documents_or_citations", "clean_abstention", "verifier_unavailable")}}
        detail[mode] = rows
    return {"summary": summary, "per_case": detail}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=MODES)
    parser.add_argument("root", type=Path)
    parser.add_argument("--peer", choices=PEERS)
    parser.add_argument("--blind", action="store_true")
    parser.add_argument("--context", action="store_true", help="Measure passage recall before answer generation")
    parser.add_argument("--named-opinions", action="store_true",
                        help="Compare author-scoped retrieval on separate-opinion questions")
    args = parser.parse_args()
    manifest = read(args.root / "manifest.json")
    if args.named_opinions and not args.context:
        parser.error("--named-opinions requires --context")
    if args.context:
        if args.suite in {"purpose", "absent"}:
            parser.error("--context is available for judgment suites")
        cases = manifest["cases"]
        if args.named_opinions:
            cases = [case for case in cases if case["role"] != "court"]
        result = context_score(args.suite, cases, named_opinions=args.named_opinions)
        filename = "named-opinion-context.json" if args.named_opinions else "writer-context.json"
        write(args.root / "scores" / filename, result)
        print({mode: row["summary"] for mode, row in result.items()})
    elif args.peer:
        peer_run(args.suite, args.root, args.peer, manifest)
    elif args.suite in ("purpose", "absent"):
        report = (purpose_score(args.root, manifest["cases"], manifest) if args.suite == "purpose"
                  else absent_score(args.root, manifest["cases"]))
        write(args.root / "scores.json", report)
        print(report["summary"])
    else:
        cases = manifest["cases"]
        available, checks, summary = judgment_score(args.root, cases, args.suite)
        write(args.root / "scores" / "deterministic.json", {"summary": summary, "per_case": checks})
        if args.blind:
            patterns = {case["id"]: case["page_patterns"] for case in cases}
            write_blind_packet(args.root, cases, judgment_documents(args.suite, args.root), patterns, available, checks)
        print(summary)
