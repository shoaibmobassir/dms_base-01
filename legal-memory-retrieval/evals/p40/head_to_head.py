"""Head-to-head on Codex's e2e384 holdout: the Assistant (live, through the API) vs Codex vs Claude Code vs Cursor
(plan 42).

All arms answer the same 127 scored cases (Codex excluded 3). Scored three ways:
  1. the frozen deterministic key (evals/p40/e2e384.py::score), with the live-row adjustment applied to every arm the
     same way (verified citation cards count as citing; real DOC-/MTR- ids and the matter's documents are known);
  2. a blind judge in DeepSeek's family (DeepSeek-V4-Pro — the Assistant's own family);
  3. a blind judge in Anthropic's family (Claude Opus 5.5 through Claude Code — Claude Code's own family).
Each judge sees the documents, the request and the key, and the answers shuffled under letters. Two judges from the
two families most likely to favour one arm are reported side by side.

    python -m evals.p40.head_to_head build          # collect answers into results/h2h_holdout_answers.jsonl
    python -m evals.p40.head_to_head judge --judge deepseek
    python -m evals.p40.head_to_head judge --judge claude
    python -m evals.p40.head_to_head report
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals.p40.common import chat, md_table, parse_json
from evals.p40.e2e384 import RESULTS, cases, doc_block, recorded, summarise
from evals.p40.e2e384_judge import JUDGE
from evals.p40.x17_replay import live_case, live_row

ANSWERS = RESULTS / "h2h_holdout_answers.jsonl"
TAG = "_v6"          # plan 43 build; judges see the whole matter record and ordered citation cards (v1 saw only the case packet)
SOURCES = {
    # The shipped build (plan 43: precedent anchor, writing contracts v2, dropped-connection retry; skill router off), replayed on fresh
    # copies of the documents (cohort 20: H2H_COHORT=20).
    "Assistant": ("live", [RESULTS / "x17" / "final44b_holdout_cohort20.jsonl"]),
    "Codex": ("codex", None),
    "Claude Code": ("raw", RESULTS / "e2e384_holdout_claude_raw.jsonl"),
    "Cursor": ("raw", RESULTS / "e2e384_holdout_cursor_raw.jsonl"),
}
NOTE = ("The record below is the whole matter, with each document's real id (DOC-…) and the matter number. Some "
        "assistants were given only some of these documents; judge every answer against this whole record. 'Citation "
        "cards' list, in order, the documents an answer's numbered markers [1], [2]… open in the product; a "
        "'Sources:' line lists documents an answer cited. In the product, the editable copy of the executed "
        "agreement that edit requests attach is titled 'Executed Agreement - Review Copy'; editing it is editing "
        "the executed agreement.")


def _rows(path: Path) -> dict[str, dict]:
    return {json.loads(l)["id"]: json.loads(l) for l in path.read_text().splitlines() if l.strip()} if path.exists() else {}


def answer_text(row: dict) -> str:
    t = row.get("text") or ""
    if row.get("cards"):
        return t + "\n\nCitation cards:\n" + "\n".join(
            f"[{c['ref']}] {c.get('title') or c.get('document_id')} ({c.get('document_id')})" for c in row["cards"])
    if row.get("citations") and isinstance(row["citations"][0], str):
        t += "\n\nSources: " + "; ".join(row["citations"])
    for p in row.get("proposed") or []:
        if isinstance(p, dict):
            t += f"\n```edit\nBefore: {p.get('before', '')}\nAfter: {p.get('after', '')}\n```"
    return t


def build() -> None:
    items = {c["id"]: c for c in cases() if c["split"] == "holdout" and not c.get("excluded")}
    out = []
    for arm, (kind, path) in SOURCES.items():
        if kind == "codex":
            rows = recorded("codex_reference.jsonl")
        else:
            rows = {}
            for pth in (path if isinstance(path, list) else [path]):
                rows.update(_rows(pth))
        for i, c in items.items():
            if i not in rows:
                continue
            r = live_row(c, rows[i]) if kind == "live" else rows[i]
            shown = {**rows[i], "citations": None} if rows[i].get("cards") else r
            if kind == "live" and rows[i].get("proposed"):
                # Codex's driver appends each accepted edit's new text to the answer; the answer already shows the
                # edits, so the judge sees it once (the proposals stay on the row for the key).
                text = shown.get("text") or ""
                tail = "\n" + "\n".join(p.get("after") or "" for p in rows[i]["proposed"])
                if text.endswith(tail):
                    text = text[: -len(tail)]
                shown = {**shown, "text": text, "proposed": None}
            out.append({"arm": arm, "id": i, "row": r, "text": answer_text(shown)})
    ANSWERS.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out))
    print({a: sum(1 for x in out if x["arm"] == a) for a in SOURCES})


def matter_record(case: dict) -> str:
    """Every document of the case's matter as stored in the replay database (cohort 0: the ids the Assistant saw)."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    from app.config import settings

    import os

    n = int(case["id"].split("-")[0]) + 24 * int(os.environ.get("H2H_COHORT", "0"))   # the copy the Assistant used
    mid = f"MTR-2025-76{n:03d}"
    with use_firm(settings.default_firm_id), connect() as conn:
        docs = conn.execute(
            """SELECT d.document_id, d.title, d.matter_id, coalesce(v.body, d.body) AS body FROM documents d
               LEFT JOIN document_versions v ON v.document_id = d.document_id AND v.version_number = 1
               WHERE d.matter_id IN (%s, %s) ORDER BY d.document_id""", (mid, mid + "-EDIT")).fetchall()
    if not docs:
        return doc_block(case)
    return f"Matter {mid}\n\n" + "\n\n".join(
        f'<document id="{d["document_id"]}" title="{d["title"]}">\n{d["body"]}\n</document>' for d in docs)


