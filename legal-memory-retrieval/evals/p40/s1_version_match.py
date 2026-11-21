"""S1 — which document and which version is this file? (plan 40, X1)

A library holds every document of a seed with its versions. Queries are what really comes back to a firm:
the same file, a re-saved copy, a copy taken from the DMS (identity properties) and edited, the same edited after an
email round trip (properties gone), a counterparty's tracked-change review, an older draft, text of a PDF print, and
hard negatives: the same kind of document for another matter (often the same client), and an unrelated document.

Gold per query: document (or none), version index, relation:
  same_as_current | older_version | edited_from (base version) | new_document

Arms: V0 identity properties + exact SHA (today) · V1 + whitespace-normalised text hash · V2 file name/title ·
V3 shingle similarity (plain Jaccard) · V3w IDF-weighted shingles · V4 cascade V0 → V1 → V3w.

    python -m evals.p40.s1_version_match --seeds 1,2,3 --tag dev
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import math
import random
import re
import time
from collections import Counter
from dataclasses import dataclass

from app.documents import docx_identity
from app.documents.editing import _edit_docx
from evals.p40.common import editable_pids, md_table, norm, p_stats, resave, write_result
from evals.p40.corpus import corpus, paragraphs

KINDS = ["exact", "resaved", "stamped_edit", "emailed_edit", "counterparty_tracked", "older_draft", "pdf_text",
         "renamed_resaved", "sibling", "unrelated"]


@dataclass
class Query:
    qid: str
    kind: str
    filename: str
    data: bytes | None  # None: text only (PDF print)
    text: str
    gold_doc: str | None
    gold_version: int | None
    gold_relation: str


@dataclass
class Entry:
    doc_id: str
    version: int
    name: str
    data: bytes
    text: str
    sha: str


def _text(data: bytes) -> str:
    return "\n".join(paragraphs(data))


def _edit(data: bytes, rng: random.Random, n: int, author: str, mode: str, tries: int = 5) -> bytes:
    pids = editable_pids(data)
    ops = []
    for pid in rng.sample(pids, min(n, len(pids))):
        from evals.p40.common import all_paragraphs

        t = all_paragraphs(data)[pid]
        words = t.split()
        k = rng.randrange(len(words))
        choice = rng.random()
        if choice < 0.4:
            words[k] = rng.choice(["reasonable", "material", "written", "prior", "ten", "thirty", "Business"])
            new = " ".join(words)
        elif choice < 0.8:
            new = t.rstrip(".") + ", save as otherwise agreed in writing between the Parties."
        else:
            new = " ".join(words[: max(4, len(words) // 2)]) + "."
        ops.append({"op": "replace", "pid": pid, "text": new})
    out, _ = _edit_docx(data, ops, author=author, mode=mode)
    from app.documents import docx_review

    final = docx_review.accept_everything(out) if mode == "tracked" else out
    if norm(_text(final)) == norm(_text(data)):  # the edit changed nothing visible: draw again
        if tries <= 0:
            raise ValueError("no visible edit possible")
        return _edit(data, rng, n, author, mode, tries - 1)
    return out


def _pdfish(text: str, rng: random.Random) -> str:
    """Text as a PDF print gives it back: re-wrapped lines, page footers, curly quotes straightened."""
    words, lines, cur = text.replace("’", "'").replace("“", '"').replace("”", '"').split(), [], []
    for w in words:
        cur.append(w)
        if sum(len(x) + 1 for x in cur) > rng.randint(70, 95):
            lines.append(" ".join(cur))
            cur = []
    lines.append(" ".join(cur))
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        if i and i % 45 == 0:
            out.append(f"Page {i // 45} of {len(lines) // 45 + 1}")
    return "\n".join(out)


def build_cases(seed: int, n_per_kind: int = 2) -> tuple[list[Entry], list[Query]]:
    rng = random.Random(seed * 7919)
    docs = corpus(seed)
    lib = [Entry(d.doc_id, v, d.name, data, _text(data), hashlib.sha256(data).hexdigest())
           for d in docs for v, data in enumerate(d.versions)]
    multi = [d for d in docs if len(d.versions) > 1]
    editable = [d for d in docs if len(editable_pids(d.current)) >= 3]
    others = [d for s in (seed + 50, seed + 51) for d in corpus(s)]  # another firm's matters: never in the library
    qs: list[Query] = []

    def add(kind, fn, data, text, doc, ver, rel):
        qs.append(Query(f"s{seed}-{kind}-{len(qs)}", kind, fn, data, text, doc, ver, rel))

    for _ in range(n_per_kind):
        d = rng.choice(docs)
        add("exact", d.name, d.current, _text(d.current), d.doc_id, len(d.versions) - 1, "same_as_current")
        d = rng.choice(docs)
        b = resave(d.current)
        add("resaved", d.name, b, _text(b), d.doc_id, len(d.versions) - 1, "same_as_current")
        d = rng.choice(editable)
        v = len(d.versions) - 1
        b = _edit(docx_identity.stamp(d.current, d.doc_id, f"{d.doc_id}:v{v}"), rng, rng.randint(1, 3), "Helena Voss", "clean")
        add("stamped_edit", d.name, b, _text(b), d.doc_id, v, "edited_from")
        d = rng.choice(editable)
        b = _edit(d.current, rng, rng.randint(1, 3), "Helena Voss", "clean")
        add("emailed_edit", f"{d.name.rsplit('.', 1)[0]} (clean).docx", b, _text(b), d.doc_id, len(d.versions) - 1, "edited_from")
        d = rng.choice(editable)
        b = _edit(d.current, rng, rng.randint(2, 4), "Opposing Counsel", "tracked")
        add("counterparty_tracked", f"{d.name.rsplit('.', 1)[0]} - OC comments.docx", b, _text(b), d.doc_id,
            len(d.versions) - 1, "edited_from")
        d = rng.choice(multi)
        v = rng.randrange(len(d.versions) - 1)
        add("older_draft", d.name, d.versions[v], _text(d.versions[v]), d.doc_id, v, "older_version")
        d = rng.choice(docs)
        add("pdf_text", d.name.rsplit(".", 1)[0] + ".pdf", None, _pdfish(_text(d.current), rng), d.doc_id,
            len(d.versions) - 1, "same_as_current")
        d = rng.choice(docs)
        b = resave(d.current)
        add("renamed_resaved", f"Doc{rng.randint(1, 99)}_final_v{rng.randint(2, 9)} (2).docx", b, _text(b), d.doc_id,
            len(d.versions) - 1, "same_as_current")
        prefix = lambda n: n.split(" — ")[0]  # noqa: E731
        d = rng.choice(docs)
        sib = [o for o in others if prefix(o.name) == prefix(d.name)] or others
        o = rng.choice(sib)
        add("sibling", o.name, o.current, _text(o.current), None, None, "new_document")
        o = rng.choice([o for o in others if prefix(o.name) not in {prefix(x.name) for x in docs}] or others)
        add("unrelated", o.name, o.current, _text(o.current), None, None, "new_document")
    return lib, qs


# ── arms ─────────────────────────────────────────────────────────────────────

def _relation(lib: list[Entry], doc_id: str, version: int, identical: bool) -> str:
    latest = max(e.version for e in lib if e.doc_id == doc_id)
    if identical:
        return "same_as_current" if version == latest else "older_version"
    return "edited_from"


def _hit(lib, e: Entry, identical: bool) -> tuple:
    return e.doc_id, e.version, _relation(lib, e.doc_id, e.version, identical)


def v0(lib, q: Query, _ix=None):
    if q.data is not None:
        doc, ver = docx_identity.identity(q.data)
        if doc:
            v = int(ver.rsplit(":v", 1)[1]) if ver and ":v" in ver else None
            same = any(e.sha == hashlib.sha256(q.data).hexdigest() for e in lib)
            return doc, v, "same_as_current" if same else "edited_from"
        sha = hashlib.sha256(q.data).hexdigest()
        for e in lib:
            if e.sha == sha:
                return _hit(lib, e, True)
    return None, None, "new_document"


def v1(lib, q, _ix=None):
    got = v0(lib, q)
    if got[0]:
        return got
    t = norm(q.text)
    for e in lib:
        if norm(e.text) == t:
            return _hit(lib, e, True)
    return None, None, "new_document"


def v2(lib, q, _ix=None):
    stem = re.sub(r"\.(docx|pdf)$", "", q.filename, flags=re.I).lower()
    best, score = None, 0.0
    for e in lib:
        s = difflib.SequenceMatcher(None, stem, e.name.rsplit(".", 1)[0].lower()).ratio()
        if s > score or (s == score and best and e.version > best.version and e.doc_id == best.doc_id):
            best, score = e, s
    if best and score >= 0.85:
        latest = max(x for x in lib if x.doc_id == best.doc_id and x.version == max(
            y.version for y in lib if y.doc_id == best.doc_id))
        return latest.doc_id, latest.version, "same_as_current"
    return None, None, "new_document"


_W = re.compile(r"[a-z0-9]+")


def shingles(text: str, k: int = 5) -> set[str]:
    w = _W.findall(text.lower().replace("page", " "))
    return {" ".join(w[i:i + k]) for i in range(max(1, len(w) - k + 1))}


class ShingleIndex:
    def __init__(self, lib: list[Entry]):
        self.sets = [shingles(e.text) for e in lib]
        df = Counter()
        docs_of: dict[str, set[str]] = {}
        for e, s in zip(lib, self.sets):
            docs_of.setdefault(e.doc_id, set()).update(s)
        for s in docs_of.values():
            df.update(s)
        n = len(docs_of)
        self.idf = {g: math.log((n + 1) / (c + 0.5)) for g, c in df.items()}
        self.default_idf = math.log((n + 1) / 0.5)

    def score(self, i: int, q: set[str], weighted: bool) -> float:
        s = self.sets[i]
        if not weighted:
            return len(s & q) / max(1, len(s | q))
        w = lambda g: self.idf.get(g, self.default_idf)  # noqa: E731
        inter = sum(w(g) for g in s & q)
        union = sum(w(g) for g in s | q)
        return inter / max(1e-9, union)


def _similar(lib, q, ix: ShingleIndex, weighted: bool, threshold: float, identical_at: float = 0.985):
    qs = shingles(q.text)
    scored = sorted(((ix.score(i, qs, weighted), -lib[i].version, i) for i in range(len(lib))), reverse=True)
    s, _, i = scored[0]
    if s < threshold:
        return None, None, "new_document", s
    e = lib[i]
    # Among equally good versions of one document (unchanged re-saves), the newest is the version meant.
    return (*_hit(lib, e, s >= identical_at), s)


def make_v3(weighted: bool, threshold: float):
    def arm(lib, q, ix):
        return _similar(lib, q, ix, weighted, threshold)[:3]
    return arm


def make_v4(threshold: float):
    def arm(lib, q, ix):
        got = v1(lib, q)
        if got[0]:
            return got
        return _similar(lib, q, ix, True, threshold)[:3]
    return arm


def _views(q: Query) -> tuple[str, str]:
    """(text before any tracked change, text with every change accepted); the same text twice for a clean file."""
    from app.documents import docx_review

    if q.data is not None and docx_review.has_revisions(q.data):
        return (_text(docx_review.reject_everything(q.data)), _text(docx_review.accept_everything(q.data)))
    return q.text, q.text


class OwnTextIndex(ShingleIndex):
    """Adds each document's own shingles: the ones no other document in the library has (names, refs, dates, facts)."""

    def __init__(self, lib: list[Entry]):
        super().__init__(lib)
        owner: dict[str, set[str]] = {}
        for e, s in zip(lib, self.sets):
            for g in s:
                owner.setdefault(g, set()).add(e.doc_id)
        self.own = [{g for g in s if len(owner[g]) == 1} for s in self.sets]

    def own_kept(self, i: int, q: set[str]) -> float:
        own = self.own[i]
        return len(own & q) / len(own) if own else 0.0


