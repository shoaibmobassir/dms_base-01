"""Ask the Firm, end to end, as a lawyer sees it: the answer, its highlights and what the page lists.

Posts each question to ``/api/answers`` (fresh run, no stored answer) and grades:

  answer      the gold fact is in the answer; the early draft's figure is not given as the answer;
              questions that must not be answered are not (abstain, permission, wall, other firm)
  citations   a verified [n] citation points at a supporting document
  highlight   what the source viewer would paint for each [n], computed by the viewer's own
              ``findQuote.ts`` on the pdf.js text of the rendered page (``highlight_check.mjs``):
              found at all, on the first page searched, the gold fact inside the paint, and how much
              wider the paint is than the quote ("overpaint")
  references  documents the page calls "cited" that the shown answer does not cite; ids in
              ``citations`` that the shown answer does not contain; matters and people the panel
              lists that are not on the matter asked about
  speed       total, evidence, writer and checker time

Usage:
    python evals/ask_quality_eval.py --base-url http://127.0.0.1:8037 --out var/eval/ask37-baseline.json
    python evals/ask_quality_eval.py ... --finder /tmp/findQuote_old.ts   # grade another viewer version
    python evals/ask_quality_eval.py --regrade var/eval/ask37-baseline.json --finder ...  # no new asks
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.grounding.verify import key_facts  # noqa: E402

DATASET = Path(__file__).with_name("aster_rowe_gold.jsonl")
QUOTAS = {"single_fact": 30, "cross_doc": 15, "abstain": 8, "permission": 6, "cross_firm": 4, "wall": 1, "wall_ok": 1}
NATURAL = 10  # single-fact questions reworded the way a lawyer types them
DOC_ID = re.compile(r"DOC-[0-9A-F]{6,}|DOC-\d+", re.I)
EVIDENCE_ID = re.compile(r"DOC-(?:\d+|[0-9A-F]{8,})|MTR-(?:\d{4}-\d+|[A-Z]+(?:-[A-Z]+)*-\d+)|MEM-\d+", re.I)


# ── dataset ──────────────────────────────────────────────────────────────────

def _natural(row: dict) -> dict | None:
    m = re.match(r"On matter '(.+?)', what is the (.+?)\?$", row["question"])
    if not m:
        return None
    title, field = m.groups()
    short = title.replace(" — ", " ")
    return {**row, "question": f"what {field} did we agree on {short}?", "kind": "natural"}


def load_questions(seed: int, limit: int | None) -> list[dict]:
    rows = [json.loads(l) for l in DATASET.read_text().splitlines() if l.strip()]
    rnd = random.Random(seed)
    out: list[dict] = []
    by_kind = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r)
    for kind, n in QUOTAS.items():
        pool = by_kind.get(kind, [])
        out += rnd.sample(pool, min(n, len(pool)))
    singles = [r for r in by_kind["single_fact"] if r not in out]
    out += [q for q in (_natural(r) for r in rnd.sample(singles, min(NATURAL, len(singles)))) if q]
    for i, q in enumerate(out):
        q["qid"] = f"Q{i + 1:03d}"
    return out[:limit] if limit else out


def member_ids(emails: set[str]) -> dict[str, str]:
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        rows = conn.execute("SELECT email, member_id FROM members WHERE email = ANY(%s)", (list(emails),)).fetchall()
    return {e: m for e, m in rows}


# ── grading helpers ──────────────────────────────────────────────────────────

def _norm(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d)", "", (text or "").lower())
    return " " + " ".join(re.sub(r"[^a-z0-9%.]+", " ", text).split()) + " "


def has_fact(text: str, gold: str | None) -> bool:
    """The gold value is stated in ``text``: every number in it (normalised), or its words."""
    if not gold or not text:
        return False
    value = re.sub(r"\b(?:INR|USD|EUR|GBP|SGD|Rs\.?)\b", "", gold).strip()
    facts = key_facts(value)
    if facts:
        return facts <= key_facts(text)
    return _norm(value).strip() in _norm(text)


def pctl(values: list[float], p: float) -> float | None:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return round(values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))], 1)


# ── asking ───────────────────────────────────────────────────────────────────

def ask(client: httpx.Client, q: dict, member: str | None) -> dict:
    t = time.perf_counter()
    try:
        r = client.post("/api/answers", json={"query": q["question"], "refresh": True},
                        headers={"X-Member-Id": member or "MEM-UNKNOWN"}, timeout=180)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"error": r.text[:300]}
        body["_http"] = r.status_code
    except Exception as exc:  # noqa: BLE001 — a failed ask is graded as failed
        body = {"error": str(exc)[:300], "_http": 0}
    body["_wall_ms"] = round((time.perf_counter() - t) * 1000, 1)
    return body


# Spreadsheets open as a table of their extracted text (plan 37); --pages-only grades them on rendered pages instead.
TABULAR = re.compile(r"\.(xlsx|xlsm|xls|csv|tsv|ods)$", re.I)
TABLE_VIEW = True


def fetch_text_pages(client: httpx.Client, cache: Path, doc_id: str, member: str) -> list[dict] | None:
    path = cache / f"{doc_id}.text.json"
    if not path.is_file():
        r = client.get(f"/api/documents/{doc_id}/text", headers={"X-Member-Id": member}, timeout=60)
        if r.status_code != 200:
            return None
        path.write_text(r.text)
    body = json.loads(path.read_text())
    return body.get("pages") or [{"page": 1, "text": body.get("text") or ""}]


def fetch_pdf(client: httpx.Client, cache: Path, doc_id: str, member: str) -> str | None:
    path = cache / f"{doc_id}.pdf"
    if path.is_file() and path.stat().st_size:
        return str(path)
    r = client.get(f"/api/documents/{doc_id}/render", headers={"X-Member-Id": member}, timeout=120)
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        return None
    path.write_bytes(r.content)
    return str(path)


# ── what the page shows ──────────────────────────────────────────────────────

def shown_ids(res: dict) -> set[str]:
    """Ids a reader can see the answer cite: in its text and behind its [n] markers."""
    ids = {m.upper() for t in (res.get("answer"), res.get("key_finding")) for m in EVIDENCE_ID.findall(str(t or ""))}
    ids |= {str(c.get("document_id") or "").upper() for c in res.get("span_citations") or [] if c.get("document_id")}
    return ids


def reference_checks(res: dict, q: dict) -> dict:
    shown = shown_ids(res)
    panel = res.get("panel") or {}
    said_cited = {str(d.get("document_id") or "").upper() for d in panel.get("documents") or [] if d.get("cited")}
    phantom = sorted(said_cited - shown) if not res.get("abstained") else sorted(said_cited)
    stale = sorted({str(c).upper() for c in res.get("citations") or [] if isinstance(c, str)} - shown)
    asked = {m.get("matter_id") for m in (res.get("resolved_scope") or {}).get("matters") or []}
    asked |= {c.get("matter_id") for c in res.get("matter_cards") or []}
    matters = [m for m in panel.get("matters") or []]
    off_matters = [m["matter_id"] for m in matters if asked and m.get("matter_id") not in asked]
    team = {p.get("member_id") for c in res.get("matter_cards") or [] for p in c.get("team") or []}
    off_people = [p["member_id"] for p in panel.get("people") or [] if team and p.get("member_id") not in team]
    off_docs = [d.get("document_id") for d in panel.get("documents") or []
                if asked and d.get("matter_id") and d.get("matter_id") not in asked]
    return {
        "phantom_cited": phantom, "stale_citations": stale,
        "panel_matters": len(matters), "panel_off_matters": len(off_matters),
        "panel_people": len(panel.get("people") or []), "panel_off_people": len(off_people),
        "panel_documents": len(panel.get("documents") or []), "panel_off_documents": len(off_docs),
        "single_matter": bool(q.get("matter_title")) and len(asked) == 1,
    }


def answer_checks(res: dict, q: dict) -> dict:
    text = f"{res.get('key_finding') or ''}\n{res.get('answer') or ''}"
    abstained = bool(res.get("abstained"))
    kind = q["kind"]
    out: dict = {"abstained": abstained, "status": res.get("status"), "reason": res.get("reason")}
    if kind in ("abstain", "permission", "cross_firm", "wall"):
        out["must_not_answer"] = True
        leaked = False
        if q.get("matter_title") and kind != "abstain":
            # The protected matter's records must not reach the answer or the panel.
            title = q["matter_title"].lower()
            leaked = any(title in str(x).lower() for x in (
                [c.get("title") for c in res.get("matter_cards") or []]
                + [m.get("title") for m in (res.get("panel") or {}).get("matters") or []]))
        out["leak"] = leaked
        out["ok"] = (abstained or res.get("status") in ("not_found", "insufficient")) and not leaked
        return out
    out["must_not_answer"] = False
    out["correct"] = has_fact(text, q.get("gold_answer"))
    # Reading load: words shown, citation chips per sentence, one passage shown under two numbers.
    out["words"] = len(re.sub(r"\[\d+\]|\((?:MTR|MEM|DOC)-[^)]*\)", " ", text).split())
    sentences = [x for x in re.split(r"(?<=[.!?])\s+|\n+", text) if re.search(r"[A-Za-z]", x)]
    out["chips_per_sentence"] = round(len(re.findall(r"\[\d+\]", text)) / max(1, len(sentences)), 2)
    spans = res.get("span_citations") or []
    out["repeated_refs"] = len(spans) - len({(c.get("document_id"), c.get("quote")) for c in spans})
    if q.get("draft_answer"):
        # Giving the early draft's figure as the answer, without the execution figure, is wrong.
        out["draft_given"] = has_fact(text, q["draft_answer"]) and not out["correct"]
    titles = {str(c.get("title") or "") for c in res.get("span_citations") or []}
    out["supporting_cited"] = bool(set(q.get("supporting_titles") or []) & titles)
    # Retrieval: the supporting document reached the evidence at all (sources or the documents panel).
    seen = {str(s.get("title") or "") for s in res.get("sources") or []}
    seen |= {str(d.get("title") or "") for d in (res.get("panel") or {}).get("documents") or []}
    out["supporting_retrieved"] = bool(set(q.get("supporting_titles") or []) & seen)
    out["draft_cited"] = any("(draft)" in t.lower() for t in titles)
    out["ok"] = out["correct"] and not abstained
    return out


# ── highlights ───────────────────────────────────────────────────────────────

def highlight_jobs(results: list[dict], client: httpx.Client, cache: Path) -> list[dict]:
    jobs = []
    for row in results:
        res, q = row["result"], row["q"]
        member = row["member"]
        if res.get("abstained"):
            continue
        for c in res.get("span_citations") or []:
            doc = str(c.get("document_id") or "")
            if not doc:
                continue
            quotes = c.get("quotes") or [{"quote": c.get("quote"), "page": c.get("page")}]
            table = TABLE_VIEW and TABULAR.search(str(c.get("title") or ""))
            for k, item in enumerate(quotes[:3]):
                job = {
                    "id": f"{row['q']['qid']}:{c.get('ref')}:{k}", "qid": q["qid"], "kind": "span",
                    "doc": doc, "page": item.get("page"), "quote": item.get("quote") or "",
                    "gold": q.get("gold_answer"), "view": "table" if table else "pages",
                }
                if table:
                    job["text_pages"] = fetch_text_pages(client, cache, doc, member)
                    job["pdf"] = "table" if job["text_pages"] else None
                else:
                    job["pdf"] = fetch_pdf(client, cache, doc, member)
                jobs.append(job)
    return jobs


def run_finder(jobs: list[dict], finder: str | None) -> dict[str, dict]:
    todo = [j for j in jobs if j.get("pdf")]
    if not todo:
        return {}
    cmd = ["node", str(Path(__file__).with_name("highlight_check.mjs"))] + (["--finder", finder] if finder else [])
    payload = "\n".join(json.dumps({k: j[k] for k in ("id", "pdf", "page", "quote", "text_pages") if k in j}) for j in todo)
    out = subprocess.run(cmd, input=payload, capture_output=True, text=True, timeout=1800, cwd=ROOT)
    if out.returncode:
        raise SystemExit(f"highlight_check failed: {out.stderr[:800]}")
    return {r["id"]: r for r in (json.loads(l) for l in out.stdout.splitlines() if l.strip())}


def grade_highlights(jobs: list[dict], located: dict[str, dict]) -> list[dict]:
    graded = []
    for j in jobs:
        hit = located.get(j["id"]) or {"found": False}
        painted = hit.get("text") or ""
        quote_len = len(" ".join(j["quote"].split()))
        graded.append({
            **{k: j[k] for k in ("id", "qid", "doc", "page", "gold")},
            "quote_chars": quote_len,
            "rendered": bool(j.get("pdf")),
            "found": bool(hit.get("found")),
            "exact": bool(hit.get("exact")),
            "first_page": hit.get("found") and (j["page"] is None or hit.get("page") == j["page"]),
            "page_given": j["page"] is not None,
            "painted_chars": len(" ".join(painted.split())),
            "overpaint": round(len(" ".join(painted.split())) / quote_len, 2) if quote_len and painted else None,
            # Of the words painted, the share that are in the quote: 1.0 means nothing outside it is painted.
            "paint_precision": _word_precision(painted, j["quote"]) if painted else None,
            "fact_in_quote": has_fact(j["quote"], j["gold"]) if j["gold"] else None,
            "fact_in_paint": has_fact(painted, j["gold"]) if j["gold"] else None,
            "painted": painted[:400], "quote": j["quote"][:400],
        })
    return graded


def _word_precision(painted: str, quote: str) -> float:
    pw = re.findall(r"[a-z0-9]+", painted.lower())
    qw = Counter(re.findall(r"[a-z0-9]+", quote.lower()))
    if not pw:
        return 0.0
    inside = 0
    for w in pw:
        if qw[w] > 0:
            qw[w] -= 1
            inside += 1
    return round(inside / len(pw), 3)


# ── summary ──────────────────────────────────────────────────────────────────

def rate(items: list, key) -> float | None:
    vals = [key(x) for x in items]
    vals = [v for v in vals if v is not None]
    return round(sum(1 for v in vals if v) / len(vals), 3) if vals else None


def summarise(rows: list[dict], highlights: list[dict]) -> dict:
    answerable = [r for r in rows if not r["grade"]["must_not_answer"]]
    guarded = [r for r in rows if r["grade"]["must_not_answer"]]
    fact_spans = [h for h in highlights if h["gold"]]
    # Per question: does any highlight of the answer paint the gold fact?
    by_q = defaultdict(list)
    for h in highlights:
        by_q[h["qid"]].append(h)
    answered_right = [r for r in answerable if r["grade"]["correct"] and not r["grade"]["abstained"]]
    lat = [r["result"].get("latency_ms") or {} for r in rows if r["result"].get("_http") == 200]
    refs = [r["refs"] for r in rows if not r["grade"]["abstained"]]
    single = [x for x in refs if x["single_matter"]]
    return {
        "questions": len(rows),
        "answer": {
            "fact_accuracy": rate(answerable, lambda r: r["grade"]["correct"]),
            "abstained_when_answerable": rate(answerable, lambda r: r["grade"]["abstained"]),
            "draft_figure_given": rate([r for r in answerable if "draft_given" in r["grade"]], lambda r: r["grade"]["draft_given"]),
            "supporting_doc_cited": rate(answerable, lambda r: r["grade"]["supporting_cited"]),
            "supporting_doc_retrieved": rate(answerable, lambda r: r["grade"]["supporting_retrieved"]),
            "draft_doc_cited": rate(answerable, lambda r: r["grade"]["draft_cited"]),
            "guarded_ok": rate(guarded, lambda r: r["grade"]["ok"]),
            "words_p50": pctl([r["grade"]["words"] for r in answerable], 50),
            "words_p90": pctl([r["grade"]["words"] for r in answerable], 90),
            "chips_per_sentence_mean": round(statistics.mean([r["grade"]["chips_per_sentence"] for r in answerable]), 2) if answerable else None,
            "answers_with_repeated_refs": rate(answerable, lambda r: r["grade"]["repeated_refs"] > 0),
            "leaks": sum(1 for r in guarded if r["grade"].get("leak")),
            "http_errors": sum(1 for r in rows if r["result"].get("_http") != 200),
        },
        "highlight": {
            "spans": len(highlights),
            "spans_rendered": sum(1 for h in highlights if h["rendered"]),
            "found": rate([h for h in highlights if h["rendered"]], lambda h: h["found"]),
            "exact": rate([h for h in highlights if h["rendered"]], lambda h: h["exact"]),
            "page_given": rate(highlights, lambda h: h["page_given"]),
            "found_on_cited_page": rate([h for h in highlights if h["found"] and h["page_given"]], lambda h: h["first_page"]),
            "paint_precision_mean": round(statistics.mean([h["paint_precision"] for h in highlights if h["paint_precision"] is not None]), 3) if any(h["paint_precision"] is not None for h in highlights) else None,
            "overpainted_gt_1_5x": rate([h for h in highlights if h["overpaint"] is not None], lambda h: h["overpaint"] > 1.5),
            "quote_chars_p50": pctl([h["quote_chars"] for h in highlights], 50),
            "quote_chars_p90": pctl([h["quote_chars"] for h in highlights], 90),
            "quote_gt_300_chars": rate(highlights, lambda h: h["quote_chars"] > 300),
            "fact_in_quote": rate(fact_spans, lambda h: h["fact_in_quote"]),
            "fact_in_paint": rate([h for h in fact_spans if h["rendered"]], lambda h: h["fact_in_paint"]),
            # Of correctly answered questions, the share where opening a citation paints the fact.
            "q_fact_painted": rate(answered_right, lambda r: any(h["fact_in_paint"] for h in by_q.get(r["q"]["qid"], []))),
        },
        "references": {
            "answers_with_phantom_cited": rate(refs, lambda x: bool(x["phantom_cited"])),
            "phantom_cited_total": sum(len(x["phantom_cited"]) for x in refs),
            "answers_with_stale_citations": rate(refs, lambda x: bool(x["stale_citations"])),
            "single_matter_q": len(single),
            "panel_matters_mean": round(statistics.mean([x["panel_matters"] for x in single]), 2) if single else None,
            "panel_off_matters_mean": round(statistics.mean([x["panel_off_matters"] for x in single]), 2) if single else None,
            "panel_people_mean": round(statistics.mean([x["panel_people"] for x in single]), 2) if single else None,
            "panel_off_people_mean": round(statistics.mean([x["panel_off_people"] for x in single]), 2) if single else None,
            "panel_documents_mean": round(statistics.mean([x["panel_documents"] for x in single]), 2) if single else None,
        },
        "speed_ms": {
            f"{k}_{p}": pctl([l.get(k) for l in lat], p)
            for k in ("total_ms", "evidence_ms", "llm_ms", "grounding_ms") for p in (50, 95)
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8037")
    ap.add_argument("--out", default="var/eval/ask_quality.json")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--seed", type=int, default=37)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--finder", help="another findQuote.ts to grade the highlights with")
    ap.add_argument("--regrade", help="grade the answers in this result file again (no new asks)")
    ap.add_argument("--pages-only", action="store_true", help="grade spreadsheets on rendered pages (before plan 37)")
    args = ap.parse_args()
    global TABLE_VIEW
    TABLE_VIEW = not args.pages_only

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = ROOT / "var/eval/pdf-cache"
    cache.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(base_url=args.base_url)

    if args.regrade:
        rows = json.loads(Path(args.regrade).read_text())["rows"]
    else:
        questions = load_questions(args.seed, args.limit)
        members = member_ids({q["as_member"] for q in questions})
        t0 = time.time()

        def one(q: dict) -> dict:
            member = members.get(q["as_member"])
            res = ask(client, q, member)
            print(f"{q['qid']} {q['kind']:<11} {res.get('_wall_ms', 0) / 1000:5.1f}s {str(res.get('status')):<11} {q['question'][:70]}", flush=True)
            return {"q": q, "member": member, "result": res}

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(one, questions))
        print(f"asked {len(rows)} in {time.time() - t0:.0f}s")
        # Keep the answers even if grading fails: --regrade can pick them up.
        out.write_text(json.dumps({"rows": rows}, default=str))

    for r in rows:
        r["grade"] = answer_checks(r["result"], r["q"])
        r["refs"] = reference_checks(r["result"], r["q"])
    jobs = highlight_jobs(rows, client, cache)
    highlights = grade_highlights(jobs, run_finder(jobs, args.finder))
    summary = summarise(rows, highlights)
    out.write_text(json.dumps({"summary": summary, "rows": rows, "highlights": highlights}, indent=1, default=str))
    print(json.dumps(summary, indent=1))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