def _judge_call(judge: str, body: str) -> str:
    if judge == "deepseek":
        return chat([{"role": "system", "content": JUDGE}, {"role": "user", "content": body}],
                    model="DeepSeek-V4-Pro", max_tokens=2000, json_mode=True)["text"]
    with tempfile.TemporaryDirectory(prefix="judge-") as cwd:
        r = subprocess.run(["claude", "-p", "--model", "claude-opus-5-5", "--output-format", "json",
                            "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "",
                            "--disallowedTools", "Bash Read Edit Write WebFetch WebSearch Glob Grep Task"],
                           input=f"{JUDGE}\n\n{body}", capture_output=True, text=True, cwd=cwd, timeout=600)
        return json.loads(r.stdout).get("result") or ""


def judge(which: str, workers: int) -> None:
    by_case: dict[str, dict[str, str]] = {}
    for line in ANSWERS.read_text().splitlines():
        x = json.loads(line)
        by_case.setdefault(x["id"], {})[x["arm"]] = x["text"]
    cs = {c["id"]: c for c in cases()}
    out_path = RESULTS / f"h2h_holdout_judge_{which}{TAG}.jsonl"
    done = set(_rows(out_path))

    def one(cid: str) -> dict:
        case, answers = cs[cid], by_case[cid]
        arms = sorted(answers)
        random.Random(f"{cid}-{which}").shuffle(arms)
        letters = {chr(65 + k): a for k, a in enumerate(arms)}
        key = case["gold"]
        import os

        note = NOTE + (" The answers were written against separate copies of this matter, so their DOC- and MTR- "
                       "numbers can differ from the record's; do not count a different number against an answer."
                       if os.environ.get("H2H_IDS_MAY_DIFFER") else "")
        body = (f"{note}\n\nRecord:\n{matter_record(case)}\n\n"
                + (f"Lawyer's selected skill: {case['lawyer_skill']}\n\n" if case.get("lawyer_skill") else "")
                + f"Request: {case['task']}\n\nKey: must contain {key['required']}; must not rely on "
                  f"{key['forbidden']}; must cite {key['must_cite']}; evidence is missing: {key['missing']}.\n\n"
                + "\n\n".join(f"=== Answer {L} ===\n{answers[a][:6000]}" for L, a in letters.items()))
        try:
            g = parse_json(_judge_call(which, body)).get("grades", {})
        except Exception as exc:
            return {"id": cid, "_error": str(exc)[:200]}
        res = {"id": cid}
        for L, a in letters.items():
            x = g.get(L) or {}
            res[a] = {"total": sum(int(x.get(k, 0) or 0) for k in ("correctness", "completeness", "evidence",
                                                                   "fidelity", "usability")),
                      "critical": bool(x.get("critical")), "reason": x.get("reason", "")}
        return res

    todo = [c for c in sorted(by_case) if c not in done]
    with ThreadPoolExecutor(workers) as ex, out_path.open("a") as f:
        for r in ex.map(one, todo):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
    print(f"judged {len(todo)} cases -> {out_path}")


def report() -> None:
    items = [c for c in cases() if c["split"] == "holdout"]
    adj = [live_case(c) for c in items]
    answers: dict[str, dict[str, dict]] = {}
    for line in ANSWERS.read_text().splitlines():
        x = json.loads(line)
        answers.setdefault(x["arm"], {})[x["id"]] = x["row"]
    rows = []
    for arm in SOURCES:
        if arm in answers:
            s = summarise(arm, adj, answers[arm])
            rows.append({k: v for k, v in s.items() if k in ("arm", "n", "pass %", "required %", "invented figs",
                                                             "invented terms", "superseded mentioned", "edit exact",
                                                             "extra oblig.", "chatter", "_families")})
    md = "# Head-to-head on Codex's e2e384 holdout\n\n## Deterministic key (same adjustment for every arm)\n\n"
    md += md_table(rows, [k for k in rows[0] if not k.startswith("_")])
    fams = sorted(rows[0]["_families"])
    md += "\n\n" + md_table([{"arm": r["arm"], **{f[:10]: r["_families"].get(f, "-") for f in fams}} for r in rows],
                            ["arm"] + [f[:10] for f in fams])
    for which in ("deepseek", "claude"):
        js = [j for j in _rows(RESULTS / f"h2h_holdout_judge_{which}{TAG}.jsonl").values() if "_error" not in j]
        if not js:
            continue
        common = [j for j in js if all(a in j for a in answers)]
        t = []
        for arm in answers:
            g = [j[arm] for j in common]
            t.append({"arm": arm, "cases": len(g), "mean /10": round(sum(x["total"] for x in g) / max(1, len(g)), 2),
                      "pass (>=8, no critical)": f"{sum(x['total'] >= 8 and not x['critical'] for x in g)}/{len(g)}",
                      "critical": sum(x["critical"] for x in g)})
        name = "DeepSeek-V4-Pro (Assistant's family)" if which == "deepseek" else "Claude Opus 5.5 (Claude Code's family)"
        md += f"\n\n## Blind judge: {name}\n\n" + md_table(t, list(t[0]))
        md += "\n\nCritical reasons:\n" + "\n".join(f"- {j['id']} {a}: {j[a]['reason']}" for j in common
                                                     for a in answers if j[a]["critical"])
    (RESULTS / "h2h_holdout.md").write_text(md + "\n")
    print(md)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "judge", "report"])
    ap.add_argument("--judge", choices=["deepseek", "claude"], default="deepseek")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    {"build": build, "report": report}.get(a.cmd, lambda: judge(a.judge, a.workers))()
