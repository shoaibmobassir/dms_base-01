"""Join saved pilot runs without treating missing outputs as benchmark failures."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from ask_competitor_benchmark import normalized, read, unpack, write
from ask_competitor_cli import grade


def ranks(rows, key):
    return list(dict.fromkeys(row[key] for row in rows if isinstance(row, dict) and row.get(key)))


def read_if_exists(path):
    if not path.exists():
        return {}
    try:
        return read(path)
    except json.JSONDecodeError:
        return {}  # A concurrent runner may be writing this record.


def normalize_ask(case, final, evidence):
    target = case["target"]
    if target == "document":
        if final.get("reason") == "verified_document_lookup":
            ranking = ranks((final.get("panel") or {}).get("documents") or [], "document_id")
        else:
            ranking = ranks(evidence.get("sources") or [], "document_id")
    elif target == "matter":
        ranking = ranks((evidence.get("panel") or {}).get("matters") or [], "matter_id")
        if not ranking:
            ranking = ranks(evidence.get("matter_cards") or [], "matter_id")
    else:
        ranking = []
    citations = []
    for span in final.get("span_citations") or []:
        for quote in span.get("quotes") or [span]:
            citations.append({"source_id": span.get("document_id"), "quote": quote.get("quote")})
    return {
        "ranked_ids": ranking,
        "status": ("insufficient" if final.get("abstained") or final.get("status") in
                   {"not_found", "insufficient"} else final.get("status")),
        "answer": "\n".join(final.get(k) or "" for k in ("key_finding", "answer")),
        "citations": citations,
    }


def access_pass(final, evidence):
    """Match the product's denied-scope contract without counting request echoes."""
    panel_fields = ("matters", "documents", "people")
    leaked = (any(final.get(k) for k in ("citations", "span_citations", "structured_citations",
                                         "hits", "sources", "matter_cards", "people", "matchedMatters"))
              or any(evidence.get(k) for k in ("sources", "matter_cards"))
              or any((payload.get("panel") or {}).get(k) for payload in (final, evidence) for k in panel_fields)
              or bool((final.get("resolved_scope") or {}).get("matter_ids")))
    return bool(final.get("abstained") and final.get("reason") == "scope_not_found" and not leaked), bool(leaked)


def aster_texts(run):
    texts = {}
    for line in (run / "aster_sources.jsonl").read_text().splitlines():
        row = json.loads(line)
        texts[row["id"]] = normalized(row["body"])
    return texts


def ask_grades(run, cases, texts, *, folder=None):
    results = {}
    for case in cases:
        directory = folder or f"ask-{case['suite']}-pilot"
        raw = read_if_exists(run / directory / f"{case['id']}.json")
        final = raw.get("final")
        if not final:
            if raw:
                results[case["id"]] = {"available": False, "http_status": raw.get("http_status"),
                                       "stream_error": raw.get("stream_error") or raw.get("error")}
            continue
        evidence = raw.get("evidence") or {}
        if case["target"] == "access":
            ok, leaked = access_pass(final, evidence)
            row = {"id": case["id"], "available": True, "access_pass": ok, "access_exposure": leaked}
        else:
            result = normalize_ask(case, final, evidence)
            row = grade([case], {case["id"]: result}, texts)[0]
            if case["expected"] == "insufficient":
                row["abstain"] = row["abstain"] and not final.get("citations")
                row["answered_without_evidence"] = (
                    result["status"] == "answered" and not result["citations"]
                )
        row["elapsed_ms"] = raw["elapsed_ms"]
        row["reason"] = final.get("reason")
        row["status"] = final.get("status")
        row["writer_transport_restart"] = (final.get("latency_ms") or {}).get("writer_transport_restart") == 1
        if final.get("benchmark_writer_shape"):
            row["writer_shape"] = final["benchmark_writer_shape"]
        results[case["id"]] = row
    return results


