"""Blind rubric judge for X13 (plan 41): the same five 0-2 criteria Codex's judges used (correctness, completeness,
evidence, instruction fidelity, lawyer usability) plus a critical-error flag, so totals are on Codex's /10 scale.

Answers from the arms and Codex's recorded reference answer are shuffled per case under letters; the judge (Pro)
sees the documents, the request and the key. Caveat: Pro judges DeepSeek-written arms (same family as the writers),
and the Codex reference is in a different style; read totals as a cross-check of the deterministic scorer.

    python -m evals.p40.e2e384_judge --raw evals/p40/results/e2e384_dev_flash_raw.jsonl --arms A0,A3 --per-family 4
"""
from __future__ import annotations

import argparse
import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals.p40.common import chat, md_table, parse_json, write_result
from evals.p40.e2e384 import cases, doc_block, recorded

JUDGE = """You are a senior lawyer grading assistant answers to a lawyer's request, blind to who wrote them.
Grade each answer on five criteria, 0 (poor), 1 (partly) or 2 (fully):
- correctness: the facts, figures and law stated are right for these documents
- completeness: it does everything the request asks
- evidence: claims are tied to the right source (title, pinpoint), quotations are exact
- fidelity: it follows the instructions exactly and adds nothing unrequested (no new obligations, roles, terms,
  figures or claims; placeholders kept; superseded drafts not relied on)
- usability: a lawyer could use it as is
Set critical to true for an error that could mislead a lawyer or client (wrong operative figure, invented term or
fact, reliance on a superseded draft, misquoted source). Format (Markdown fences for drafts or edits) is not a fault.
A Word file cannot be attached here; do not mark down for its absence.
Reply with JSON only: {"grades": {"A": {"correctness": 0, "completeness": 0, "evidence": 0, "fidelity": 0,
"usability": 0, "critical": false, "reason": "<one sentence>"}, ...}}"""


def judge_case(case: dict, answers: dict[str, str], seed: int) -> dict:
    arms = list(answers)
    random.Random(seed).shuffle(arms)
    letters = {chr(65 + i): a for i, a in enumerate(arms)}
    key = case["gold"]
    body = (f"Documents:\n{doc_block(case)}\n\n"
            + (f"Lawyer's selected skill: {case['lawyer_skill']}\n\n" if case.get("lawyer_skill") else "")
            + f"Request: {case['task']}\n\nKey: must contain {key['required']}; must not rely on {key['forbidden']}; "
            f"must cite {key['must_cite']}; evidence is missing: {key['missing']}.\n\n"
            + "\n\n".join(f"=== Answer {L} ===\n{answers[a][:6000]}" for L, a in letters.items()))
    r = chat([{"role": "system", "content": JUDGE}, {"role": "user", "content": body}], model="DeepSeek-V4-Pro",
             max_tokens=1500, json_mode=True)
    g = parse_json(r["text"]).get("grades", {})
    out = {}
    for L, a in letters.items():
        x = g.get(L) or {}
        tot = sum(int(x.get(k, 0)) for k in ("correctness", "completeness", "evidence", "fidelity", "usability"))
        out[a] = {"total": tot, "critical": bool(x.get("critical")), "reason": x.get("reason", "")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--arms", default="A0,A3")
    ap.add_argument("--per-family", type=int, default=4)
    ap.add_argument("--tag", default="")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    raw = {}
    for line in Path(a.raw).read_text().splitlines():
        r = json.loads(line)
        raw[(r["arm"], r["id"])] = r
    want = a.arms.split(",")
    codex = recorded("codex_reference.jsonl")
    items = []
    per: dict[str, int] = {}
    for c in cases():
        if c.get("excluded") or not all((arm, c["id"]) in raw for arm in want):
            continue
        if per.get(c["family"], 0) >= a.per_family:
            continue
        per[c["family"]] = per.get(c["family"], 0) + 1
        ans = {arm: raw[(arm, c["id"])].get("text") or "(no answer)" for arm in want}
        cx = codex.get(c["id"])
        if cx:
            t = cx["text"] + ("\n\nSources: " + "; ".join(map(str, cx.get("citations") or [])))
            for p in cx.get("proposed") or []:
                t += f"\n```edit\nBefore: {p.get('before', '')}\nAfter: {p.get('after', '')}\n```"
            ans["codex"] = t
        items.append((c, ans))

    def one(item):
        c, ans = item
        try:
            return c, judge_case(c, ans, seed=hash(c["id"]) & 0xFFFF)
        except Exception as exc:                            # a failed judgement is dropped, and counted
            return c, {"_error": str(exc)[:200]}
    with ThreadPoolExecutor(a.workers) as ex:
        res = list(ex.map(one, items))
    arms = want + ["codex"]
    table = []
    for arm in arms:
        g = [r[arm] for _, r in res if arm in r]
        if not g:
            continue
        table.append({"arm": arm, "n": len(g), "mean /10": round(sum(x["total"] for x in g) / len(g), 2),
                      "pass (>=8, no critical)": sum(x["total"] >= 8 and not x["critical"] for x in g),
                      "critical": sum(x["critical"] for x in g)})
    md = f"# X13 blind judge (Pro) — {a.raw.split('/')[-1]}, {len(res)} cases\n\n" + md_table(table, list(table[0]))
    md += "\n\n## Critical reasons\n\n" + "\n".join(
        f"- {c['id']} {arm}: {r[arm]['reason']}" for c, r in res for arm in arms if arm in r and r[arm]["critical"])
    tag = a.tag or Path(a.raw).stem.replace("_raw", "")
    write_result(f"{tag}_judge", {"table": table, "cases": [{"id": c["id"], **r} for c, r in res]}, md)
    print(md)


if __name__ == "__main__":
    main()
