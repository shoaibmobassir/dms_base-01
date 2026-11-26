"""Grade the public-judgment pilot and prepare a blind review packet for Codex."""
from __future__ import annotations

import argparse
import random
import re
from pathlib import Path

from ask_competitor_benchmark import (freeze, normalize_ask_public, normalized,
                                      read, score_public, unpack, write)
from ask_public_rulings import QUESTIONS


def prepare(run: Path):
    import json

    cases = [r for r in freeze()["cases"] if r["suite"] == "public"]
    documents = [json.loads(line) for line in (run / "public_sources.jsonl").read_text().splitlines()]
    available = {
        source: unpack((run / f"{source}-public-answer.json").read_text())
        for source in ("codex", "claude", "cursor")
        if (run / f"{source}-public-answer.json").exists()
        and (run / f"{source}-public-answer.json").stat().st_size
    }
    ask_file = run / "ask-public-live.json"
    if ask_file.exists():
        ask = read(ask_file)
        for system, stream in (("ask_current", "stream"),
                               ("ask_bounded", "stream_author_first_read_end"),
                               ("ask_judicial", "stream_judicial")):
            if stream in ask:
                available[system] = normalize_ask_public(ask, stream)
    patterns = {key: signals for key, _, _, signals in QUESTIONS}
    summary = {}
    checks = {}
    for system, output in available.items():
        rows = score_public(cases, output, documents, patterns)
        checks[system] = {row["id"]: row for row in rows}
        summary[system] = {
            metric: sum(bool(r.get(metric)) for r in rows)
            for metric in ("available", "correct_document", "gold_page", "gold_page_exact_quote", "gold_pattern_in_quote")
        }
        write(run / "scores" / f"{system}-public-deterministic.json", rows)
    write(run / "scores/public-deterministic.json", summary)
    write_blind_packet(run, cases, documents, patterns, available, checks)
    return summary


def write_blind_packet(run, cases, documents, patterns, available, checks):
    doc_pages = {d["id"]: d["text"].split("\f") for d in documents}
    rng = random.Random(78554)
    aliases, packet = {}, []
    for case in cases:
        identifier = case["id"]
        doc = case["gold_ids"][0]
        reference = []
        for page, pattern in patterns[identifier]:
            text = normalized(doc_pages[doc][page - 1])
            match = re.search(pattern, text)
            if not match:
                continue
            reference.append({
                "source_id": doc, "page": page, "expected_role": case.get("role"),
                "deciding_context": text[max(0, match.start() - 360):match.end() + 360],
            })
        if not reference:
            raise ValueError(f"No labeled source pattern found for {identifier}")
        systems = sorted(s for s, outputs in available.items() if identifier in outputs)
        rng.shuffle(systems)
        aliases[identifier] = {chr(65 + i): s for i, s in enumerate(systems)}
        candidates = []
        for alias, system in aliases[identifier].items():
            row = available[system][identifier]
            candidates.append({
                "candidate": alias, "status": row.get("status"), "answer": row.get("answer"),
                "citations": row.get("citations") or [],
                "locator_checks": checks[system][identifier].get("citations", []),
            })
        packet.append({"id": identifier, "question": case["question"], "reference": reference, "candidates": candidates})
    judge = run / "blind-judge"
    judge.mkdir(exist_ok=True)
    write(judge / "cases.json", packet)
    write(run / "scores" / "judge-aliases.json", aliases)


def score_judge(run: Path, raw: Path):
    verdicts = unpack(raw.read_text())
    aliases = read(run / "scores/judge-aliases.json")
    system_scores = {}
    rows = []
    for case, expected in aliases.items():
        reports = {r["candidate"]: r for r in verdicts[case]["verdicts"]}
        if set(reports) != set(expected):
            raise ValueError(f"Judge did not grade every candidate for {case}")
        for alias, system in expected.items():
            verdict = reports[alias]
            axes = ("correct", "complete", "correct_attribution", "citation_supports_outcome")
            if any(type(verdict.get(axis)) is not bool for axis in axes):
                raise ValueError(f"Judge must return booleans for {case} {alias}")
            row = {"id": case, "system": system, **{axis: verdict[axis] for axis in axes},
                   "pass": all(verdict[axis] for axis in axes), "reason": verdict["reason"]}
            rows.append(row)
    for system in sorted({r["system"] for r in rows}):
        picked = [r for r in rows if r["system"] == system]
        system_scores[system] = {"reviewed": len(picked), **{
            axis: sum(r[axis] for r in picked)
            for axis in ("correct", "complete", "correct_attribution", "citation_supports_outcome", "pass")
        }}
    result = {"summary": system_scores, "rows": rows}
    write(run / "scores/public-blind-judgment.json", result)
    return system_scores


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--judgment", type=Path)
    args = parser.parse_args()
    print(score_judge(args.run, args.judgment) if args.judgment else prepare(args.run))
