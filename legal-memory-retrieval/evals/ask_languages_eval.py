"""Ask the Firm in five languages: the same questions, with the language step off and on (plan 47).

Runs in process against a seeded Aster Rowe database, calling the configured models. It writes nothing to the
database. Point DATABASE_URL / APP_DATABASE_URL at a private clone.

    python evals/ask_languages_eval.py --arm off --out var/lang/off.json
    python evals/ask_languages_eval.py --arm on  --out var/lang/on.json
    python evals/ask_languages_eval.py --report var/lang/off.json var/lang/on.json

Per question and language:
    evidence   a document stating the gold fact is among the passages the writer was given
    correct    fact: the gold fact is in the shown answer; unanswerable or walled: Ask abstained, nothing leaked
    language   the shown answer is in the language of the question
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.km import answer, language  # noqa: E402

DATASET = Path(__file__).with_name("ask_languages_gold.json")
LANGS = ("en", "hi", "hi-Latn", "ar", "ur")
FIRM = "FIRM-00002"


def _members() -> dict[str, str]:
    with use_firm(FIRM), connect() as conn:
        return {r["email"].lower(): r["member_id"] for r in conn.execute("SELECT member_id, email FROM members")}


def _script(text: str) -> str:
    counts: dict[str, int] = defaultdict(int)
    for c in text:
        if c.isalpha():
            counts[unicodedata.name(c, "?").split()[0]] += 1
    return max(counts, key=counts.get) if counts else ""


def _in_language(lang: str, text: str) -> bool:
    if not text:
        return False
    script = _script(text)
    if lang == "hi":
        return script == "DEVANAGARI"
    if lang in {"ar", "ur"}:
        return script == "ARABIC"
    if lang == "hi-Latn":
        return script == "LATIN" and language.may_need_translation(text)
    return script == "LATIN"


def _has_gold(gold: str, result: dict) -> bool:
    english = result.get("english") or {}
    texts = [str(result.get(k) or "") for k in ("key_finding", "answer")]
    checked = [str(english.get(k) or "") for k in ("key_finding", "answer")] if english else texts
    wanted = language._figures(gold)
    if wanted:  # figures must be in what the lawyer reads
        return not (wanted - language._figures(" ".join(texts)))
    return gold.casefold() in " ".join(checked + texts).casefold()


def grade(rows: list[dict], cases: dict[str, dict]) -> list[dict]:
    for r in rows:
        case = cases[r["qid"]]
        answerable = case["kind"] == "fact"
        support = set(case["supporting_titles"])
        r["evidence"] = bool(support & set(r.get("passages") or [])) if answerable else None
        shown = " ".join(str(r.get(k) or "") for k in ("key_finding", "answer"))
        r["leak"] = bool(case.get("forbidden_figure") and case["forbidden_figure"] in language._figures(
            shown + json.dumps([r.get("english_answer"), r.get("passages")], ensure_ascii=False)))
        r["correct"] = (not r.get("abstained") and bool(r.get("_has_gold"))) if answerable else (
            bool(r.get("abstained")) and not r["leak"])
        r["in_language"] = _in_language(r["lang"], shown) if answerable and not r.get("abstained") else None
        if r.get("error"):
            r["correct"] = False
    return rows


def _rate(rows: list[dict], key: str) -> str:
    values = [r[key] for r in rows if r.get(key) is not None]
    return f"{sum(values)}/{len(values)}" if values else "-"


def report(paths: list[str]) -> None:
    for path in paths:
        rows = json.loads(Path(path).read_text())["rows"]
        print(f"\n{path}")
        print(f"{'language':<9} {'evidence':>9} {'correct':>9} {'abstain-ok':>11} {'in-lang':>8} {'p50 s':>6} {'p95 s':>6} errors")
        for lang in (*LANGS, "all"):
            mine = [r for r in rows if lang == "all" or r["lang"] == lang]
            if not mine:
                continue
            answerable = [r for r in mine if r["kind"] == "fact"]
            refused = [r for r in mine if r not in answerable]
            # total_ms covers search, writing and checking; the two language steps sit either side of it.
            secs = sorted(sum((r["timings"] or {}).get(k, 0) for k in ("understand_ms", "total_ms", "localise_ms")) / 1000
                          for r in mine if r.get("timings"))
            p50 = statistics.median(secs) if secs else 0
            p95 = secs[min(len(secs) - 1, int(len(secs) * 0.95))] if secs else 0
            print(f"{lang:<9} {_rate(answerable, 'evidence'):>9} {_rate(answerable, 'correct'):>9} "
                  f"{_rate(refused, 'correct'):>11} {_rate(answerable, 'in_language'):>8} {p50:>6.1f} {p95:>6.1f} "
                  f"{sum(bool(r.get('error')) for r in mine)}")
        print(f"wall leaks: {sum(bool(r.get('leak')) for r in rows)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("off", "on"))
    parser.add_argument("--out")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--langs", default=",".join(LANGS))
    parser.add_argument("--qids", default="")
    parser.add_argument("--report", nargs="+")
    args = parser.parse_args()
    if args.report:
        report(args.report)
        return 0
    settings.ask_languages_enabled = args.arm == "on"
    cases = {c["qid"]: c for c in json.loads(DATASET.read_text())}
    wanted = set(args.qids.split(",")) if args.qids else set(cases)
    members = _members()
    jobs = [(c, lang, members[c["as_member"].lower()]) for lang in args.langs.split(",")
            for c in cases.values() if c["qid"] in wanted]
    # One spy per thread would race on the module attribute, so it is installed once around all runs.
    rows: list[dict] = []
    gather = answer._gather
    captured: dict[str, dict] = {}

    def spy(conn, asked, member_id, scope):
        g = gather(conn, asked, member_id, scope)
        captured[asked.asked] = {"passages": [str(h.get("title")) for h in g.passages], "english": asked.english,
                                 "matters": [m.title for m in g.sc.matters]}
        return g

    answer._gather = spy

    def run(job):
        case, lang, member = job
        row = {"qid": case["qid"], "kind": case["kind"], "lang": lang, "question": case["questions"][lang]}
        try:
            with use_firm(FIRM), connect() as conn:
                result = answer.ask_the_firm(conn, row["question"], member)
        except Exception as exc:  # a crash is a result
            return {**row, **captured.get(row["question"], {}), "error": f"{type(exc).__name__}: {exc}"[:300]}
        cited = {str(c).upper() for c in result.get("citations") or []}
        gold = case["gold_answer"]
        print(case["qid"], lang, result.get("reason"), flush=True)
        return {
            **row, **captured.get(row["question"], {}),
            "reason": result.get("reason"), "status": result.get("status"), "abstained": bool(result.get("abstained")),
            "key_finding": result.get("key_finding"), "answer": result.get("answer"),
            "english_answer": result.get("english"), "language": result.get("language"), "citations": sorted(cited),
            "timings": result.get("latency_ms"),
            "_has_gold": None if gold in (None, "None") else _has_gold(str(gold), result),
        }

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(run, jobs))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"arm": args.arm, "rows": grade(rows, cases)}, indent=1, ensure_ascii=False, default=str))
    report([str(out)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
