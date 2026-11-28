"""Corpus-wide comparison of version-history policies, including Semantica's temporal model.

Read-only. Extends evals/version_timeline_experiment.py in three ways:

  1. Pools are corpus-wide. Every policy searches all multi-version documents plus a
     sample of single-version documents as distractors, instead of one document's
     sections. The earlier run ranked inside one document, which made retrieval easy.
  2. A topic-only history question that names neither the title nor the section.
  3. An as-of question for the middle version of three-version documents.

Policies:
  current_index   latest version only (what the chunk index holds)
  all_versions    every version's blocks together
  timeline        change records for history; version-filtered blocks for as-of
  semantica       facts with valid-from / valid-until, read with TemporalGraphQuery

Run (needs the Semantica source on PYTHONPATH; see SCORECARD notes):
  PYTHONPATH=<semantica clone>:. python evals/version_timeline_arms.py --dsn postgresql://legal:legal@localhost:55432/legal_memory_golden
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from app.retrieval.version_timeline import (
    block_text,
    contains_window,
    distinctive_window,
    norm,
    record_text,
    tokens,
)
from evals.version_timeline_experiment import _cases, _connect, _load

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evals" / "version_timeline_2026-11-28" / "arms_results.json"
K = 5
DISTRACTORS = 4000


TAG = False


def _t(doc_id: str, text: str) -> str:
    return f"{doc_id}\n{text}" if TAG else text


class Bm25:
    """BM25 over a fixed list of (key, text). Built once, queried many times."""

    def __init__(self, items: list[tuple[object, str]]):
        self.items = items
        self.docs = [tokens(text) for _k, text in items]
        self.tf = [self._count(doc) for doc in self.docs]
        n = len(self.docs) or 1
        self.avgdl = sum(len(d) for d in self.docs) / n
        df: dict[str, int] = defaultdict(int)
        for counts in self.tf:
            for term in counts:
                df[term] += 1
        self.df = df
        self.n = n
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, counts in enumerate(self.tf):
            for term in counts:
                self.postings[term].append(i)

    @staticmethod
    def _count(doc: list[str]) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for t in doc:
            out[t] += 1
        return out

    def top(self, query: str, k: int = K, allow=None) -> list[tuple[object, str]]:
        scores: dict[int, float] = defaultdict(float)
        for term in set(tokens(query)):
            df = self.df.get(term, 0)
            if not df:
                continue
            idf = math.log(1.0 + (self.n - df + 0.5) / (df + 0.5))
            for i in self.postings[term]:
                if allow is not None and not allow(self.items[i][0]):
                    continue
                f = self.tf[i][term]
                length = len(self.docs[i]) or 1
                scores[i] += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * length / self.avgdl))
        ranked = sorted(scores, key=lambda i: (-scores[i], i))[:k]
        return [self.items[i] for i in ranked]


def _distractors(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT d.document_id, d.title, b.section_id, b.text, b.text_hash
        FROM documents d
        JOIN document_versions v ON v.version_id = d.current_version_id
        JOIN document_blocks b ON b.version_id = v.version_id
        WHERE d.document_id NOT IN (
            SELECT document_id FROM document_versions WHERE deleted_at IS NULL
            GROUP BY document_id HAVING count(*) >= 2)
          AND length(b.text) >= 80
        ORDER BY md5(b.block_id::text)
        LIMIT %s
        """,
        (DISTRACTORS,),
    ).fetchall()


