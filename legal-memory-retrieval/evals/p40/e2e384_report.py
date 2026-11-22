"""Re-score every saved X13 run with the final scorer and write one consolidated table (plan 41).

    python -m evals.p40.e2e384_report
"""
from __future__ import annotations

import json
from pathlib import Path

from evals.p40.common import md_table, write_result
from evals.p40.e2e384 import RESULTS, cases, recorded, summarise

RECORDED = [("Codex reference", "codex_reference.jsonl"), ("MVP1 live, paced Pro (Codex run)", "mvp1_paced_pro.jsonl"),
            ("Release live, paced Pro (Codex run)", "release_paced_pro.jsonl"),
            ("MVP1 live, Flash burst (Codex run)", "mvp1_flash_burst.jsonl")]


def main() -> None:
    allc = cases()
    runs: dict[tuple[str, str, str], dict] = {}
    for p in sorted(RESULTS.glob("e2e384_*_raw.jsonl")):
        for line in p.read_text().splitlines():
            r = json.loads(line)
            model = r.get("model", "").split("-")[-1]
            runs.setdefault((r["arm"], model, ""), {})[r["id"]] = r
    out = []
    for split in ("dev", "val", "holdout"):
        items = [c for c in allc if c["split"] == split]
        ids = {c["id"] for c in items}
        for name, fn in RECORDED:
            rec = recorded(fn)
            sub = [c for c in items if c["id"] in rec]
            if sub:
                out.append({"split": split, **summarise(name, sub, rec)})
        for (arm, model, _), rows in sorted(runs.items()):
            got = {i: r for i, r in rows.items() if i in ids}
            if len(got) >= len(ids) - 1:
                out.append({"split": split, **summarise(f"{arm} ({model})", items, got)})
    cols = ["split"] + [k for k in out[0] if k not in ("split",) and not k.startswith("_")]
    md = "# X13 e2e384 — all runs re-scored with the final scorer\n\n" + md_table(out, cols)
    fams = sorted(out[0]["_families"])
    md += "\n\n## Pass by family\n\n" + md_table(
        [{"split": t["split"], "arm": t["arm"], **{f[:10]: t["_families"].get(f, "-") for f in fams}} for t in out],
        ["split", "arm"] + [f[:10] for f in fams])
    judges = sorted(RESULTS.glob("e2e384_*_judge.json"))
    if judges:
        md += "\n\n## Blind judge (Pro, Codex's five criteria, /10)\n\n"
        jrows = []
        for j in judges:
            for t in json.loads(j.read_text())["table"]:
                jrows.append({"run": j.stem.replace("_judge", ""), **t})
        md += md_table(jrows, list(jrows[0].keys()))
    write_result("e2e384_report", {"rows": [{k: v for k, v in t.items()} for t in out]}, md)
    print(md)


if __name__ == "__main__":
    main()
