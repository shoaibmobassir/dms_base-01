"""Render the frozen comparison table after a complete rerun."""
from __future__ import annotations

import argparse
from pathlib import Path

from ask_competitor_benchmark import read

SYSTEMS = ("ask", "codex", "claude")
PUBLIC_KEYS = {"ask": "ask_current", "codex": "codex", "claude": "claude"}


def table(live, public):
    navigation = live["eligible_harbour"]
    summaries = {"ask": live["full_ask"], **{s: live["full_file_runs"][s]["combined"] for s in SYSTEMS[1:]}}
    nav = {"ask": navigation["ask_api"], **{s: navigation[s] for s in SYSTEMS[1:]}}
    verdict = public["summary"]
    return {
        "Correct result ranked first, eligible Harbour set": [(nav[s]["top_1"], nav[s]["lookup_completed"]) for s in SYSTEMS],
        "Correct result in the top five": [(nav[s]["top_5"], nav[s]["lookup_completed"]) for s in SYSTEMS],
        "Correct value and exact quote from the designated executed file": [
            (summaries[s]["fact_value_and_quote"], summaries[s]["facts_completed"]) for s in SYSTEMS
        ],
        "Public judgment answer passed blind review": [
            (verdict.get(PUBLIC_KEYS[s], {}).get("pass", 0), verdict.get(PUBLIC_KEYS[s], {}).get("reviewed", 0)) for s in SYSTEMS
        ],
        "Clean abstention when no answer was available": [
            (summaries[s]["clean_abstentions"], summaries[s]["insufficient_completed"]) for s in SYSTEMS
        ],
    }


def render(run, baseline, *, allow_partial=False):
    scores = run / "scores"
    live = read(scores / "live-comparison.json")
    old_live = read(baseline / "live-comparison.json")
    public = read(scores / "public-blind-judgment.json")
    old_public = read(baseline / "public-blind-judgment.json")
    if live["manifest_sha256"] != old_live["manifest_sha256"]:
        raise ValueError("The case manifest changed.")
    actual = table(live, public)
    old = table(old_live, old_public)
    counts = [live["full_ask"]["completed"], *(live["full_file_runs"][s]["combined"]["completed"] for s in SYSTEMS[1:])]
    public_counts = [denominator for _, denominator in actual["Public judgment answer passed blind review"]]
    complete = counts == [560, 519, 519] and public_counts == [11, 11, 11]
    if not complete and not allow_partial:
        raise ValueError(f"Run still incomplete: nonpublic {counts}, judged public {public_counts}.")
    lines = ["# Ask the Firm full frozen benchmark rerun", "", f"Manifest SHA-256 {live['manifest_sha256']}.", ""]
    lines += [
        f"Fresh results cover **{counts[0] + public_counts[0]}/571** for Ask the Firm, "
        f"**{counts[1] + public_counts[1]}/530** for Codex, and "
        f"**{counts[2] + public_counts[2]}/530** for Claude Code. "
        "The 41 access cases run only against Ask.",
        "",
        "| Measure | Ask the Firm | Codex | Claude Code |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, values in actual.items():
        cells = [f"{num}/{denom}" if denom else "Pending" for num, denom in values]
        lines.append(f"| {label} | {' | '.join(cells)} |")
    lines += ["", "| Ask measure | Previous | Rerun |", "| --- | ---: | ---: |"]
    for label, values in actual.items():
        new_n, new_d = values[0]
        old_n, old_d = old[label][0]
        lines.append(f"| {label} | {old_n}/{old_d} | {new_n}/{new_d} |")
    ask = live["full_ask"]
    title_scores = live["metrics"]["ask"]["slices"]["document_name"]
    bounded = public["summary"].get("ask_bounded", {})
    lines += [
        "",
        f"Ask denied **{ask['access_pass']}/{ask['access_completed']}** screened or cross-firm requests with "
        f"**{ask['access_exposure']}** detected exposures. The exact-title slice returned the labeled file first in "
        f"**{title_scores['top_1']}/{title_scores['lookup_completed']}** cases and in the top five in "
        f"**{title_scores['top_5']}/{title_scores['lookup_completed']}** cases.",
        "",
        f"The optional bounded judgment reader passed **{bounded.get('pass', 0)}/{bounded.get('reviewed', 0)}** "
        "public questions under the same judge. Its output is scored separately from the current product path.",
        "",
        "The Harbour denominator is 322 because seven labels point to screened records. The two public "
        "judgments have 11 related questions. Codex judged anonymous answers and also competed. The "
        "deterministic quote checks remain a separate verification. File agents ran in batches with a lookup "
        "target hint. Ask ran single requests across several local workers. These runs do not compare production latency.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--allow-partial", action="store_true")
    args = p.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(args.run, args.baseline, allow_partial=args.allow_partial))