def _semantica_graph(cases: list[dict]) -> dict:
    """One entity per section, one wording per version, valid until the next version arrives."""
    entities, relationships = [], []
    for case in cases:
        by_version: dict[int, list] = defaultdict(list)
        for b in case["blocks"]:
            by_version[b.version_number].append(b)
        versions = sorted(by_version)
        for block in by_version[versions[0]]:
            sid = block.section_id
            entities.append({"id": f'{case["document_id"]}#{sid}', "type": "Section", "title": case["title"]})
        # Only the sections that exist in every version can be chained safely by section id.
        first_ids = {b.section_id for b in by_version[versions[0]]}
        for sid in first_ids:
            chain = []
            for v in versions:
                match = [b for b in by_version[v] if b.section_id == sid]
                if not match:
                    chain = []
                    break
                chain.append(match[0])
            for i, block in enumerate(chain):
                nxt = chain[i + 1].recorded_at if i + 1 < len(chain) else None
                relationships.append(
                    {
                        "id": f'{case["document_id"]}#{sid}@{block.version_number}',
                        "source": f'{case["document_id"]}#{sid}',
                        "target": f"wording:{block.text_hash}",
                        "type": "has_wording",
                        "valid_from": block.recorded_at,
                        "valid_until": nxt,
                        "recorded_at": block.recorded_at,
                        "metadata": {
                            "title": case["title"],
                            "section_id": sid,
                            "text": block.text,
                            "version": block.version_number,
                            "document_id": case["document_id"],
                        },
                    }
                )
    entities_wording = [{"id": r["target"], "type": "Wording"} for r in relationships]
    return {"entities": entities + entities_wording, "relationships": relationships}


def _sem_text(rel: dict) -> str:
    m = rel["metadata"]
    return _t(m["document_id"], f'{m["title"]}\nsection {m["section_id"]}\n{m["text"]}')


def _hit(texts: list[str], window: str) -> bool:
    return any(contains_window(t, window) for t in texts[:K])


def _joint(texts: list[str], a: str, b: str) -> bool:
    return any(contains_window(t, a) and contains_window(t, b) for t in texts[:K])


def _mrr(texts: list[str], pred) -> float:
    for i, t in enumerate(texts, 1):
        if pred(t):
            return 1.0 / i
    return 0.0