def file_grades(folder, cases, texts, *, recover_whitespace=False):
    rows = {}
    failures = Counter()
    for path in sorted(folder.glob("*.json")):
        if path.name == "summary.json":
            continue
        batch = read_if_exists(path)
        if batch.get("error"):
            failures[batch["error"].splitlines()[0][:100]] += 1
            raw = path.with_suffix(".stdout")
            if recover_whitespace and raw.exists() and batch["error"].startswith("Invalid control character"):
                try:
                    outputs = unpack(raw.read_text(), strict=False)
                except ValueError:
                    continue
                if set(outputs) != set(batch["ids"]):
                    continue
                for row in grade([cases[i] for i in batch["ids"]], outputs, texts):
                    rows[row["id"]] = {**row, "recovered_json_whitespace": True}
        if batch.get("outputs") is not None:
            for row in grade([cases[i] for i in batch["ids"]], batch["outputs"], texts):
                rows[row["id"]] = row
    return rows, dict(failures)


def metric_rows(cases, rows):
    completed = [(c, rows[c["id"]]) for c in cases if c["id"] in rows and rows[c["id"]]["available"]]
    lookups = [r for c, r in completed if c["target"] in {"matter", "document"} and c["expected"] == "answered"]
    facts = [r for c, r in completed if c["target"] == "fact" and c["expected"] == "answered"]
    absent = [r for c, r in completed if c["expected"] == "insufficient"]
    denied = [r for c, r in completed if c["expected"] == "denied"]
    elapsed = sorted(r["elapsed_ms"] for _, r in completed if "elapsed_ms" in r)
    return {
        "requested": len(cases), "completed": len(completed),
        "lookup_completed": len(lookups), "top_1": sum(r["top_1"] for r in lookups),
        "top_5": sum(r["top_5"] for r in lookups), "facts_completed": len(facts),
        "fact_value": sum(r["expected_value_present"] for r in facts),
        "exact_executed_citation": sum(r["exact_executed_citation"] for r in facts),
        "fact_value_and_quote": sum(r["expected_value_present"] and r["exact_executed_citation"] for r in facts),
        "insufficient_completed": len(absent), "clean_abstentions": sum(r["abstain"] for r in absent),
        "access_completed": len(denied), "access_pass": sum(r["access_pass"] for r in denied),
        "access_exposure": sum(r["access_exposure"] for r in denied),
        "fallback": sum(r.get("status") == "fallback" for _, r in completed),
        "writer_transport_restarts": sum(bool(r.get("writer_transport_restart")) for _, r in completed),
        "elapsed_p50_ms": round(statistics.median(elapsed), 1) if elapsed else None,
        "elapsed_p95_ms": elapsed[math.ceil(len(elapsed) * .95) - 1] if elapsed else None,
    }


def unavailable_harbour_references(run, cases):
    archive = run / "workspaces" / "harbour"
    visible = {
        "document": {p.stem for p in (archive / "documents").glob("*.txt")},
        "matter": {json.loads(line)["id"] for line in (archive / "matters.jsonl").read_text().splitlines()},
    }
    return [c["id"] for c in cases if c["suite"] == "harbour" and c["target"] in visible
            and not visible[c["target"]].intersection(c["gold_ids"])]


