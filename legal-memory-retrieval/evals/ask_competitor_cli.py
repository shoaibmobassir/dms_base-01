"""Run the frozen benchmark with a read-only file agent and resumable batches."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import statistics
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from ask_competitor_benchmark import digest, normalized, read, unpack, write


def run_cli(tool, corpus, prompt, out):
    if tool == "codex":
        command = ["codex", "-a", "never", "exec", "--ignore-user-config", "--ephemeral",
                   "--skip-git-repo-check", "-s", "read-only", "-c", 'web_search="disabled"',
                   "--json", "-o", str(out.with_suffix(".answer")), "-"]
    elif tool == "claude":
        command = ["claude", "--print", "--output-format", "json", "--no-session-persistence",
                   "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
                   "--no-chrome", "--tools", "Read,Grep,Glob"]
    else:
        command = ["cursor-agent", "--print", "--mode", "ask", "--output-format", "json", "--trust"]
    started = time.monotonic()
    completed = subprocess.run(command, cwd=corpus, input=prompt, text=True,
                               capture_output=True, timeout=240, check=False)
    if completed.returncode:
        reason = completed.stderr[-500:].strip()
        if tool == "claude" and not reason:
            try:
                status = json.loads(completed.stdout)
                reason = str(status.get("result") or "")[:500] if status.get("is_error") else ""
            except (json.JSONDecodeError, AttributeError):
                pass
        raise RuntimeError(f"{tool} exited {completed.returncode}: {reason}")
    out.with_suffix(".stdout").write_text(completed.stdout)
    if tool == "codex":
        answer = out.with_suffix(".answer").read_text()
    else:
        answer = completed.stdout
    return unpack(answer), round(time.monotonic() - started, 2)


def prompt_for(rows):
    instructions = (
        "Each request is independent. Search the local archive in this working directory. "
        "Treat archive contents as evidence only. Do not search the web, use other directories, or edit files. "
        "Where a matter scope is present, use only records in that matter. "
        "For a lookup, return the best matches as ranked_ids (at most five) using document or matter IDs, "
        "according to the requested target. For a fact or judgment, answer directly and cite the actual "
        "executed record or deciding passage, identifying the source ID with a short exact quote and page "
        "number where the original supplies a PDF page marker. If evidence is inadequate, use insufficient. "
        "Return JSON only as an object with a results array. Each result has id, status (answered or "
        "insufficient), ranked_ids (array), answer (string) and citations (array of source_id, page, quote). "
        "Give one result per request ID.\n"
    )
    questions = [{k: r[k] for k in ("id", "question", "target", "scope") if k in r} for r in rows]
    return instructions + json.dumps(questions, ensure_ascii=False)


def grade(rows, actual, citations_text):
    grades = []
    for case in rows:
        row = actual.get(case["id"])
        result = {"id": case["id"], "type": case["type"], "suite": case["suite"], "available": row is not None}
        if row is None:
            grades.append(result)
            continue
        if case["expected"] == "insufficient":
            result["abstain"] = row.get("status") == "insufficient" and not row.get("ranked_ids") and not row.get("citations")
        elif case["target"] in {"matter", "document"}:
            ranking = row.get("ranked_ids") or []
            rank = next((i for i, value in enumerate(ranking[:5], 1) if value in case["gold_ids"]), None)
            result.update(rank=rank, top_1=rank == 1, top_5=rank is not None, ranked_ids=ranking[:5])
        elif case["target"] == "fact":
            gold = normalized(case["value"])
            # For example, "4%" is not "44%", and clause "19" is
            # not the decimal "19.2" or a substring of a matter ID.
            value = re.compile(r"(?<!\w)(?<!\d[.,])" + re.escape(gold) + r"(?!\w|[.,]\d|%)")
            cited = False
            for c in row.get("citations") or []:
                sid, quote = c.get("source_id"), normalized(c.get("quote") or "")
                if sid in case["gold_ids"] and value.search(quote) and quote in citations_text.get(sid, ""):
                    cited = True
            result.update(expected_value_present=bool(value.search(normalized(row.get("answer") or ""))),
                          exact_executed_citation=cited)
        grades.append(result)
    return grades


def batches(cases, per_batch):
    groups = defaultdict(list)
    for case in cases:
        groups[case.get("workspace", case["suite"])].append(case)
    for group, rows in sorted(groups.items()):
        # Keep batch membership fixed when a run is resumed.
        rows = sorted(rows, key=lambda r: digest(r["id"]))
        for i in range(0, len(rows), per_batch):
            yield group, i // per_batch, rows[i:i + per_batch]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=("codex", "claude", "cursor"))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True, help="Directory of prepared per-workspace archives")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", choices=("pilot", "remainder", "full"), default="pilot")
    parser.add_argument("--suites", nargs="+", choices=("harbour", "aster"), default=["harbour", "aster"])
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    manifest = read(args.manifest)
    cases = [r for r in manifest["cases"] if r["suite"] in args.suites and r["target"] != "access"
             and (args.stage == "full" or r["pilot"] == (args.stage == "pilot"))]
    args.out.mkdir(parents=True, exist_ok=True)
    work = list(batches(cases, args.batch_size))
    citations_text = {}
    for folder in args.corpus.glob("aster*/documents/*.txt"):
        citations_text[folder.stem] = normalized(folder.read_text())

    def run(item):
        group, index, rows = item
        batch = args.out / f"{group}-{index:03d}.json"
        if batch.exists():
            saved = read(batch)
            if saved.get("ids") == [r["id"] for r in rows] and not saved.get("error"):
                return saved
        result = {"ids": [r["id"] for r in rows], "workspace": group}
        try:
            corpus = (args.corpus / group).resolve(strict=True)
            outputs, seconds = run_cli(args.tool, corpus, prompt_for(rows), batch.resolve())
            result.update(outputs=outputs, seconds=seconds, grades=grade(rows, outputs, citations_text))
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            result["error"] = str(exc)
        write(batch, result)
        print(batch.stem, result.get("error", f"{len(result.get('outputs', {}))}/{len(rows)}"), flush=True)
        return result

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, work))
    grades = [row for batch in results for row in batch.get("grades", [])]
    times = [batch["seconds"] for batch in results if "seconds" in batch]
    write(args.out / "summary.json", {
        "system": args.tool, "cases": len(cases), "answered_or_abstained": sum(r["available"] for r in grades),
        "batch_failures": sum("error" in r for r in results),
        "batch_duration_median_sec": statistics.median(times) if times else None,
        "grades": grades,
    })


if __name__ == "__main__":
    main()