def _rate(rows: list[dict], key: str) -> float:
    return round(sum(1 for r in rows if r[key]) / len(rows), 4) if rows else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--tag-docs", action="store_true", help="put the document id in questions and item text")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    conn = _connect(args.dsn)
    global TAG
    TAG = args.tag_docs
    _meta, rows = _load(conn)
    cases, skipped = _cases(rows)
    dist = _distractors(conn)
    random.seed(7)

    # ---- pools -------------------------------------------------------------
    dist_items = [(("d", d["document_id"], d["text_hash"]), _t(d["document_id"], f'{d["title"]}\nsection {d["section_id"]}\n{d["text"]}')) for d in dist]
    latest_items, all_items, rec_items = [], [], []
    for case in cases:
        for b in case["blocks"]:
            key = ("b", case["document_id"], b.version_number, b.text_hash)
            all_items.append((key, _t(case["document_id"], block_text(case["title"], b))))
            if b.version_number == case["last_version"]:
                latest_items.append((key, _t(case["document_id"], block_text(case["title"], b))))
        for r in case["records"]:
            rec_items.append((("r", case["document_id"], r.section_id), _t(case["document_id"], record_text(case["title"], r))))
    idx_current = Bm25(latest_items + dist_items)
    idx_all = Bm25(all_items + dist_items)
    idx_records = Bm25(rec_items)
    idx_versions = Bm25(all_items + dist_items)  # version filter applied with `allow`

    graph = _semantica_graph(cases)
    from semantica.kg.temporal_query import TemporalGraphQuery

    tq = TemporalGraphQuery(temporal_granularity="second")
    sem_items_by_entity: dict[str, list[dict]] = defaultdict(list)
    for rel in graph["relationships"]:
        sem_items_by_entity[rel["source"]].append(rel)

    def sem_at(ts: str) -> list[dict]:
        t = datetime.fromisoformat(ts)
        out = tq.query_at_time(graph, "", t)
        return [r for r in out["relationships"] if r.get("type") == "has_wording"]

    # ---- score -------------------------------------------------------------
    kinds = ["history_named", "history_topic_only", "in_force", "first_draft", "asof_v2"]
    res: dict[str, dict[str, list[dict]]] = {k: defaultdict(list) for k in kinds}
    now_iso = datetime.fromisoformat(max(b.recorded_at for c in cases for b in c["blocks"])) + timedelta(days=1)

    for case in cases:
        title, sec = case["title"], case["section_id"]
        old_w, new_w = case["old_window"], case["new_window"]
        tag = f"{case['document_id']} " if TAG else ""
        q = {
            "history_named": tag + f'What changed in section {sec} of "{title}" between the first draft and the current version?',
            "history_topic_only": f'What changed between the first draft and the current version about {case["phrase"]}?',
            "in_force": tag + f'What does section {sec} of "{title}" say in the version in force now?',
            "first_draft": tag + f'In the first draft of "{title}", what did section {sec} say?',
        }
        first_blocks = [b for b in case["blocks"] if b.version_number == case["first_version"]]
        first_ts = min(b.recorded_at for b in first_blocks)
        doc = case["document_id"]

        def rec(kind, policy, texts, old=old_w, new=new_w):
            res[kind][policy].append(
                {
                    "split": _hit(texts, old) and _hit(texts, new),
                    "joint": _joint(texts, old, new),
                    "old1": bool(texts) and contains_window(texts[0], old),
                    "new1": bool(texts) and contains_window(texts[0], new),
                    "polluted1": bool(texts) and contains_window(texts[0], old) and not contains_window(texts[0], new),
                    "joint_mrr": _mrr(texts, lambda t: contains_window(t, old) and contains_window(t, new)),
                }
            )

        # current_index
        for kind in ("history_named", "history_topic_only", "in_force", "first_draft"):
            rec(kind, "current_index", [t for _k, t in idx_current.top(q[kind])])
            rec(kind, "all_versions", [t for _k, t in idx_all.top(q[kind])])
        # timeline (native)
        for kind in ("history_named", "history_topic_only"):
            rec(kind, "timeline", [t for _k, t in idx_records.top(q[kind])])
        rec("in_force", "timeline", [t for _k, t in idx_current.top(q["in_force"])])
        rec("first_draft", "timeline", [t for _k, t in idx_versions.top(q["first_draft"], allow=lambda k, fv=case["first_version"]: k[0] == "b" and k[2] == fv)])
    # Semantica arm: one history item per section entity (a graph traversal), as-of by valid time.
    group_items = []
    for ent, rels in sem_items_by_entity.items():
        group_items.append((ent, "\n".join(_sem_text(r) for r in sorted(rels, key=lambda r: r["valid_from"]))))
    idx_groups = Bm25(group_items)
    sem_now = sem_at(now_iso.isoformat())
    idx_sem_now = Bm25([(r["id"], _sem_text(r)) for r in sem_now] + dist_items)
    for case in cases:
        title, sec = case["title"], case["section_id"]
        old_w, new_w = case["old_window"], case["new_window"]
        tag = f"{case['document_id']} " if TAG else ""
        qs = {
            "history_named": tag + f'What changed in section {sec} of "{title}" between the first draft and the current version?',
            "history_topic_only": f'What changed between the first draft and the current version about {case["phrase"]}?',
            "in_force": tag + f'What does section {sec} of "{title}" say in the version in force now?',
            "first_draft": tag + f'In the first draft of "{title}", what did section {sec} say?',
        }
        first_ts = min(b.recorded_at for b in case["blocks"] if b.version_number == case["first_version"])

        def rec(kind, texts, old=old_w, new=new_w):
            res[kind]["semantica"].append(
                {
                    "split": _hit(texts, old) and _hit(texts, new),
                    "joint": _joint(texts, old, new),
                    "old1": bool(texts) and contains_window(texts[0], old),
                    "new1": bool(texts) and contains_window(texts[0], new),
                    "polluted1": bool(texts) and contains_window(texts[0], old) and not contains_window(texts[0], new),
                    "joint_mrr": _mrr(texts, lambda t: contains_window(t, old) and contains_window(t, new)),
                }
            )

        for kind in ("history_named", "history_topic_only"):
            rec(kind, [t for _k, t in idx_groups.top(qs[kind])])
        rec("in_force", [t for _k, t in idx_sem_now.top(qs["in_force"])])
        first_rels = sem_at(first_ts)
        first_idx = Bm25([(r["id"], _sem_text(r)) for r in first_rels] + dist_items)
        rec("first_draft", [t for _k, t in first_idx.top(qs["first_draft"])])

    # ---- as-of version 2 (three-version documents) -------------------------
    for case in cases:
        versions = sorted({b.version_number for b in case["blocks"]})
        if len(versions) < 3:
            continue
        mid = versions[1]
        sec, title = case["section_id"], case["title"]
        by_v = {v: [b for b in case["blocks"] if b.version_number == v and b.section_id == sec] for v in versions}
        if not all(by_v.values()):
            skipped["asof_v2_section_missing"] = skipped.get("asof_v2_section_missing", 0) + 1
            continue
        other = " ".join(b.text for v in versions if v != mid for b in by_v[v])
        mid_w = distinctive_window(by_v[mid][0].text, other)
        if not mid_w:
            skipped["asof_v2_no_unique_v2_wording"] = skipped.get("asof_v2_no_unique_v2_wording", 0) + 1
            continue
        tag = f"{case['document_id']} " if TAG else ""
        question = tag + f'What did version {mid} of "{title}" say in section {sec}?'

        def row(texts):
            return {"mid1": bool(texts) and contains_window(texts[0], mid_w), "mid5": _hit(texts, mid_w), "mid_mrr": _mrr(texts, lambda t: contains_window(t, mid_w))}

        res["asof_v2"]["current_index"].append(row([t for _k, t in idx_current.top(question)]))
        res["asof_v2"]["all_versions"].append(row([t for _k, t in idx_all.top(question)]))
        res["asof_v2"]["timeline"].append(row([t for _k, t in idx_versions.top(question, allow=lambda k, m=mid: k[0] == "b" and k[2] == m)]))
        mid_ts = min(b.recorded_at for b in case["blocks"] if b.version_number == mid)
        mid_rels = sem_at(mid_ts)
        res["asof_v2"]["semantica"].append(row([t for _k, t in Bm25([(r["id"], _sem_text(r)) for r in mid_rels] + dist_items).top(question)]))

    # ---- aggregate ---------------------------------------------------------
    summary: dict = {"cases": len(cases), "skipped": skipped, "pool": {"all_versions_blocks": len(all_items), "distractors": len(dist_items), "records": len(rec_items), "semantica_facts": len(graph["relationships"])}, "metrics": {}}
    for kind, by_policy in res.items():
        summary["metrics"][kind] = {}
        for policy, rws in by_policy.items():
            if kind == "asof_v2":
                summary["metrics"][kind][policy] = {"n": len(rws), "v2_at_1": _rate(rws, "mid1"), "v2_at_5": _rate(rws, "mid5"), "v2_mrr": round(sum(r["mid_mrr"] for r in rws) / len(rws), 4) if rws else 0.0}
            else:
                summary["metrics"][kind][policy] = {
                    "n": len(rws),
                    "split@5": _rate(rws, "split"),
                    "joint@5": _rate(rws, "joint"),
                    "joint_mrr": round(sum(r["joint_mrr"] for r in rws) / len(rws), 4),
                    "earlier_at_1": _rate(rws, "old1"),
                    "current_at_1": _rate(rws, "new1"),
                    "superseded_at_1": _rate(rws, "polluted1"),
                }
    Path(args.out).write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


_SEM_GROUPS: dict = {}

if __name__ == "__main__":
    main()