def make_v5(own_threshold: float, floor: float = 0.25):
    """V4 made revision-aware, accepting a similar file only when it keeps the candidate's own text."""
    def arm(lib, q, ix: OwnTextIndex):
        before, after = _views(q)
        got = v0(lib, q)
        if got[0]:
            return got
        for view, tracked in ((before, before != after), (after, False)):
            t = norm(view)
            for e in lib:
                if norm(e.text) == t:
                    return e.doc_id, e.version, "edited_from" if tracked else _relation(lib, e.doc_id, e.version, True)
        qs_ = shingles(before) | shingles(after)
        scored = sorted(((ix.score(i, qs_, True), -lib[i].version, i) for i in range(len(lib))), reverse=True)
        s, _, i = scored[0]
        if s < floor or ix.own_kept(i, qs_) < own_threshold:
            return None, None, "new_document"
        return _hit(lib, lib[i], s >= 0.985)
    return arm


def make_v6(auto_own: float = 0.9, auto_sim: float = 0.6, suggest_own: float = 0.4, floor: float = 0.25):
    """V5 with three bands: auto-attach only when certain, suggest (the lawyer confirms) when similar, else new."""
    v5 = make_v5(suggest_own, floor)

    def arm(lib, q, ix: OwnTextIndex):
        before, after = _views(q)
        doc, ver, rel = v5(lib, q, ix)
        if doc is None:
            return doc, ver, rel, "new"
        if rel != "edited_from" or q.data is not None and docx_identity.identity(q.data)[0]:
            return doc, ver, rel, "auto"  # exact file, same text, or a copy taken from the DMS
        if before != after and any(norm(e.text) == norm(before) for e in lib):
            return doc, ver, rel, "auto"  # a review whose untouched text is a stored version
        qs_ = shingles(before) | shingles(after)
        i = next(k for k, e in enumerate(lib) if e.doc_id == doc and e.version == ver)
        band = "auto" if ix.own_kept(i, qs_) >= auto_own and ix.score(i, qs_, True) >= auto_sim else "suggest"
        return doc, ver, rel, band
    return arm