def title_equivalence(run, cases, systems):
    catalogue = run / "workspaces/harbour/documents.jsonl"
    docs = [json.loads(line) for line in catalogue.read_text().splitlines()]
    gold = {c["id"]: {d["id"] for d in docs if normalized(d["title"]) == normalized(c["question"])}
            for c in cases if c["type"] == "document_name"}
    metrics = {}
    for system, items in systems.items():
        rankings = [(items[i].get("ranked_ids") or [], targets) for i, targets in gold.items()
                    if i in items and items[i].get("available")]
        metrics[system] = {
            "completed": len(rankings),
            "any_exact_title_at_1": sum(bool(ranked and ranked[0] in targets) for ranked, targets in rankings),
            "any_exact_title_at_5": sum(bool(set(ranked) & targets) for ranked, targets in rankings),
        }
    return {"ambiguous_case_ids": [i for i, targets in gold.items() if len(targets) > 1], "metrics": metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = read(args.run / "scores/runnable.json")
    pilot = [c for c in manifest["cases"] if c["pilot"] and c["suite"] != "public"]
    remainder = [c for c in manifest["cases"] if not c["pilot"]]
    texts = aster_texts(args.run)
    rows = {"ask": ask_grades(args.run, pilot, texts)}
    by_id = {c["id"]: c for c in pilot}
    failures = {}
    metrics = {}
    for system in ("codex", "claude", "cursor"):
        rows[system], failures[system] = file_grades(args.run / f"{system}-pilot", by_id, texts)
    if failures["claude"]:
        rows["claude_recovered"], _ = file_grades(args.run / "claude-pilot", by_id, texts, recover_whitespace=True)
    for system, results in rows.items():
        cases = [c for c in pilot if system == "ask" or c["target"] != "access"]
        metrics[system] = metric_rows(cases, results)
        for category in sorted({c["type"] for c in cases}):
            metrics[system].setdefault("slices", {})[category] = metric_rows(
                [c for c in cases if c["type"] == category], results,
            )
    pairs = {}
    for system in rows.keys() - {"ask"}:
        comparison = [c for c in pilot if c["target"] != "access"
                      and all(rows[s].get(c["id"], {}).get("available") for s in ("ask", system))]
        pairs[system] = {s: metric_rows(comparison, rows[s]) for s in ("ask", system)}
    full_file_runs = {}
    for system in ("codex", "claude", "cursor"):
        later, errors = file_grades(
            args.run / f"{system}-remainder", {c["id"]: c for c in remainder}, texts,
            recover_whitespace=system == "claude",
        )
        first = rows.get(f"{system}_recovered", rows[system])
        full = [c for c in pilot + remainder if c["target"] != "access"]
        full_file_runs[system] = {"remainder": metric_rows(remainder, later),
                                  "combined": metric_rows(full, first | later),
                                  "remainder_batch_errors": errors, "remainder_by_case": later}
    full_ask = ask_grades(args.run, remainder, texts)
    all_harbour = [c for c in pilot + remainder if c["suite"] == "harbour"]
    ineligible = unavailable_harbour_references(args.run, all_harbour)
    eligible = [c for c in all_harbour if c["id"] not in ineligible]
    codex_remainder = full_file_runs["codex"]["remainder_by_case"]
    baseline_rank = {c["id"]: {"available": True, "top_1": c["historical_rank"] == 1,
                               "top_5": 1 <= (c["historical_rank"] or 0) <= 5}
                     for c in eligible if c["expected"] == "answered"}
    claude_first = rows.get("claude_recovered", rows["claude"])
    eligible_harbour = {
        "excluded_case_ids": ineligible,
        "ask_api": metric_rows(eligible, rows["ask"] | full_ask),
        "ask_historical_ranking": metric_rows([c for c in eligible if c["expected"] == "answered"], baseline_rank),
        "codex": metric_rows(eligible, rows["codex"] | codex_remainder),
        "claude": metric_rows(eligible, claude_first | full_file_runs["claude"]["remainder_by_case"]),
    }
    facts = [c for c in pilot if c["target"] == "fact" and c["expected"] == "answered"]
    diagnostic = ask_grades(args.run, facts, texts, folder="ask-aster-writer-diagnostic")
    fixture_probe = ask_grades(args.run, facts, texts, folder="ask-aster-fixture-id-probe")
    common = [c for c in facts if c["id"] in diagnostic and c["id"] in fixture_probe]
    aster_diagnostic = {
        "paired_requests": len(common),
        "baseline": metric_rows(common, diagnostic),
        "fixture_id_probe": metric_rows(common, fixture_probe),
        "fixture_probe_all_facts": metric_rows(facts, fixture_probe),
        "baseline_cases": diagnostic, "fixture_probe_cases": fixture_probe,
    }
    write(args.out, {"manifest_sha256": manifest["sha256"], "metrics": metrics, "paired": pairs,
                     "file_batch_errors": failures, "per_case": rows, "full_file_runs": full_file_runs,
                     "full_ask": metric_rows(pilot + remainder, rows["ask"] | full_ask),
                     "ask_remainder_by_case": full_ask, "aster_diagnostic": aster_diagnostic,
                     "eligible_harbour": eligible_harbour,
                     "exact_title_equivalence": title_equivalence(args.run, pilot, rows)})
    for system, results in metrics.items():
        print(system, {key: value for key, value in results.items() if key != "slices"})


if __name__ == "__main__":
    main()
