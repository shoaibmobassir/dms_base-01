"""Competitor arms on the e2e384 cases: Claude Code and Cursor's agent, run headless (plan 42).

Each case gets exactly what the Assistant's writer gets as input — the documents, the lawyer's selected skill, the
request — and the same output format (drafts in a ```draft block, edits as Document / Before / After). Nothing about
the Assistant's internal contracts or checks is given. Every call runs in an empty directory with all tools disabled,
so the agent cannot read the repository, the answer key or other cases.

    python -m evals.p40.agent_cli_arm --agent claude --split holdout --workers 6
    python -m evals.p40.agent_cli_arm --agent cursor --split holdout --workers 4

Rows go to results/e2e384_<agent>_raw.jsonl in the e2e384 row format (resumable), so e2e384_report / e2e384_judge
score them with the other arms.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals.p40.e2e384 import RENDER, RESULTS, cases, user_message

INSTRUCTION = ("You are assisting a lawyer at a law firm. Answer the lawyer's request using only the documents "
               "supplied below. Do not use tools; reply with the answer only.\n\n" + RENDER)

TOOLS_OFF = "Bash Read Edit Write WebFetch WebSearch Glob Grep Task NotebookEdit TodoWrite"


def prompt_for(case: dict) -> str:
    return f"{INSTRUCTION}\n\n{user_message(case)}"


def call_claude(prompt: str, cwd: str, model: str | None) -> dict:
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
           "--setting-sources", "", "--disallowedTools", TOOLS_OFF]
    if model:
        cmd += ["--model", model]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=600)
    data = json.loads(r.stdout)
    usage = data.get("usage") or {}
    models = list((data.get("modelUsage") or {}).keys())
    return {"text": data.get("result") or "", "model": ",".join(models) or (model or "default"),
            "tokens": sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                           "cache_read_input_tokens", "output_tokens")),
            "cost_usd": data.get("total_cost_usd"), "error": data.get("is_error") and data.get("result")}


def call_cursor(prompt: str, cwd: str, model: str | None) -> dict:
    cmd = ["cursor-agent", "-p", "--mode", "ask", "--output-format", "json", "--trust", "--workspace", cwd]
    if model:
        cmd += ["--model", model]
    r = subprocess.run(cmd + [prompt], capture_output=True, text=True, cwd=cwd, timeout=600)
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return {"text": "", "model": model or "default", "error": (r.stderr or r.stdout)[:300]}
    return {"text": data.get("result") or "", "model": data.get("model") or model or "default",
            "error": data.get("is_error") and data.get("result")}


AGENTS = {"claude": call_claude, "cursor": call_cursor}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=sorted(AGENTS), required=True)
    ap.add_argument("--split", default="holdout")
    ap.add_argument("--model")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    arm = {"claude": "ClaudeCode", "cursor": "Cursor"}[a.agent]
    out = RESULTS / f"e2e384_{a.split}_{a.agent}_raw.jsonl"
    done = {json.loads(l)["id"] for l in out.read_text().splitlines()} if out.exists() else set()
    items = [c for c in cases() if c["split"] in a.split.split(",") and c["id"] not in done][:a.limit]
    lock = threading.Lock()
    print(f"{arm}: {len(items)} cases -> {out}", flush=True)

    def one(case: dict) -> None:
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix="e2e384-") as cwd:
            try:
                r = AGENTS[a.agent](prompt_for(case), cwd, a.model)
            except Exception as exc:
                r = {"text": "", "model": a.model or "default", "error": f"{type(exc).__name__}: {exc}"[:300]}
        row = {"id": case["id"], "arm": arm, **r, "n_calls": 1, "model_s": round(time.time() - t0, 2),
               "wall_s": round(time.time() - t0, 2)}
        if not row.get("error"):
            row.pop("error", None)
        with lock, out.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if row.get("error"):
            print(f"{case['id']} error {row['error'][:120]}", flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, items))


if __name__ == "__main__":
    main()
