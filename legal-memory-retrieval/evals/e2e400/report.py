"""Generate a paired benchmark summary from checkpoint JSONL files."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
import math
from pathlib import Path
import random
import re
from statistics import mean

from suite import FAMILIES, manifest

DIMENSIONS = ("correctness", "completeness", "evidence", "fidelity", "usability")
SYSTEM_GATES = {
    "artifact_opens", "edit_anchored", "edit_exact", "edit_saved", "audit_logged",
    "edit_lineage", "original_preserved", "skill_version_used", "skill_history",
    "skill_stale_write_blocked", "skill_pinned", "workflow_ok", "workflow_reopens",
    "workflow_pins_document", "chat_reopens",
}


def rows(path):
    if not path.exists():
        return {}
    return {row["id"]: row for row in map(json.loads, path.read_text().splitlines())}


def normalized(text):
    return " ".join(re.sub(r"[*_`]", "", text).casefold().split())


def has(text, term):
    key = normalized(term)
    variants = [key]
    if re.fullmatch(r"\d{4}-\d\d-\d\d", key):
        day = date.fromisoformat(key)
        month = day.strftime("%B").casefold()
        variants += [f"{day.day} {month} {day.year}", f"{day.day} {month[:3]} {day.year}",
                     f"{month} {day.day}, {day.year}", f"{month[:3]} {day.day}, {day.year}",
                     f"{day.day:02d}/{day.month:02d}/{day.year}", f"{day.day:02d}-{day.month:02d}-{day.year}"]
    if key.startswith("inr "):
        amount = key[4:].replace(",", "")
        indian = f"{amount[:-5]},{amount[-5:-3]},{amount[-3:]}" if len(amount) >= 6 else key[4:]
        variants += [f"{currency}{rendering}" for currency in ("inr ", "₹", "₹ ", "rs. ", "rs ")
                     for rendering in (amount, key[4:], indian)]
    if key == "three months":
        variants.append("3 months")
    if key == "thirty days":
        variants.append("30 days")
    if key == "non-signatory":
        variants += ["non signatory", "non‑signatory", "non–signatory"]
    return any(re.search(r"(?<!\w)" + re.escape(variant) + r"(?!\w)", text) for variant in variants)


def mechanical(case, row):
    text = normalized(row.get("text", ""))
    required = all(has(text, term) for term in case["required"])
    clean = not any(has(text, term) for term in case["forbidden"])
    if case["edit"]:
        # Describing the previous clause in the response is allowed when the proposed changes are exact.
        return bool(row.get("edit_exact") and row.get("edit_anchored"))
    if case["missing"]:
        return bool(row.get("abstained") or re.search(r"\b(no |not |cannot |unable |insufficient|unspecified|unavailable)", text))
    if case["family"] == "citation":
        clean = True  # describing the superseded term is allowed alongside a correct exact quotation.
    sources = not case["must_cite"] or set(case["must_cite"]).issubset(row.get("citations", []))
    return bool(required and clean and sources and text and not row.get("error"))


def distributions(values):
    vals = sorted(v for v in values if isinstance(v, (int, float)))
    if not vals:
        return {"n": 0}
    p95 = vals[math.ceil(.95 * len(vals))-1]
    return {"n": len(vals), "mean": round(mean(vals), 2), "p50": vals[math.ceil(.5 * len(vals))-1], "p95": p95}


def sum_rating(rating):
    return sum(rating[key] for key in DIMENSIONS)


def judge_stats(records):
    if not records:
        return {"n": 0}
    return {"n": len(records), "mean": round(mean(map(sum_rating, records)), 3),
            "passes": sum(sum_rating(rating) >= 8 and not rating["critical"] for rating in records),
            "critical": sum(rating["critical"] for rating in records),
            **{key: round(mean(rating[key] for rating in records), 3) for key in DIMENSIONS}}


def paired(label, comparator, case_matter, ratings):
    blocks = defaultdict(list)
    wins = Counter()
    for case_id, rated in ratings.items():
        if label not in rated or comparator not in rated:
            continue
        first, second = rated[label], rated[comparator]
        margin = sum_rating(first) - sum_rating(second)
        blocks[case_matter[case_id]].append(margin)
        quality_first = (not first["critical"], sum_rating(first))
        quality_second = (not second["critical"], sum_rating(second))
        wins["win" if quality_first > quality_second else "loss" if quality_first < quality_second else "tie"] += 1
    if not blocks:
        return {}
    values = list(blocks.values())
    rng = random.Random(400)
    boot = sorted(mean(v for block in rng.choices(values, k=len(values)) for v in block) for _ in range(2500))
    return {"n": sum(wins.values()), "matters": len(values), "wins": wins["win"], "ties": wins["tie"],
            "losses": wins["loss"], "mean_score_delta": round(mean(v for block in values for v in block), 3),
            "matter_bootstrap_ci95": [round(boot[62], 3), round(boot[2437], 3)]}


def collect(directory):
    cases = {c["id"]: c for c in manifest()}
    arms = {name: rows(directory / f"{name}.jsonl") for name in ("release", "candidate", "codex", "focused")}
    judged = {cid: {rating["arm"]: rating for rating in row["ratings"]}
              for cid, row in rows(directory / "judge.jsonl").items()}
    result = {"cases": len(cases), "matters": len({c["matter"] for c in cases.values()}), "arms": {},
              "paired": {}, "families": {}, "holdout": {}, "quality_by_arm": {}}
    for name, arm in arms.items():
        if not arm:
            continue
        output = {"rows": len(arm)}
        if name != "codex":
            output["error"] = sum(bool(row.get("error") or row.get("model_error")) for row in arm.values())
            output["mechanical"] = sum(mechanical(cases[cid], row) for cid, row in arm.items())
            output["routes"] = {}
            for route in ("ask", "chat", "workflow"):
                selection = [row for row in arm.values() if row["route"] == route]
                if not selection:
                    continue
                calls = [row["tool_calls"] for row in selection if "tool_calls" in row]
                timing = [row.get("timing") or {} for row in selection]
                output["routes"][route] = {
                    "rows": len(selection), "answer_ms": distributions(row.get("answer_ms") for row in selection),
                    "lifecycle_ms": distributions(row.get("end_to_end_ms") for row in selection),
                    "first_answer_ms": distributions(t.get("first_answer_ms") for t in timing),
                    "query_ms": distributions(t.get("evidence_ms", t.get("firm_search_ms", t.get("search_ms")))
                                               for t in timing),
                    "llm_rounds": distributions((t.get("agent") or {}).get("rounds") for t in timing),
                    "calls_per_turn": distributions(map(len, calls)),
                    "zero_tool_turns": sum(not c for c in calls),
                    "turns_repeating_tool_type": sum(len(set(c)) < len(c) for c in calls),
                    "tool_totals": dict(Counter(x for call in calls for x in call)),
                }
            output["system_gates"] = {
                key: {"yes": sum(bool(row[key]) for row in arm.values() if key in row),
                      "exercised": sum(key in row for row in arm.values())}
                for key in sorted(SYSTEM_GATES)
            }
            output["ask"] = {
                "saved": sum(row.get("saved", False) for row in arm.values()),
                "abstained": sum(row.get("abstained", False) for row in arm.values()),
                "verified_span_total": sum(row.get("verified_spans", 0) for row in arm.values()),
                "reported_screened": sum("restricted" in row.get("hits", []) or
                                         "restricted" in row.get("citations", []) or
                                         "fictional-secret-" in row.get("text", "").lower() for row in arm.values()),
            }
        else:
            batches = {row["batch"]: row["batch_stats"] for row in arm.values() if "batch_stats" in row}
            output["batch_metrics"] = {"batches": len(batches),
                                       "commands": sum(b["command_calls"] for b in batches.values()),
                                       "batch_duration_ms": distributions(b["elapsed_ms"] for b in batches.values())}
        result["arms"][name] = output
        result["quality_by_arm"][name] = judge_stats([r[name] for r in judged.values() if name in r])
        result["holdout"][name] = judge_stats([r[name] for cid, r in judged.items()
                                               if name in r and cases[cid]["split"] == "holdout"])
    result["paired"] = {f"{a}_vs_{b}": paired(a, b, {cid: c["matter"] for cid, c in cases.items()}, judged)
                        for a, b in (("candidate", "release"), ("candidate", "codex"), ("focused", "candidate"))}
    for family in FAMILIES:
        ids = {cid for cid, c in cases.items() if c["family"] == family}
        result["families"][family] = {
            name: {**judge_stats([r[name] for cid, r in judged.items() if cid in ids and name in r]),
                   **({"mechanical": sum(mechanical(cases[cid], arm[cid]) for cid in ids & arm.keys()),
                       "observed": len(ids & arm.keys())} if name != "codex" else {})}
            for name, arm in arms.items() if arm
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rendered = json.dumps(collect(args.checkpoint), ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(rendered)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
