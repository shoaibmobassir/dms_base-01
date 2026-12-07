"""Turn ordered pilot exports into a beat-Codex board and prioritized failure queue.

The board keeps first-pass scores separate from retries, scores the judgment funnel
in order (document → passage → writer context → exact quote → blind), and ranks the
work that closes the largest peer gaps. Exit non-zero while any hard gate fails.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from ask_competitor_benchmark import read, write

AXES = ("correct", "complete", "correct_attribution", "citation_supports_outcome")


def frac(passed: int, total: int) -> str:
    return f"{passed}/{total}" if total else "0/0"


def rate(passed: int, total: int) -> float:
    return (passed / total) if total else 0.0


def passed(row: dict) -> bool:
    return all(row.get(axis) is True for axis in AXES)


def as_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def context_totals(block: dict) -> dict:
    """Sum independent + bulk writer-context summaries for one retrieval mode."""
    totals = Counter()
    requested = 0
    for cohort in block.values():
        for mode, payload in cohort.items():
            if mode != "deciding_passages":
                continue
            summary = payload.get("summary") or {}
            requested += as_int(payload.get("requested"))
            for key, value in summary.items():
                totals[key] += as_int(value)
    return {"requested": requested, **dict(totals)}


def context_misses(block: dict) -> list[dict]:
    misses = []
    for cohort, modes in block.items():
        payload = modes.get("deciding_passages") or {}
        for row in payload.get("per_case") or []:
            if row.get("gold_in_writer_context"):
                continue
            stage = "document_miss" if not row.get("gold_document") else (
                "passage_miss" if not row.get("gold_passage") else "context_pack_miss"
            )
            misses.append({"id": row["id"], "cohort": cohort, "stage": stage,
                           "holding_path": bool(row.get("holding_path"))})
    return misses


def blind_rows(verdicts: dict) -> dict[str, list[dict]]:
    by_system: dict[str, list[dict]] = {name: [] for name in ("ask", "codex", "claude")}
    for case_id, payload in verdicts.items():
        if not isinstance(payload, dict):
            continue
        for system, alias in (("ask", "ask"), ("codex", "codex"), ("claude", "claude")):
            row = payload.get(system) or payload.get("current" if system == "ask" else system)
            if not isinstance(row, dict):
                continue
            record = {"id": case_id, **{axis: row.get(axis) is True for axis in AXES}}
            record["pass"] = passed(record)
            record["failed_axes"] = [axis for axis in AXES if not record[axis]]
            by_system[alias].append(record)
    return by_system


def paired_gap(ask_rows: list[dict], peer_rows: list[dict], peer: str) -> list[dict]:
    peer_by_id = {row["id"]: row for row in peer_rows}
    gaps = []
    for row in ask_rows:
        other = peer_by_id.get(row["id"])
        if not other or row["pass"] or not other["pass"]:
            continue
        gaps.append({
            "id": row["id"], "peer": peer, "ask_failed_axes": row["failed_axes"],
            "peer_failed_axes": other["failed_axes"],
            "impact": "blind_pass",
        })
    return gaps


def first_pass_aster(report: dict) -> dict:
    aster = report["aster"]
    retry = report.get("aster_transport_retry") or {}
    first = {
        "value_and_exact_quote": as_int(aster.get("fact_value_and_quote")),
        "total": as_int(aster.get("facts_completed") or aster.get("requested")),
        "fallback": as_int(aster.get("fallback")),
        "clean_abstentions": as_int(aster.get("clean_abstentions")),
        "abstention_total": as_int(aster.get("insufficient_completed")),
        "access_pass": as_int(aster.get("access_pass")),
        "access_total": as_int(aster.get("access_completed")),
        "access_exposure": as_int(aster.get("access_exposure")),
    }
    combined = retry.get("combined_value_and_exact_quote") or {}
    return {
        "first_pass": first,
        "after_retry": {
            "value_and_exact_quote": as_int(combined.get("passed"), first["value_and_exact_quote"]),
            "total": as_int(combined.get("total"), first["total"]),
            "retry_requests": as_int(retry.get("requests")),
            "retry_recovered": as_int(retry.get("value_and_exact_quote")),
        },
    }


def holdout_ops(report: dict) -> dict:
    ops = report.get("holdout_ops") or {}
    relationship = ops.get("relationship") or {}
    absent = ops.get("absent") or {}
    return {
        "exact": ops.get("exact"),
        "purpose": ops.get("purpose"),
        "relationship": {
            **relationship,
            "top5_not_top1": as_int(relationship.get("top_5")) - as_int(relationship.get("top_1")),
            "rank_promotion_headroom": as_int(relationship.get("top_5")) - as_int(relationship.get("top_1")),
        },
        "single_value": ops.get("single_value"),
        "cross_document": ops.get("cross_document"),
        "absent": {
            **absent,
            "clean_rate": rate(as_int(absent.get("passed")), as_int(absent.get("requested"))),
            "distractor_rate": rate(as_int(absent.get("distractors")), as_int(absent.get("requested"))),
        },
        "partial": ops.get("partial"),
        "access": ops.get("access"),
    }


def gate_slice(report: dict) -> dict:
    purpose = report.get("gate_purpose") or {}
    absent = report.get("gate_absent") or {}
    retry = report.get("gate_transport_retry") or {}
    false_hides = list(report.get("gate_false_hides") or [])
    return {
        "first_pass": {
            "purpose_top_1": frac(as_int(purpose.get("top_1")), as_int(purpose.get("requested"))),
            "purpose_top_5": frac(as_int(purpose.get("top_5")), as_int(purpose.get("requested"))),
            "absent_clean": frac(as_int(absent.get("clean_abstention")), as_int(absent.get("requested"))),
            "purpose_completed": as_int(purpose.get("completed")),
            "absent_completed": as_int(absent.get("completed")),
            "verifier_unavailable": as_int(absent.get("verifier_unavailable")),
            "false_hides": false_hides,
            "screened_exposures": as_int(purpose.get("screened_exposures")),
            "absent_distractors": as_int(absent.get("preliminary_documents"))
            + as_int(absent.get("final_documents_or_citations")),
        },
        "after_retry": {
            "purpose_recovered": [row for row in retry.get("purpose") or [] if row.get("passed")],
            "absent_recovered": [row for row in retry.get("absent") or [] if row.get("passed")],
        },
        "headline_rule": "Use first_pass for release decisions. Retries diagnose transport only.",
    }


def judgment_board(report: dict) -> dict:
    context = context_totals(report.get("judgment_writer_context") or {})
    misses = context_misses(report.get("judgment_writer_context") or {})
    exact = report.get("holdout_paired_judgments_exact") or {}
    blind = report.get("holdout_paired_judgments_blind") or {}
    by_system = blind_rows(report.get("judgment_blind_verdicts") or {})
    ask_blind = by_system["ask"]
    if not ask_blind and blind.get("current"):
        # Aggregate-only export: synthesize no per-case queue.
        ask_blind = []
    codex_gaps = paired_gap(ask_blind, by_system["codex"], "codex")
    claude_gaps = paired_gap(ask_blind, by_system["claude"], "claude")
    axis_fails = Counter(axis for row in ask_blind if not row["pass"] for axis in row["failed_axes"])
    separate = report.get("separate_opinion_context_diagnostics") or {}
    return {
        "funnel": {
            "writer_context": {
                "document": frac(as_int(context.get("gold_document")), as_int(context.get("requested"))),
                "passage": frac(as_int(context.get("gold_passage")), as_int(context.get("requested"))),
                "in_writer_context": frac(as_int(context.get("gold_in_writer_context")),
                                          as_int(context.get("requested"))),
                "holding_path": frac(as_int(context.get("holding_path")), as_int(context.get("requested"))),
            },
            "exact_quote_labeled_page": {system: frac(as_int((exact.get(system) or {}).get("gold_page_exact_quote")),
                                                      as_int((exact.get(system) or {}).get("compared")))
                                         for system in ("ask", "codex", "claude")},
            "blind_all_four_axes": {
                "ask": frac(as_int((blind.get("current") or blind.get("ask") or {}).get("passed")),
                            as_int((blind.get("current") or blind.get("ask") or {}).get("compared"))),
                "codex": frac(as_int((blind.get("codex") or {}).get("passed")),
                              as_int((blind.get("codex") or {}).get("compared"))),
                "claude": frac(as_int((blind.get("claude") or {}).get("passed")),
                               as_int((blind.get("claude") or {}).get("compared"))),
                "claude_pending": as_int(report.get("claude_pending_judgments")),
            },
        },
        "dropoffs": {
            "document_to_passage": as_int(context.get("gold_document")) - as_int(context.get("gold_passage")),
            "passage_to_writer_context": as_int(context.get("gold_passage")) - as_int(
                context.get("gold_in_writer_context")),
            "writer_context_misses": misses[:40],
            "ask_blind_axis_failures": dict(axis_fails),
            "codex_passed_ask_failed": codex_gaps,
            "claude_passed_ask_failed": claude_gaps,
        },
        "separate_opinions": {
            "cases": as_int(separate.get("cases")),
            "flag_off": as_int(separate.get("flag_off")),
            "guarded": as_int(separate.get("guarded")),
            "route_by_named_author": as_int(separate.get("route_by_named_author")),
            "headroom_named_author_vs_guarded": max(
                0, as_int(separate.get("route_by_named_author")) - as_int(separate.get("guarded"))
            ),
        },
    }


def gates(report: dict, judgment: dict, ops: dict, aster: dict, gate: dict) -> list[dict]:
    """Hard gates for beating the current peer board. First-pass only."""
    exact = judgment["funnel"]["exact_quote_labeled_page"]
    blind = judgment["funnel"]["blind_all_four_axes"]
    writer = judgment["funnel"]["writer_context"]["in_writer_context"]
    rel = ops["relationship"]
    absent = ops["absent"]
    harbour = report.get("harbour") or {}
    purpose = gate["first_pass"]

    def parse(text: str) -> tuple[int, int]:
        left, right = text.split("/")
        return int(left), int(right)

    ask_exact_n, ask_exact_d = parse(exact["ask"])
    codex_exact_n, _ = parse(exact["codex"])
    ask_blind_n, ask_blind_d = parse(blind["ask"])
    codex_blind_n, _ = parse(blind["codex"])
    writer_n, writer_d = parse(writer)
    purpose_top1_n, purpose_top1_d = parse(purpose["purpose_top_1"])
    purpose_absent_n, purpose_absent_d = parse(purpose["absent_clean"])

    checks = [
        {
            "id": "judgment_writer_context",
            "metric": writer,
            "target": "≥80/90 deciding-passage writer context on the 360 judgment slice",
            "pass": writer_d >= 90 and rate(writer_n, writer_d) >= 80 / 90,
            "priority": 1,
            "why": "A labeled passage must survive retrieval and context packing.",
        },
        {
            "id": "judgment_exact_quote_vs_codex",
            "metric": f"Ask {exact['ask']} vs Codex {exact['codex']}",
            "target": "Ask exact labeled-page quotes ≥ both peers on the paired set",
            "pass": ask_exact_n >= codex_exact_n and ask_exact_d >= 69
            and ask_exact_d == parse(exact["codex"])[1] == parse(exact["claude"])[1]
            and ask_exact_n >= parse(exact["claude"])[0],
            "priority": 1,
            "why": f"Current gap is {codex_exact_n - ask_exact_n} quotes on {ask_exact_d} paired cases.",
        },
        {
            "id": "judgment_blind_vs_codex",
            "metric": f"Ask {blind['ask']} vs Codex {blind['codex']}",
            "target": "Ask four-axis blind passes ≥ both peers",
            "pass": ask_blind_n >= codex_blind_n and ask_blind_d >= 69
            and ask_blind_d == parse(blind["codex"])[1] == parse(blind["claude"])[1]
            and ask_blind_n >= parse(blind["claude"])[0],
            "priority": 1,
            "why": f"Current gap is {codex_blind_n - ask_blind_n} blind passes.",
        },
        {
            "id": "separate_opinion_writer_context",
            "metric": frac(judgment["separate_opinions"]["guarded"],
                           judgment["separate_opinions"]["cases"] or 1),
            "target": "Guarded separate-opinion writer context ≥ named-author probe",
            "pass": judgment["separate_opinions"]["cases"] == 11
            and judgment["separate_opinions"]["guarded"] >= max(8, judgment["separate_opinions"]["route_by_named_author"]),
            "priority": 1,
            "why": "Named-author eval routing already recovers most of these passages.",
        },
        {
            "id": "relationship_rank_one",
            "metric": frac(as_int(rel.get("top_1")), as_int(rel.get("requested"))),
            "target": "Linked matters first on ≥36/40 (top five already full)",
            "pass": as_int(rel.get("top_1")) >= 36,
            "priority": 2,
            "why": f"{as_int(rel.get('rank_promotion_headroom'))} cases already have the gold link in the top five.",
        },
        {
            "id": "holdout_absence_clean",
            "metric": frac(as_int(absent.get("passed")), as_int(absent.get("requested"))),
            "target": "≥18/20 clean absences with ≤2 distractors",
            "pass": as_int(absent.get("passed")) >= 18 and as_int(absent.get("distractors")) <= 2,
            "priority": 2,
            "why": "Broader holdout still leaks distractors after the gated navigation suite.",
        },
        {
            "id": "gate_purpose_first_pass",
            "metric": purpose["purpose_top_1"],
            "target": "≥39/40 first-place purpose matches with zero false hides on first pass",
            "pass": purpose_top1_n >= 39 and purpose_top1_d == purpose["purpose_completed"] == 40
            and not purpose["false_hides"] and not purpose["screened_exposures"],
            "priority": 2,
            "why": "Count verifier outages separately; do not advertise retry-only recoveries.",
        },
        {
            "id": "gate_absent_first_pass",
            "metric": purpose["absent_clean"],
            "target": "≥9/10 clean first-pass absences; verifier outages listed separately",
            "pass": purpose_absent_n >= 9 and purpose_absent_d == purpose["absent_completed"] == 10
            and not purpose["absent_distractors"],
            "priority": 2,
            "why": purpose["verifier_unavailable"] and "Verifier outages are not clean absences." or "Stable.",
        },
        {
            "id": "aster_first_pass_value_quote",
            "metric": frac(aster["first_pass"]["value_and_exact_quote"], aster["first_pass"]["total"]),
            "target": "≥179/181 on the first pass, before transport retries",
            "pass": aster["first_pass"]["total"] == 181 and aster["first_pass"]["value_and_exact_quote"] >= 179,
            "priority": 3,
            "why": "Retries diagnose flaky transport. Release numbers must use the first pass.",
        },
        {
            "id": "harbour_top_five_lead",
            "metric": (
                f"first {frac(as_int(harbour.get('top_1')), as_int(harbour.get('lookup_completed')))}; "
                f"top5 {frac(as_int(harbour.get('top_5')), as_int(harbour.get('lookup_completed')))}"
            ),
            "target": "Keep ≥303/322 top five; raise first place toward 312/322",
            "pass": as_int(harbour.get("lookup_completed")) == 322 and as_int(harbour.get("top_5")) >= 303,
            "priority": 3,
            "why": "Top-five lead is the frozen Harbour floor while judgment work continues.",
        },
        {
            "id": "access_zero_exposure",
            "metric": frac(aster["first_pass"]["access_pass"], aster["first_pass"]["access_total"]),
            "target": "41/41 access with zero exposures",
            "pass": aster["first_pass"]["access_pass"] == aster["first_pass"]["access_total"] == 41
            and aster["first_pass"]["access_exposure"] == 0
            and as_int((ops.get("access") or {}).get("exposed")) == 0
            and as_int((ops.get("access") or {}).get("completed")) == 30
            and as_int((ops.get("access") or {}).get("passed")) == 30,
            "priority": 1,
            "why": "Any exposure blocks release.",
        },
    ]
    for check in checks:
        check["pass"] = bool(check["pass"])
    return sorted(checks, key=lambda row: (row["pass"], row["priority"], row["id"]))


def peer_operation_checks(report: dict) -> list[dict]:
    checks = []
    counts = {"exact": 40, "purpose": 40, "relationship": 40, "single_value": 60,
              "cross_document": 30, "absent": 20, "partial": 10}
    peers = report.get("holdout_ops_peers") or {}
    operations = report.get("holdout_ops") or {}
    for group, requested in counts.items():
        records = [operations.get(group) or {}, *((peers.get(peer) or {}).get(group) or {}
                                                  for peer in ("codex", "claude"))]
        metrics = ("top_1", "top_5") if group in ("exact", "purpose", "relationship") else ("passed",)
        complete = all(row.get("requested") == row.get("completed") == requested for row in records)
        for metric in metrics:
            ask, codex, claude = (as_int(row.get(metric)) for row in records)
            checks.append({"id": f"{group}_{metric}", "ask": ask, "codex": codex, "claude": claude,
                           "requested": requested, "complete": complete,
                           "pass": complete and ask >= max(codex, claude),
                           "win": complete and ask > max(codex, claude)})
    return checks


def frozen_peer_checks(report: dict) -> list[dict]:
    # Best recorded peer scores for the frozen manifest on SCORECARD.md.
    harbour = report.get("harbour") or {}
    aster = report.get("aster") or {}
    public = (report.get("aptel") or {}).get("blind_ask") or {}
    values = (
        ("frozen_harbour_first", harbour.get("top_1"), harbour.get("lookup_completed"), 312, 322),
        ("frozen_harbour_top_five", harbour.get("top_5"), harbour.get("lookup_completed"), 316, 322),
        ("frozen_aster_value_quote", aster.get("fact_value_and_quote"), aster.get("facts_completed"), 181, 181),
        ("frozen_clean_absence", as_int(harbour.get("clean_abstentions")) + as_int(aster.get("clean_abstentions")),
         as_int(harbour.get("insufficient_completed")) + as_int(aster.get("insufficient_completed")), 9, 9),
        ("frozen_aptel_blind", public.get("passed"), public.get("compared"), 10, 11),
    )
    return [{"id": key, "ask": as_int(passed), "completed": as_int(completed), "peer": peer, "total": total,
             "pass": completed == total and as_int(passed) >= peer}
            for key, passed, completed, peer, total in values]


def work_queue(judgment: dict, ops: dict, aster: dict, gate: dict) -> list[dict]:
    """Order product work by estimated score impact against the peer board."""
    queue = []
    exact_gap = 0
    blind_gap = 0
    try:
        ask_e, _ = map(int, judgment["funnel"]["exact_quote_labeled_page"]["ask"].split("/"))
        codex_e, _ = map(int, judgment["funnel"]["exact_quote_labeled_page"]["codex"].split("/"))
        ask_b, _ = map(int, judgment["funnel"]["blind_all_four_axes"]["ask"].split("/"))
        codex_b, _ = map(int, judgment["funnel"]["blind_all_four_axes"]["codex"].split("/"))
        exact_gap = max(0, codex_e - ask_e)
        blind_gap = max(0, codex_b - ask_b)
    except ValueError:
        pass
    queue.append({
        "rank": 1,
        "work": "Pack labeled deciding passages into writer context, then claim-check quotes",
        "closes": f"~{judgment['dropoffs']['document_to_passage']} passage misses and {exact_gap} quote / {blind_gap} blind gaps vs Codex",
        "evidence": judgment["dropoffs"]["writer_context_misses"][:15],
        "peer_cases": [row["id"] for row in judgment["dropoffs"]["codex_passed_ask_failed"][:20]],
    })
    queue.append({
        "rank": 2,
        "work": "Ship named-opinion / separate-opinion routing on the guarded path",
        "closes": (
            f"{judgment['separate_opinions']['headroom_named_author_vs_guarded']} separate-opinion "
            "contexts already recovered by the eval-only author route"
        ),
        "evidence": {
            "guarded": judgment["separate_opinions"]["guarded"],
            "named_author": judgment["separate_opinions"]["route_by_named_author"],
        },
    })
    queue.append({
        "rank": 3,
        "work": "Promote typed relationship hits from top five to first place",
        "closes": f"{ops['relationship'].get('rank_promotion_headroom', 0)} linked-matter questions",
        "evidence": ops["relationship"],
    })
    queue.append({
        "rank": 4,
        "work": "Repair holdout absence distractors without reintroducing purpose false hides",
        "closes": (
            f"{as_int(ops['absent'].get('distractors'))} distractors on the 20-case holdout; "
            f"gate first-pass false hides={gate['first_pass']['false_hides']}"
        ),
        "evidence": {"holdout_absent": ops["absent"], "gate": gate["first_pass"]},
    })
    queue.append({
        "rank": 5,
        "work": "Eliminate Aster first-pass fallbacks so retries are unnecessary",
        "closes": (
            f"{aster['first_pass']['total'] - aster['first_pass']['value_and_exact_quote']} first-pass "
            f"misses and {aster['first_pass']['fallback']} fallback responses"
        ),
        "evidence": aster,
    })
    return queue


def render_markdown(board: dict) -> str:
    aster = board["aster"]
    aster_retry = (
        f"{frac(aster['after_retry']['value_and_exact_quote'], aster['after_retry']['total'])} after targeted retry"
        if aster["after_retry"]["retry_requests"] else "no targeted retry included"
    )
    lines = [
        "# Ask the Firm beat board",
        "",
        "First-pass scores only. Transport retries are diagnostic and do not count toward release.",
        "",
        f"Source export: `{board['source']}`",
        "",
        "## Peer judgment board",
        "",
        "| Measure | Ask | Codex | Claude Code |",
        "| --- | ---: | ---: | ---: |",
        f"| Writer context (deciding path) | {board['judgment']['funnel']['writer_context']['in_writer_context']} | — | — |",
        f"| Exact quote on labeled page | {board['judgment']['funnel']['exact_quote_labeled_page']['ask']} | {board['judgment']['funnel']['exact_quote_labeled_page']['codex']} | {board['judgment']['funnel']['exact_quote_labeled_page']['claude']} |",
        f"| Blind four-axis pass | {board['judgment']['funnel']['blind_all_four_axes']['ask']} | {board['judgment']['funnel']['blind_all_four_axes']['codex']} | {board['judgment']['funnel']['blind_all_four_axes']['claude']} |",
        "",
        f"Separate opinions in writer context: guarded "
        f"{board['judgment']['separate_opinions']['guarded']}/"
        f"{board['judgment']['separate_opinions']['cases']}; named-author probe "
        f"{board['judgment']['separate_opinions']['route_by_named_author']}/"
        f"{board['judgment']['separate_opinions']['cases']}.",
        "",
        "## Hard gates",
        "",
        "| Gate | Metric | Target | Pass |",
        "| --- | --- | --- | --- |",
    ]
    for gate in board["gates"]:
        lines.append(
            f"| `{gate['id']}` | {gate['metric']} | {gate['target']} | "
            f"{'yes' if gate['pass'] else 'no'} |"
        )
    lines.extend([
        "",
        f"Hard gates passed: {board['summary']['gates_passed']}/{board['summary']['gates_total']}.",
        "",
        "## Operations versus both peers",
        "",
        "| Measure | Ask | Codex | Claude Code | Result |",
        "| --- | ---: | ---: | ---: | --- |",
    ])
    for row in board["peer_operations"]:
        result = ("incomplete" if not row["complete"] else "ahead" if row["win"]
                  else "tied with best" if row["pass"] else "behind")
        scores = " | ".join(frac(row[system], row["requested"]) for system in ("ask", "codex", "claude"))
        lines.append(f"| `{row['id']}` | {scores} | {result} |")
    lines.extend([
        "",
        "## Frozen peer targets",
        "",
        "| Measure | Ask | Best peer | Pass |",
        "| --- | ---: | ---: | --- |",
    ])
    for row in board["frozen_peer_targets"]:
        ask = frac(row["ask"], row["completed"]) if row["completed"] else "Pending"
        lines.append(f"| `{row['id']}` | {ask} | {frac(row['peer'], row['total'])} | "
                     f"{'yes' if row['pass'] else 'no'} |")
    lines.extend([
        "",
        "## Work queue",
        "",
    ])
    for item in board["work_queue"]:
        lines.append(f"{item['rank']}. **{item['work']}** — {item['closes']}")
    lines.extend([
        "",
        "## Navigation and absence",
        "",
        f"- Gate purpose first pass: {board['gate']['first_pass']['purpose_top_1']} first, "
        f"{board['gate']['first_pass']['purpose_top_5']} top five; false hides="
        f"{board['gate']['first_pass']['false_hides']}",
        f"- Gate absent first pass: {board['gate']['first_pass']['absent_clean']} "
        f"(verifier unavailable={board['gate']['first_pass']['verifier_unavailable']})",
        f"- Holdout relationship: {frac(as_int(board['holdout_ops']['relationship'].get('top_1')), as_int(board['holdout_ops']['relationship'].get('requested')))} first, "
        f"{frac(as_int(board['holdout_ops']['relationship'].get('top_5')), as_int(board['holdout_ops']['relationship'].get('requested')))} top five "
        f"({board['holdout_ops']['relationship'].get('rank_promotion_headroom')} promotion headroom)",
        f"- Holdout absence: {frac(as_int(board['holdout_ops']['absent'].get('passed')), as_int(board['holdout_ops']['absent'].get('requested')))} clean, "
        f"{as_int(board['holdout_ops']['absent'].get('distractors'))} distractors",
        "",
        "## Frozen regression (first pass)",
        "",
        f"- Harbour: {frac(as_int(board['frozen']['harbour'].get('top_1')), as_int(board['frozen']['harbour'].get('lookup_completed')))} first, "
        f"{frac(as_int(board['frozen']['harbour'].get('top_5')), as_int(board['frozen']['harbour'].get('lookup_completed')))} top five",
        f"- Aster value+quote: {frac(board['aster']['first_pass']['value_and_exact_quote'], board['aster']['first_pass']['total'])} first pass; "
        f"{aster_retry}",
        f"- Access: {frac(board['aster']['first_pass']['access_pass'], board['aster']['first_pass']['access_total'])}, "
        f"exposures={board['aster']['first_pass']['access_exposure']}",
        "",
    ])
    return "\n".join(lines)


def build(report: dict, source: str) -> dict:
    judgment = judgment_board(report)
    ops = holdout_ops(report)
    aster = first_pass_aster(report)
    gate = gate_slice(report)
    checks = gates(report, judgment, ops, aster, gate)
    peer_ops = peer_operation_checks(report)
    historical_peers = frozen_peer_checks(report)
    queue = work_queue(judgment, ops, aster, gate)
    passed_ids = {row["id"] for row in checks if row["pass"]}
    closed = {
        2: {"separate_opinion_writer_context"},
        3: {"relationship_rank_one"},
        4: {"holdout_absence_clean", "gate_absent_first_pass", "gate_purpose_first_pass"},
    }
    queue = [row for row in queue if not (row["rank"] in closed and closed[row["rank"]] <= passed_ids)]
    for index, row in enumerate(queue, 1):
        row["rank"] = index
    coverage = all(
        as_int((report.get(group, {}).get(system) or {}).get("compared")) == 90
        for group, systems in (("holdout_paired_judgments_exact", ("ask", "codex", "claude")),
                               ("holdout_paired_judgments_blind", ("current", "codex", "claude")))
        for system in systems
    )
    board = {
        "source": source,
        "headline_rule": "First-pass only. Retries are transport diagnostics.",
        "judgment": judgment,
        "holdout_ops": ops,
        "gate": gate,
        "aster": aster,
        "frozen": {"harbour": report.get("harbour"), "aptel": report.get("aptel")},
        "gates": checks,
        "peer_operations": peer_ops,
        "frozen_peer_targets": historical_peers,
        "work_queue": queue,
        "summary": {
            "gates_passed": sum(1 for row in checks if row["pass"]),
            "gates_total": len(checks),
            "peer_operations_passed": sum(row["pass"] for row in peer_ops),
            "peer_operations_total": len(peer_ops),
            "complete_judgment_peer_coverage": coverage,
            "ready_to_claim_beat": coverage and all(row["pass"] for row in checks + peer_ops + historical_peers),
        },
    }
    return board


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True,
                        help="ordered_pilot_*.json or equivalent acceptance export")
    parser.add_argument("--out", type=Path, required=True, help="Directory for beat_board.json and SCORECARD.md")
    args = parser.parse_args()
    report = read(args.report)
    board = build(report, str(args.report))
    args.out.mkdir(parents=True, exist_ok=True)
    write(args.out / "beat_board.json", board)
    (args.out / "SCORECARD.md").write_text(render_markdown(board) + "\n")
    print(json.dumps(board["summary"], indent=2))
    print(f"Wrote {args.out / 'beat_board.json'}")
    failed = [row["id"] for row in board["gates"] + board["peer_operations"] + board["frozen_peer_targets"]
              if not row["pass"]]
    if not board["summary"]["complete_judgment_peer_coverage"]:
        failed.append("judgment_peer_coverage")
    if failed:
        raise SystemExit(f"Hard gates still open: {', '.join(failed)}")


if __name__ == "__main__":
    main()
