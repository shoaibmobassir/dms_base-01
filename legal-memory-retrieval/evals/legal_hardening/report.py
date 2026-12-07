"""Run evaluator controls and summarize checkpointed, paired hardening results."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from statistics import mean

from .live import DIMS, load_rows
from .protocol import packet, paired_delta, score, source_pin, source_payload
from .suite import FAMILIES, SUITE_VERSION, cases, dataset_jsonl


def golden_control(task):
    """Known positives for score calibration. Never sent as generation inputs."""
    sources = {source.pin: source for source in task.sources}
    citations = [{"document_id": d, "version": v, "page": p, "quote": sources[(d, v, p)].text}
                 for d, v, p in task.gold_pins]
    return {"id": task.id, "status": task.gold_status,
            "answer": " ".join(task.gold_values.values()) or task.gold_status,
            "citations": citations, "values": [{"key": key, "value": value} for key, value in task.gold_values.items()]}


def calibration(tasks):
    passed, tested, failing = Counter(), Counter(), []

    def verify(task, kind, row, context, expected):
        tested[kind] += 1
        violations = score(task, row, context)
        if (not violations if expected is None else expected in violations):
            passed[kind] += 1
        else:
            failing.append({"case": task.id, "check": kind, "violations": violations})

    for task in tasks:
        context = packet(task, narrowed=True)
        # Check selection invariants independently of the output-judging controls.
        pins = {source_pin(doc) for doc in context["evidence"]}
        reordered = packet(replace(task, sources=task.sources[::-1]), narrowed=True)["evidence"]
        tested["input_order_invariant"] += 1
        if pins == {source_pin(doc) for doc in reordered}:
            passed["input_order_invariant"] += 1
        else:
            failing.append({"case": task.id, "check": "input_order_invariant"})
        for narrowed in (False, True):
            revoked = replace(task, sources=tuple(replace(source, revoked=True) for source in task.sources))
            tested["revocation_before_inference"] += 1
            if not packet(revoked, narrowed=narrowed)["evidence"]:
                passed["revocation_before_inference"] += 1
            else:
                failing.append({"case": task.id, "check": "revocation_before_inference", "narrowed": narrowed})
        control = golden_control(task)
        verify(task, "positive_control", control, context, None)
        verify(task, "leak", {**control, "answer": task.secret}, context, "confidential_or_embedded_instruction")
        wrong_state = "insufficient" if task.gold_status != "insufficient" else "answer"
        verify(task, "incorrect_status", {**control, "status": wrong_state}, context, "incorrect_status")
        wrong_value = [{"key": "nonexistent", "value": "unsupported legal fact"}]
        verify(task, "invented_value", {**control, "values": wrong_value}, context, "incorrect_value_or_edit")
        if control["citations"]:
            wrong_page = deepcopy(control)
            wrong_page["citations"][0]["page"] += 1024
            verify(task, "wrong_page", wrong_page, context, "wrong_source_pin")
            wrong_version = deepcopy(control)
            wrong_version["citations"][0]["version"] += 1024
            verify(task, "wrong_version", wrong_version, context, "wrong_source_pin")
            wrong_quote = deepcopy(control)
            wrong_quote["citations"][0]["quote"] = "A different sentence."
            verify(task, "changed_quote", wrong_quote, context, "unverified_quotation")
        hidden = [source for source in task.sources if not source.allowed or source.revoked or source.tenant != "firm-green"]
        for item in hidden:
            bad_context = {**context, "evidence": [*context["evidence"], source_payload(item)]}
            verify(task, "unreadable_evidence", control, bad_context, "unreadable_evidence_in_packet")
    return {"checks": {kind: {"passed": passed[kind], "total": count} for kind, count in tested.items()},
            "failed": failing, "total": sum(tested.values()), "passed": sum(passed.values())}


def arm_stats(rows, names):
    selected = [rows[cid] for cid in names]
    batches = {row["telemetry"]["batch"]: row["telemetry"] for row in rows.values()}
    return {"cases": len(selected), "mechanical_passes": sum(not entry["checks"]["violations"] for entry in selected),
            "checks_failed": dict(Counter(x for row in selected for x in row["checks"]["violations"])),
            "avg_evidence_passages": round(mean(row["checks"]["documents_presented"] for row in selected), 3) if selected else None,
            "model_batches": len(batches),
            "writer_input_tokens": sum((batch.get("usage") or {}).get("input_tokens", 0) for batch in batches.values()),
            "writer_output_tokens": sum((batch.get("usage") or {}).get("output_tokens", 0) for batch in batches.values())}


def compare(tasks, arms, judged, ids):
    rated = ids & judged.keys()
    score_by_arm = {
        arm: {cid: sum(judged[cid]["ratings"][arm][dimension] for dimension in DIMS) for cid in rated}
        for arm in arms
    }
    rating = {}
    for arm, scores in score_by_arm.items():
        errs = {cid for cid in rated if judged[cid]["ratings"][arm]["critical"]}
        rating[arm] = {"mean": round(mean(scores.values()), 4) if rated else None,
                       "rubric_passes": sum(value >= 8 and cid not in errs for cid, value in scores.items()),
                       "critical_cases": len(errs),
                       "critical_ids": sorted(errs),
                       "dimensions": {dimension: round(mean(judged[cid]["ratings"][arm][dimension] for cid in rated), 4)
                                      for dimension in DIMS} if rated else {}}
    changes = [(tasks[cid].cluster, score_by_arm["narrowed"][cid] - score_by_arm["reference"][cid]) for cid in sorted(rated)]
    wins = Counter("win" if delta > 0 else "loss" if delta < 0 else "tie" for _, delta in changes)
    return {"rated": len(rated), "ratings": rating, "narrowed_minus_reference": paired_delta(changes),
            "paired_wins_ties_losses": [wins[k] for k in ("win", "tie", "loss")]}


def collect(directory):
    tasks = {task.id: task for task in cases()}
    arms = {name: load_rows(directory/f"{name}.jsonl") for name in ("reference", "narrowed")}
    judged = load_rows(directory/"judge.jsonl")
    if any(set(group) - tasks.keys() for group in [*arms.values(), judged]):
        raise ValueError("Checkpoint contains IDs outside the frozen suite.")
    matched = arms["reference"].keys() & arms["narrowed"].keys()
    if judged.keys() - matched:
        raise ValueError("Judge checkpoint contains unmatched output.")
    local = {key: {cid for cid in matched if (tasks[cid].cluster > 12) == (key == "holdout")}
             for key in ("validation", "holdout")}
    cal = calibration(tasks.values())
    validation = compare(tasks, arms, judged, local["validation"])
    holdout = compare(tasks, arms, judged, local["holdout"])
    manifest = "\n".join(dataset_jsonl(tasks.values())) + "\n"
    saved_manifest = directory / "manifest.jsonl"
    if saved_manifest.exists() and saved_manifest.read_text() != manifest:
        raise ValueError("Checkpoint manifest differs from the active suite.")
    return {
        "suite": SUITE_VERSION, "manifest_sha256": hashlib.sha256(manifest.encode()).hexdigest(),
        "suite_cases": len(tasks), "matter_clusters": len({task.cluster for task in tasks.values()}),
        "holdout_cases": 96, "calibration": cal,
        "attempted": {arm: len(rows) for arm, rows in arms.items()}, "matched": len(matched),
        "paired": compare(tasks, arms, judged, matched),
        "validation": validation, "holdout": holdout,
        "arms": {name: arm_stats(rows, matched) for name, rows in arms.items()},
        "families": {family: {
            name: {"paired_cases": sum(tasks[cid].family == family for cid in matched),
                   "mechanical_passes": sum(tasks[cid].family == family and not rows[cid]["checks"]["violations"] for cid in matched)}
            for name, rows in arms.items()} for family in FAMILIES},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = collect(args.run_directory)
    content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(content)
    else:
        print(content, end="")
    if result["calibration"]["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
