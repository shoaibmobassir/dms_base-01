"""S6 — which skill (procedure) should the Assistant load for this request? (plan 40, X3)

Arms: K0 today (no automatic selection: the lawyer picks from quick actions) · K1 BM25 over title+description ·
K2 MiniLM embeddings (local) · K3 model router over every description (Flash; K3p Pro) · K4 hybrid: embeddings
shortlist 8 → model picks.

Metrics: exact set (gold == chosen, equivalent duplicates merged), single-skill accuracy, "no skill" accuracy,
multi-skill recall, wrong-skill rate (a procedure loaded that the request did not need — the harmful error),
selection latency, prompt tokens.

    python -m evals.p40.s6_skill_select --split dev --arms K0,K1,K2,K3,K4
"""
from __future__ import annotations

import argparse
import json
import math
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from evals.p40.common import chat, md_table, p_stats, parse_json, write_result
from evals.p40.data.skills import canon, registry, split

_W = re.compile(r"[a-z0-9]+")
_STOP = set("a an the of to in on for and or with by from this that these those is are be our we you me my it its as at into "
            "each every all any please can could would should what which who how do does have has".split())


def _toks(t: str) -> list[str]:
    return [w for w in _W.findall(t.lower()) if w not in _STOP]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.4, b: float = 0.75):
        self.docs = [_toks(d) for d in docs]
        self.avg = sum(map(len, self.docs)) / len(self.docs)
        df = Counter(w for d in self.docs for w in set(d))
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.k1, self.b = k1, b

    def scores(self, q: str) -> list[float]:
        qt = _toks(q)
        out = []
        for d in self.docs:
            tf = Counter(d)
            s = 0.0
            for w in qt:
                if w in tf:
                    s += self.idf[w] * tf[w] * (self.k1 + 1) / (tf[w] + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
            out.append(s)
        return out


_EMB = None


def _embedder():
    global _EMB
    if _EMB is None:
        from sentence_transformers import SentenceTransformer

        _EMB = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    return _EMB


def _skill_text(s: dict) -> str:
    return f"{s['title']}. {s['description']}"


def pick_by_scores(skills, scores, threshold: float, margin: float) -> list[str]:
    order = sorted(range(len(skills)), key=lambda i: -scores[i])
    top = scores[order[0]]
    if top < threshold:
        return []
    return [skills[i]["id"] for i in order[:2] if scores[i] >= max(threshold, top - margin)]


ROUTER = """You choose which of the firm's skills (written procedures) the Assistant should load for a lawyer's request.
Skills:
{skills}

Rules:
- Choose a skill only when the request asks for the task the skill describes. A direct question about a document or the firm, a small edit, a translation or a thank-you needs no skill: return an empty list.
- If the request asks for two tasks in sequence, return both, in order. Never more than three.
- Use the ids exactly as listed.
Reply with JSON only: {{"skills": ["id", ...]}}"""


def router(skills: list[dict], request: str, model: str) -> tuple[list[str], dict]:
    listing = "\n".join(f"- {s['id']}: {s['title']} — {s['description']}" for s in skills)
    r = chat([{"role": "system", "content": ROUTER.format(skills=listing)}, {"role": "user", "content": request}],
             model=model, max_tokens=400, json_mode=True)
    try:
        got = [x for x in parse_json(r["text"]).get("skills", []) if x in {s["id"] for s in skills}]
    except (ValueError, AttributeError):
        got = []
    return got, r


def evaluate(gold: list[str], got: list[str]) -> dict:
    g, c = [canon(x) for x in gold], [canon(x) for x in got]
    return {"exact": set(g) == set(c), "none_case": not g, "single": len(g) == 1, "multi": len(g) > 1,
            "single_ok": len(g) == 1 and c[:1] == g, "none_ok": not g and not c,
            "multi_recall": len(set(g) & set(c)) / len(g) if len(g) > 1 else None,
            "wrong": bool(set(c) - set(g))}


def run(tag: str, arms: list[str], th_bm25: float, th_emb: float, workers: int) -> dict:
    skills = registry()
    data = split(tag)
    texts = [_skill_text(s) for s in skills]
    results: dict[str, list] = {}
    if "K0" in arms:
        results["K0 today (no auto-selection)"] = [(q, g, [], 0.0, 0) for q, g in data]
    if "K1" in arms:
        bm = BM25(texts)
        rows = []
        for q, g in data:
            t0 = time.perf_counter()
            got = pick_by_scores(skills, bm.scores(q), th_bm25, 0.5)
            rows.append((q, g, got, time.perf_counter() - t0, 0))
        results[f"K1 BM25@{th_bm25}"] = rows
    if any(a in arms for a in ("K2", "K4")):
        emb = _embedder()
        sk_vec = emb.encode(texts, normalize_embeddings=True)
    if "K2" in arms:
        rows = []
        for q, g in data:
            t0 = time.perf_counter()
            sims = (sk_vec @ emb.encode([q], normalize_embeddings=True)[0]).tolist()
            got = pick_by_scores(skills, sims, th_emb, 0.03)
            rows.append((q, g, got, time.perf_counter() - t0, 0))
        results[f"K2 MiniLM@{th_emb}"] = rows

    def model_arm(model: str, shortlist: int | None):
        def one(item):
            q, g = item
            t0 = time.perf_counter()
            cand = skills
            if shortlist:
                sims = (sk_vec @ emb.encode([q], normalize_embeddings=True)[0]).tolist()
                cand = [skills[i] for i in sorted(range(len(skills)), key=lambda i: -sims[i])[:shortlist]]
            got, r = router(cand, q, model)
            return (q, g, got, time.perf_counter() - t0, r["prompt_tokens"])
        with ThreadPoolExecutor(workers) as ex:
            return list(ex.map(one, data))

    if "K3" in arms:
        results["K3 router (Flash, all skills)"] = model_arm("DeepSeek-V4-Flash", None)
    if "K3p" in arms:
        results["K3p router (Pro, all skills)"] = model_arm("DeepSeek-V4-Pro", None)
    if "K4" in arms:
        results["K4 hybrid (MiniLM top-8 → Flash)"] = model_arm("DeepSeek-V4-Flash", 8)

    table = []
    for name, rows in results.items():
        ev = [evaluate(g, got) for _, g, got, _, _ in rows]
        n = len(ev)
        sing = [e for e in ev if e["single"]]
        none = [e for e in ev if e["none_case"]]
        multi = [e for e in ev if e["multi"]]
        lat = p_stats([r[3] * 1000 for r in rows])
        table.append({"arm": name, "n": n, "exact %": f"{100 * sum(e['exact'] for e in ev) / n:.1f}",
                      "single-skill %": f"{100 * sum(e['single_ok'] for e in sing) / len(sing):.1f}",
                      "no-skill %": f"{100 * sum(e['none_ok'] for e in none) / len(none):.1f}",
                      "multi recall %": f"{100 * sum(e['multi_recall'] for e in multi) / len(multi):.1f}" if multi else "-",
                      "wrong skill loaded": sum(e["wrong"] for e in ev),
                      "ms p50": round(lat.get("p50", 0)), "ms p95": round(lat.get("p95", 0)),
                      "prompt tok/req": round(sum(r[4] for r in rows) / n)})
    misses = {name: [{"q": q, "gold": g, "got": got} for q, g, got, _, _ in rows if not evaluate(g, got)["exact"]]
              for name, rows in results.items()}
    md = f"# S6 skill selection — {tag} ({len(data)} requests, {len(skills)} skills)\n\n" + md_table(table, list(table[0].keys()))
    for name, ms in misses.items():
        if name.startswith("K0"):
            continue
        md += f"\n\n## Misses: {name}\n\n" + "\n".join(f"- {m['q'][:90]} — gold {m['gold']} got {m['got']}" for m in ms)
    write_result(f"s6_skill_select_{tag}", {"suite": "S6", "tag": tag, "table": table, "misses": misses}, md)
    print(md)
    return {"table": table}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--arms", default="K0,K1,K2,K3,K4")
    ap.add_argument("--th-bm25", type=float, default=2.0)
    ap.add_argument("--th-emb", type=float, default=0.35)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    run(a.split, a.arms.split(","), a.th_bm25, a.th_emb, a.workers)
