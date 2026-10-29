#!/usr/bin/env python3
"""Turn Harvey LAB's firm-knowledge tasks into gold questions for the lab firm (plan 29 W9).

A task is kept only when every matter its answer names is in the lab firm, so the question can be answered from what
the firm holds. Each line keeps the task's own words, the matters (C&H numbers and our matter ids) and the criteria a
grader checks.

    python scripts/lab_firm_gold.py <path to tasks/firm-knowledge> [--manifest var/lab/manifest.json]

Writes evals/lab_firm_gold.jsonl. Reads the matter ids from legal_memory_lab (DATABASE_URL), so run it after the seed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root")
    ap.add_argument("--manifest", default=str(ROOT / "var" / "lab" / "manifest.json"))
    ap.add_argument("--out", default=str(ROOT / "evals" / "lab_firm_gold.jsonl"))
    a = ap.parse_args()
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    held = {m["number"] for m in json.loads(Path(a.manifest).read_text())["matters"]}
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        ids = {r["matter_code"]: r["matter_id"] for r in conn.execute(
            "SELECT matter_code, matter_id FROM matters WHERE firm_id = %s AND matter_code IS NOT NULL", (settings.default_firm_id,))}
    lines = []
    for f in sorted(Path(a.root, "tasks").glob("*/task.json")):
        t = json.loads(f.read_text())
        numbers = sorted(set(re.findall(r"\b1\d{3}-\d{5}\b", json.dumps(t["criteria"]))))
        if not numbers or not set(numbers) <= held:
            continue
        question = re.split(r"\n\s*Output:", t["instructions"])[0].strip()
        lines.append({"task": t["id"], "title": t["title"], "question": question,
                      "matters": [{"number": n, "matter_id": ids.get(n)} for n in numbers],
                      "criteria": [{"id": c["id"], "title": c["title"], "check": c["match_criteria"]} for c in t["criteria"]],
                      "source": "harvey-labs tasks/firm-knowledge (MIT)", "must_abstain": False})
    missing = [m["number"] for x in lines for m in x["matters"] if not m["matter_id"]]
    Path(a.out).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    print(f"{len(lines)} questions → {a.out}" + (f"; matters not in the database yet: {sorted(set(missing))}" if missing else ""))


if __name__ == "__main__":
    main()