def prod_arm(lib, q, _ix=None):
    """The product's app.documents.version_match.match as shipped (V6 ported)."""
    from app.documents import version_match as VM

    lv = [VM.LibraryVersion(e.doc_id, f"{e.doc_id}:v{e.version}", e.version, e.text, e.sha) for e in lib]
    m = VM.match(lv, q.data, q.text)
    ver = int(m.version_id.rsplit(":v", 1)[1]) if m.version_id and ":v" in m.version_id else None
    return m.document_id, ver, m.relation, m.band


def run(seeds: list[int], tag: str, threshold_plain: float, threshold_w: float, sweep: bool, own: float = 0.4, per: int = 2) -> dict:
    cases = [(s, *build_cases(s, per)) for s in seeds]
    arms = {"V0 props+sha (today)": v0, "V1 +text hash": v1, "V2 file name": v2,
            f"V3 shingles@{threshold_plain}": make_v3(False, threshold_plain),
            f"V3w idf-shingles@{threshold_w}": make_v3(True, threshold_w),
            f"V4 cascade@{threshold_w}": make_v4(threshold_w),
            f"V5 revision-aware + own text@{own}": make_v5(own),
            "V6 banded (auto / suggest / new)": make_v6(), "PROD version_match (V6 ported)": prod_arm}
    rows, detail = [], []
    indexes = {seed: OwnTextIndex(lib) for seed, lib, _ in cases}
    for name, arm in arms.items():
        tot = Counter()
        by_kind: dict[str, Counter] = {}
        times = []
        for seed, lib, qs in cases:
            ix = indexes[seed]
            for q in qs:
                t0 = time.perf_counter()
                got = arm(lib, q, ix)
                times.append((time.perf_counter() - t0) * 1000)
                doc, ver, rel = got[:3]
                band = got[3] if len(got) > 3 else ("new" if doc is None else "auto")
                ok_doc = doc == q.gold_doc
                ok_ver = ok_doc and (q.gold_doc is None or ver == q.gold_version)
                ok_rel = rel == q.gold_relation
                right = ok_doc and ok_ver and ok_rel
                # A suggestion is shown to the lawyer: confirming a right one or rejecting a wrong one ends correct.
                final = right if band != "suggest" else (right or q.gold_doc is None)
                c = by_kind.setdefault(q.kind, Counter())
                for cc in (tot, c):
                    cc.update(n=1, doc=ok_doc, ver=ok_ver, rel=ok_rel, all=final, auto_right=right and band != "suggest",
                              false_match=doc is not None and doc != q.gold_doc and band == "auto",
                              asked=band == "suggest")
                detail.append({"arm": name, "qid": q.qid, "kind": q.kind, "gold": [q.gold_doc, q.gold_version, q.gold_relation],
                               "got": [doc, ver, rel, band]})
        rows.append({"arm": name, "cases": tot["n"], "doc %": f"{100 * tot['doc'] / tot['n']:.1f}",
                     "version %": f"{100 * tot['ver'] / tot['n']:.1f}", "relation %": f"{100 * tot['rel'] / tot['n']:.1f}",
                     "all-correct %": f"{100 * tot['all'] / tot['n']:.1f}",
                     "right with no question %": f"{100 * tot['auto_right'] / tot['n']:.1f}",
                     "lawyer asked": tot["asked"], "false matches": tot["false_match"],
                     "ms p50": p_stats(times)["p50"], "ms p95": p_stats(times)["p95"],
                     "by_kind": {k: f"{v['all']}/{v['n']}" for k, v in by_kind.items()}})
    sweep_rows = []
    if sweep:
        for weighted in (False, True):
            for th in [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]:
                tot = Counter()
                for seed, lib, qs in cases:
                    ix = ShingleIndex(lib)
                    for q in qs:
                        doc, ver, rel, _ = _similar(lib, q, ix, weighted, th)
                        ok = doc == q.gold_doc and (q.gold_doc is None or ver == q.gold_version) and rel == q.gold_relation
                        tot.update(n=1, all=ok, fm=doc is not None and doc != q.gold_doc)
                sweep_rows.append({"weighted": weighted, "threshold": th, "all-correct %": f"{100 * tot['all'] / tot['n']:.1f}",
                                   "false matches": tot["fm"]})
        for th in [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]:
            tot = Counter()
            arm = make_v5(th)
            for seed, lib, qs in cases:
                for q in qs:
                    doc, ver, rel = arm(lib, q, indexes[seed])
                    ok = doc == q.gold_doc and (q.gold_doc is None or ver == q.gold_version) and rel == q.gold_relation
                    tot.update(n=1, all=ok, fm=doc is not None and doc != q.gold_doc)
            sweep_rows.append({"weighted": "V5 own-text", "threshold": th,
                               "all-correct %": f"{100 * tot['all'] / tot['n']:.1f}", "false matches": tot["fm"]})
    # similarity margins: what separates true edits from hard negatives
    margins = {"true": [], "sibling": [], "unrelated": []}
    for seed, lib, qs in cases:
        ix = ShingleIndex(lib)
        for q in qs:
            s = _similar(lib, q, ix, True, 0.0)[3]
            margins["true" if q.gold_doc else q.kind].append(round(s, 3))
    payload = {"suite": "S1", "tag": tag, "seeds": seeds, "rows": rows, "sweep": sweep_rows,
               "weighted_score_ranges": {k: [min(v), max(v)] for k, v in margins.items() if v}, "detail": detail}
    cols = ["arm", "cases", "doc %", "version %", "relation %", "all-correct %", "right with no question %",
            "lawyer asked", "false matches", "ms p50", "ms p95"]
    md = [f"# S1 version identification — {tag} (seeds {seeds})", "", md_table(rows, cols), "",
          "## All-correct by query kind", "",
          md_table([{"arm": r["arm"], **r["by_kind"]} for r in rows], ["arm"] + KINDS)]
    if sweep_rows:
        md += ["", "## Threshold sweep", "", md_table(sweep_rows, ["weighted", "threshold", "all-correct %", "false matches"])]
    md += ["", f"Weighted similarity of best library match: {payload['weighted_score_ranges']}"]
    write_result(f"s1_version_match_{tag}", payload, "\n".join(md))
    print("\n".join(md))
    return payload


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--tag", default="dev")
    ap.add_argument("--th", type=float, default=0.5)
    ap.add_argument("--thw", type=float, default=0.5)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--own", type=float, default=0.4)
    ap.add_argument("--per", type=int, default=2)
    a = ap.parse_args()
    run([int(s) for s in a.seeds.split(",")], a.tag, a.th, a.thw, a.sweep, a.own, a.per)
