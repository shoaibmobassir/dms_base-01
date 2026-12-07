"""Assemble a beat-board report from a candidate's saved first-pass runs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ask_beat_board import AXES
from ask_competitor_benchmark import digest, normalize_ask_public, read, score_public, write
from ask_competitor_score import ask_grades, aster_texts, metric_rows, unavailable_harbour_references
from ask_phase2_score import absent_score, purpose_score
from ask_pilot_holdout import score as score_operations, score_peer
from ask_pilot_judgments import public_documents
from ask_public_rulings import QUESTIONS


def ask_outputs(folder, cases):
    rows = {}
    for case in cases:
        path = folder / f"{case['id']}.json"
        if path.exists():
            record = read(path)
            if record.get("final"):
                rows[case["id"]] = {**record["final"], "http_status": record.get("http_status")}
    return normalize_ask_public({"api": rows}, "api")


def exact_checks(cases, replies, documents, patterns):
    return {
        name: {r["id"]: r for r in score_public(cases, outputs, documents, patterns)}
        for name, outputs in replies.items()
    }


def judgments(run: Path, context: Path) -> dict:
    all_checks = {name: {} for name in ("ask", "codex", "claude")}
    comparative = set()
    verified_roles = []
    manifests = []
    contexts = {}
    for cohort in ("independent", "bulk"):
        folder = run / cohort
        manifest = read(folder / "manifest.json")
        cases = manifest["cases"]
        manifests.append(manifest["sha256"])
        sources = public_documents(folder, cohort=cohort + "-judgment")
        outputs = {"ask": ask_outputs(folder / "current", cases)}
        for peer in ("codex", "claude"):
            outputs[peer] = read(folder / f"{peer}.json")
        comparative.update({c["id"] for c in cases} & set(outputs["codex"]) & set(outputs["claude"]))
        results = exact_checks(cases, outputs, sources, {c["id"]: c["page_patterns"] for c in cases})
        for system, rows in results.items():
            all_checks[system].update(rows)
        scope = context / cohort
        if read(scope / "manifest.json")["sha256"] != manifest["sha256"]:
            raise ValueError(f"{cohort} writer context came from a different manifest")
        contexts[cohort] = read(scope / "scores/writer-context.json")
        guarded = {r["id"]: r["gold_in_writer_context"] for r in contexts[cohort]["deciding_passages"]["per_case"]}
        verified_roles.extend(guarded[c["id"]] for c in cases if c["role"] != "court")

    verdict_path = run / "blind-verdicts.json"
    verdicts = read(verdict_path) if verdict_path.exists() else {}
    labels = {"ask": "candidate", "codex": "codex", "claude": "claude", "previous": "previous"}
    axes = {
        key: {name: rows[label] for name, label in labels.items() if label in rows}
        for key, rows in verdicts.items()
    }
    if any(type(v.get(axis)) is not bool for rows in axes.values() for v in rows.values() for axis in AXES):
        raise ValueError("Blind-review verdicts must contain four boolean axes")
    blind_pairs = comparative & {key for key, rows in axes.items() if all(name in rows for name in all_checks)}
    return {
        "judgment_manifests": manifests,
        "judgment_writer_context": contexts,
        "judgment_blind_verdicts": axes,
        "judgment_exact_quote_counts": {
            name: {"quoted": sum(bool(row.get("gold_page_exact_quote")) for row in rows.values()),
                   "available": sum(row["available"] for row in rows.values())}
            for name, rows in all_checks.items()
        },
        "holdout_paired_judgments_exact": {
            name: {"compared": len(comparative),
                   "gold_page_exact_quote": sum(bool(rows[key].get("gold_page_exact_quote")) for key in comparative)}
            for name, rows in all_checks.items()
        },
        "holdout_paired_judgments_blind": {
            "current" if name == "ask" else name: {
                "compared": len(blind_pairs), "passed": sum(all(axes[key][name][axis] for axis in AXES) for key in blind_pairs)
            } for name in all_checks
        },
        "previous_ask_paired_blind": {
            "compared": sum("previous" in axes[key] for key in blind_pairs),
            "passed": sum(all((axes[key].get("previous") or {}).get(axis) is True for axis in AXES) for key in blind_pairs),
        },
        "claude_pending_judgments": len(all_checks["claude"]) - sum(r["available"] for r in all_checks["claude"].values()),
        "separate_opinion_context_diagnostics": {"cases": len(verified_roles), "guarded": sum(verified_roles),
                                                "flag_off": 7, "route_by_named_author": 8},
    }


def frozen(run: Path, reference: Path) -> dict:
    manifest = read(reference / "scores/runnable.json")
    cases = manifest["cases"]
    prior_score = reference / "scores/live-comparison.json"
    if prior_score.exists():
        saved = read(prior_score)
        if saved["manifest_sha256"] != manifest["sha256"]:
            raise ValueError("Harbour eligibility belongs to a different manifest")
        excluded = set(saved["eligible_harbour"]["excluded_case_ids"])
    else:
        excluded = set(unavailable_harbour_references(reference, cases))
    texts = aster_texts(reference)
    result = {"frozen_sha256": manifest["sha256"], "frozen_completed": 0}
    for suite in ("harbour", "aster", "public"):
        folder = run / "frozen" / suite
        if not (folder / "run-config.json").exists():
            continue
        config = read(folder / "run-config.json")
        if (config["manifest_sha256"] != manifest["sha256"] or not config.get("first_pass")
                or config["variant"] != "current" or not all(config["flags"].values())):
            raise ValueError(f"{suite} requires first-pass outputs from the frozen pilot configuration")
        picked = [c for c in cases if c["suite"] == suite and c["id"] not in excluded]
        if suite == "public":
            docs = [json.loads(line) for line in (reference / "public_sources.jsonl").read_text().splitlines()]
            replies = ask_outputs(folder, picked)
            patterns = {identifier: signals for identifier, _, _, signals in QUESTIONS}
            result["aptel"] = {"ask": score_public(picked, replies, docs, patterns), "run_config": config}
            if (folder / "ask-blind-verdicts.json").exists():
                result["aptel"]["blind_ask"] = read(folder / "ask-blind-verdicts.json")
        else:
            result[suite] = {**metric_rows(picked, ask_grades(run / "frozen", picked, texts, folder=suite)),
                             "run_config": config}
        if (folder / "summary.json").exists():
            result["frozen_completed"] += read(folder / "summary.json")["finished"]
    return result


def gates(run):
    result = {}
    for suite in ("purpose", "absent"):
        folder = run / "gate" / suite
        if not (folder / "manifest.json").exists():
            continue
        manifest = read(folder / "manifest.json")
        if suite == "purpose":
            scored = purpose_score(folder, manifest["cases"], manifest)
            result["gate_purpose"] = scored["summary"]["current"]
            found = {row["id"] for row in scored["per_case"]["current"] if row["rank"] is not None}
            result["gate_false_hides"] = [c["id"] for c in manifest["cases"] if c["id"] not in found]
        else:
            result["gate_absent"] = absent_score(folder, manifest["cases"])["summary"]["current"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--frozen-reference", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    operations = args.run / "operations"
    scored = score_operations(operations)
    public = judgments(args.run, args.context)
    report = {
        **public, **frozen(args.run, args.frozen_reference), **gates(args.run),
        "holdout_ops": scored["groups"], "holdout_ops_failures": scored["failures"],
        "holdout_ops_peers": {peer: score_peer(operations, peer) for peer in ("codex", "claude")},
        "holdout_sha256": digest([read(operations / "manifest.json")["sha256"], *public["judgment_manifests"]]),
        "holdout_ask_completed": sum(g.get("completed", 0) for g in scored["groups"].values())
        + public["judgment_exact_quote_counts"]["ask"]["available"],
    }
    write(args.out, report)


if __name__ == "__main__":
    main()
