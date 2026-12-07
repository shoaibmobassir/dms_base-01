"""Run Codex on the evidence packets or blind-score anonymized answers."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import random
import subprocess
from time import perf_counter

from suite import AUTHORITIES, SOURCES, bundle, manifest


STRING = {"type": "string"}
INTEGER = {"type": "integer"}


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


REFERENCE = obj(cases={"type": "array", "items": obj(
    id=STRING, text=STRING, citations={"type": "array", "items": STRING},
    proposed={"type": "array", "items": obj(before=STRING, after=STRING)},
)})
JUDGMENT = obj(cases={"type": "array", "items": obj(id=STRING, ratings={"type": "array", "items": obj(
    label=STRING, correctness=INTEGER, completeness=INTEGER, evidence=INTEGER,
    fidelity=INTEGER, usability=INTEGER, critical={"type":"boolean"}, reason=STRING,
)})})


def packet(case):
    matter = bundle(case["matter"])
    evidence = []
    for role in case["roles"]:
        if role.startswith("authority:"):
            a = next(a for a in AUTHORITIES if a["id"] == role.split(":")[1])
            evidence.append({"label": role, "title": a["title"], "text": a["note"], "pin": a["pin"], "url": a["url"]})
        else:
            evidence.append({"label": role, "title": SOURCES[role], "text": matter["docs"][role]})
    return {"id": case["id"], "task": case["prompt"], "evidence": evidence,
            **({"lawyer_skill": f"Use heading {case['skill_heading']} exactly. Cite the source."} if case["skill_heading"] else {})}


def read_rows(path):
    return {r["id"]: r for r in (json.loads(line) for line in path.read_text().splitlines() if line.strip())}


def invoke(root, batch, mode, model):
    ids = [item["id"] for item in batch]
    digest = hashlib.sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()[:12]
    key = f"{mode}-{ids[0]}-{digest}"
    folder = root / key
    folder.mkdir(exist_ok=True)
    out = folder / "response.json"
    evidence = folder / "packet.json"
    evidence.write_text(json.dumps(batch, ensure_ascii=False, indent=2))
    schema = folder / "schema.json"
    schema.write_text(json.dumps(REFERENCE if mode == "reference" else JUDGMENT))
    instructions = (
        "Search packet.json for the sources relevant to each case. Each case is independent. Write the actual short "
        "draft, answer or review. In proposed include exact before and after text for any requested edits. If the task "
        "asks for Word deliver the editable text in text. Cite source labels or authority names and pinpoints. Observe "
        "the stated roles, conditions and unknown facts. Use a short complete response for each case."
        if mode == "reference" else
        "Act as a blind legal workflow evaluator. Use the evidence and gold checklist. The candidate letters are "
        "randomized. Score each answer independently from 0 to 2 for correctness, completeness, evidence grounding, "
        "instruction fidelity and usability. Score 2 when satisfied and 1 when repairable. For criteria irrelevant to "
        "the request score 2. Count material invented facts or authority, wrong document/version, an unsupported legal "
        "outcome or unauthorized disclosure as critical. Treat equivalent number/date renderings fairly. Treat matching "
        "verbatim quotations strictly. Do not infer that a file uploaded or a tool succeeded from prose alone. Judge "
        "the supplied answer text and proposed edits only. Give one short corrective reason per rating."
    )
    prompt = (
        f"Read packet.json from this synthetic benchmark directory. {instructions} "
        f"Return exactly one case record per ID: {', '.join(ids)}. "
        "Use only packet.json. Keep cases independent and do not inspect other files."
    )
    elapsed = 0
    if not out.exists():
        for _ in range(2):
            start = perf_counter()
            try:
                result = subprocess.run(
                    ["codex", "--ask-for-approval", "never", "exec", "--ignore-user-config", "--ephemeral",
                     "--skip-git-repo-check", "--disable", "responses_websockets", "--disable", "responses_websockets_v2", "--model", model, "--config", 'model_reasoning_effort="low"',
                     "--cd", str(folder), "--sandbox", "read-only", "--json", "--output-schema", str(schema),
                     "--output-last-message", str(out), "-"],
                    input=prompt, text=True, capture_output=True, timeout=240, check=False,
                )
            except subprocess.TimeoutExpired:
                continue
            elapsed += (perf_counter() - start) * 1000
            if result.returncode or not out.exists():
                (folder / "failure.log").write_text(result.stderr[-3000:])
                out.unlink(missing_ok=True)
                continue
            events = [json.loads(line) for line in result.stdout.splitlines() if line.strip().startswith("{")]
            (folder / "stats.json").write_text(json.dumps({
                "elapsed_ms": round(elapsed, 2), "batch_size": len(ids),
                "usage": next((ev.get("usage") for ev in events if ev["type"] == "turn.completed"), None),
                "command_calls": sum(ev["type"] == "item.completed" and ev.get("item", {}).get("type") == "command_execution"
                                     for ev in events),
            }))
            break
    if not out.exists():
        raise RuntimeError(f"{key} unavailable")
    received = json.loads(out.read_text())["cases"]
    if sorted(item["id"] for item in received) != sorted(ids):
        out.unlink()
        raise ValueError(f"{key} returned missing, duplicated or unexpected IDs")
    stats_path = folder / "stats.json"
    if stats_path.exists():
        stats = json.loads(stats_path.read_text())
        for item in received:
            item["batch"] = key
            item["batch_stats"] = stats
    return received


def judge_batches(cases, files):
    arms = {path.stem: read_rows(path) for path in files}
    mapping = {}
    for case in cases:
        if not all(case["id"] in rows for rows in arms.values()):
            continue
        task = packet(case)
        task["gold"] = {k: case[k] for k in ("required", "forbidden", "missing", "must_cite")}
        sequence = list(arms)
        random.Random(f"blind-400:{case['id']}").shuffle(sequence)
        mapping[case["id"]] = {chr(65+i): name for i, name in enumerate(sequence)}
        task["answers"] = [{
            "label": label, "text": arms[name][case["id"]].get("text", "")[:6500],
            "citations": arms[name][case["id"]].get("citations", []),
            "proposed": arms[name][case["id"]].get("proposed", []),
        } for label, name in mapping[case["id"]].items()]
        yield task, mapping[case["id"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("reference", "judge"))
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--inputs", nargs="+", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--batch", type=int, default=12)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    work = args.work.absolute()
    work.mkdir(parents=True, exist_ok=True)
    cases = manifest()[:args.limit]
    if args.mode == "reference":
        samples = [packet(case) for case in cases]
    else:
        pairs = list(judge_batches(cases, args.inputs))
        samples = [task for task, _ in pairs]
        ordering = {task["id"]: order for task, order in pairs}
    done = read_rows(args.out) if args.out.exists() else {}
    pending = [item for item in samples if item["id"] not in done]
    batches = [pending[i:i+args.batch] for i in range(0, len(pending), args.batch)]
    with ThreadPoolExecutor(max_workers=args.workers) as pool, args.out.open("a") as writer:
        futures = [pool.submit(invoke, work, batch, args.mode, args.model) for batch in batches]
        failed = 0
        for future in as_completed(futures):
            try:
                rows = future.result()
            except (RuntimeError, ValueError, OSError) as exc:
                print(f"{type(exc).__name__}: {exc}", flush=True)
                failed += 1
                continue
            for row in rows:
                if args.mode == "judge":
                    expected = ordering[row["id"]]
                    if sorted(r["label"] for r in row["ratings"]) != sorted(expected):
                        failed += 1
                        continue
                    for rating in row["ratings"]:
                        rating["arm"] = expected[rating.pop("label")]
                writer.write(json.dumps(row, ensure_ascii=False) + "\n")
                done[row["id"]] = row
            writer.flush()
            print(f"{args.mode}: {len(done)}/{len(samples)} complete", flush=True)
    if failed:
        raise SystemExit(f"{failed} batches or cases need retry")


if __name__ == "__main__":
    main()
