"""S3 — are the Assistant's tracked changes what a lawyer expects in Word? (plan 40, X2)

Each case applies paragraph ops through the product's writer (``app.documents.editing._edit_docx``, tracked mode) to a
realistic document and checks the file:

  accept_ok     accept-all text == intended text            reject_ok   reject-all text == original
  word_level    changed words marked, not the whole paragraph struck and retyped
  noise         characters marked deleted / characters that really changed (1.0 = lightest touch)
  format_kept   bold/italic/underline of unchanged words is the same after accept-all
  ppr_kept      paragraph properties (style, numbering, indents) of edited paragraphs unchanged
  others_same   paragraphs not edited are byte-identical XML
  marks_ok      every w:ins/w:del has a unique id, an author and an ISO date

Case kinds (5 documents each): plain_word, defined_term_para (mixed bold runs), complex_para (fields, tabs,
bookmarks or hyperlinks), delete_para, insert_after, multi_edit (5 ops), numbered_clause, table_cell.

    python -m evals.p40.s3_redline_fidelity --seeds 1,2
"""
from __future__ import annotations

import argparse
import difflib
import io
import random
import re
from collections import Counter

import docx
from docx.oxml.ns import qn
from lxml import etree

from app.documents import docx_review
from app.documents.editing import EditError, _edit_docx
from evals.p40.common import md_table, norm, write_result
from evals.p40.corpus import corpus

KINDS = ["plain_word", "defined_term_para", "complex_para", "delete_para", "insert_after", "multi_edit",
         "numbered_clause", "stacked_edit", "table_cell"]
AUTHOR = "Precentis Assistant"


def _body_ps(data: bytes):
    return list(docx.Document(io.BytesIO(data)).paragraphs)


def _features(p) -> dict:
    runs = [c for c in p._p if c.tag == qn("w:r")]
    kids = {etree.QName(c).localname for c in p._p if c.tag != qn("w:pPr")}
    bold = [r.find(f"{qn('w:rPr')}/{qn('w:b')}") is not None for r in runs]
    ppr = p._p.find(qn("w:pPr"))
    return {"mixed_bold": len(set(bold)) > 1, "complex": bool(kids - {"r"}) or any(
        {etree.QName(g).localname for g in r} - {"rPr", "t"} for r in runs),
        "numbered": ppr is not None and (ppr.find(qn("w:numPr")) is not None) or bool(re.match(r"^\s*\(?\d+(\.\d+)*[.)]?\s", p.text)),
        "words": len(p.text.split())}


def _change_one_word(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    idx = [i for i, w in enumerate(words) if re.fullmatch(r"[a-z]{4,}", w)]
    if not idx:
        return text + " (as amended)"
    i = rng.choice(idx)
    words[i] = {"shall": "must", "reasonable": "commercially reasonable"}.get(words[i], words[i] + "ly" if words[i].endswith("ful") else "the " + words[i])
    return " ".join(words)


def _fmt_chars(p_el, accept: bool) -> list[tuple[str, tuple]]:
    """(char, (b, i, u)) for the paragraph's visible text in the accepted (or rejected) view."""
    out = []
    for r in p_el.iter(qn("w:r")):
        parent = r.getparent()
        in_del = any(etree.QName(a).localname == "del" for a in r.iterancestors())
        in_ins = any(etree.QName(a).localname == "ins" for a in r.iterancestors())
        if (accept and in_del) or (not accept and in_ins):
            continue
        rpr = r.find(qn("w:rPr"))
        f = tuple(rpr is not None and rpr.find(qn(f"w:{k}")) is not None for k in ("b", "i", "u"))
        for t in r.iter(qn("w:t"), qn("w:delText")):
            out += [(ch, f) for ch in (t.text or "")]
        del parent
    return out


def _marks_ok(data: bytes) -> bool:
    with __import__("zipfile").ZipFile(io.BytesIO(data)) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    ids = []
    for el in root.iter(qn("w:ins"), qn("w:del")):
        ids.append(el.get(qn("w:id")))
        if not el.get(qn("w:author")) or not re.match(r"\d{4}-\d\d-\d\dT", el.get(qn("w:date")) or ""):
            return False
    return len(ids) == len(set(ids)) and all(ids)


_TAGNS = re.compile(rb' xmlns:ns\d+="urn:precentis:edit"')


def _xml(el) -> bytes:
    """The element's XML without the writer's leftover private namespace declaration (logged separately)."""
    return _TAGNS.sub(b"", etree.tostring(el))


def _view(data: bytes, accept: bool) -> list[str]:
    fixed = docx_review.accept_everything(data) if accept else docx_review.reject_everything(data)
    return [p.text for p in _body_ps(fixed)]


def build_cases(seed: int, per_kind: int = 5) -> list[dict]:
    rng = random.Random(seed * 31)
    docs = [d for d in corpus(seed)]
    cases = []
    pool = []
    for d in docs:
        for pid, p in enumerate(_body_ps(d.current)):
            if len(p.text.split()) >= 6:
                pool.append((d, pid, _features(p)))
    pick = lambda pred: [x for x in pool if pred(x[2])]  # noqa: E731
    sources = {"plain_word": pick(lambda f: not f["mixed_bold"] and not f["complex"]),
               "defined_term_para": pick(lambda f: f["mixed_bold"] and not f["complex"]),
               "complex_para": pick(lambda f: f["complex"]),
               "delete_para": pool, "insert_after": pool, "multi_edit": pool, "stacked_edit": pool,
               "numbered_clause": pick(lambda f: f["numbered"])}
    for kind in KINDS:
        if kind == "table_cell":
            tables = [d for d in docs if docx.Document(io.BytesIO(d.current)).tables]
            for d in rng.sample(tables, min(per_kind, len(tables))):
                cases.append({"kind": kind, "doc": d, "ops": None})
            continue
        src = sources[kind]
        for d, pid, f in rng.sample(src, min(per_kind, len(src))):
            text = _body_ps(d.current)[pid].text
            if kind == "delete_para":
                ops = [{"op": "delete", "pid": pid}]
            elif kind == "insert_after":
                ops = [{"op": "insert_after", "pid": pid, "text": "The Parties acknowledge that this clause has been reviewed by both counsel."}]
            elif kind == "stacked_edit":  # a second Assistant edit on a file that already holds its earlier one
                others = [x for x in pool if x[0] is d and x[1] != pid]
                first = rng.choice(others)[1] if others else pid
                ops = [{"op": "replace", "pid": pid, "text": _change_one_word(text, rng)}]
                cases.append({"kind": kind, "doc": d, "ops": ops, "features": f,
                              "first": [{"op": "replace", "pid": first, "text": _change_one_word(_body_ps(d.current)[first].text, rng)}]})
                continue
            elif kind == "multi_edit":
                others = [x for x in pool if x[0] is d and x[1] != pid]
                pids = sorted({pid} | {x[1] for x in rng.sample(others, min(4, len(others)))})
                ops = [{"op": "replace", "pid": p, "text": _change_one_word(_body_ps(d.current)[p].text, rng)} for p in pids]
            else:
                ops = [{"op": "replace", "pid": pid, "text": _change_one_word(text, rng)}]
            cases.append({"kind": kind, "doc": d, "ops": ops, "features": f})
    return cases


def check(case: dict) -> dict:
    d, ops = case["doc"], case["ops"]
    source = d.current
    if case.get("first"):
        source, _ = _edit_docx(d.current, case["first"], author=AUTHOR, mode="tracked")
        source = source  # holds the first edit, still pending
    original = [p.text for p in _body_ps(docx_review.reject_everything(source))] if case.get("first") else [p.text for p in _body_ps(source)]
    if ops is None:  # a table cell: the writer addresses body paragraphs only
        cells = [p.text for t in docx.Document(io.BytesIO(d.current)).tables for row in t.rows for c in row.cells
                 for p in c.paragraphs if p.text.strip()]
        return {"supported": False, "reason": f"{len(cells)} table-cell paragraphs have no paragraph id"}
    intended = [p.text for p in _body_ps(docx_review.accept_everything(source))] if case.get("first") else list(original)
    deleted = {o["pid"] for o in ops if o["op"] == "delete"}
    for o in ops:
        if o["op"] == "replace":
            intended[o["pid"]] = o["text"]
    out_intended = []
    for i, t in enumerate(intended):
        if i not in deleted:
            out_intended.append(t)
        out_intended += [o["text"] for o in ops if o["op"] == "insert_after" and o["pid"] == i]
    try:
        out, stats = _edit_docx(source, ops, author=AUTHOR, mode="tracked")
    except EditError as e:
        return {"supported": False, "reason": str(e)}
    acc, rej = _view(out, True), _view(out, False)
    before_ps, after_ps = _body_ps(source), _body_ps(out)
    edited = {o["pid"] for o in ops}
    # paragraphs after insertions shift: compare untouched paragraphs by walking the original order
    after_by_orig, j = {}, 0
    for i in range(len(before_ps)):
        after_by_orig[i] = after_ps[j]
        j += 1 + sum(1 for o in ops if o["op"] == "insert_after" and o["pid"] == i)
    others_same = all(_xml(before_ps[i]._p) == _xml(after_by_orig[i]._p)
                      for i in range(len(before_ps)) if i not in edited)
    fmt_kept, ppr_kept, marked, real, layout_kept = True, True, 0, 0, True
    for o in ops:
        if o["op"] != "replace":
            continue
        b_el, a_el = before_ps[o["pid"]]._p, after_by_orig[o["pid"]]._p
        b_ppr, a_ppr = b_el.find(qn("w:pPr")), a_el.find(qn("w:pPr"))
        strip = lambda x: re.sub(rb"<w:rPr>.*?</w:rPr>", b"", _xml(x)) if x is not None else b""  # noqa: E731
        ppr_kept &= strip(b_ppr) == strip(a_ppr)
        old_f, new_f = _fmt_chars(b_el, True), _fmt_chars(a_el, True)
        sm = difflib.SequenceMatcher(None, [c for c, _ in old_f], [c for c, _ in new_f], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal" and any(old_f[i1 + k][1] != new_f[j1 + k][1] for k in range(i2 - i1)):
                fmt_kept = False
        old_t, new_t = before_ps[o["pid"]].text, o["text"]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_t, new_t, autojunk=False).get_opcodes():
            if tag != "equal":
                real += (i2 - i1) + (j2 - j1)
        marked += sum(len(t.text or "") for t in a_el.iter(qn("w:delText")))
        marked += sum(len(t.text or "") for ins in a_el.iter(qn("w:ins")) for t in ins.iter(qn("w:t")))
        # tabs and breaks of the intended text are real w:tab / w:br in the accepted file, not characters in w:t
        acc_p = _body_ps(docx_review.accept_everything(out))
        acc_el = next((q._p for q in acc_p if norm(q.text) == norm(new_t)), None)
        if acc_el is not None:
            n_layout = sum(1 for r in acc_el.iter(qn("w:r")) for g in r if g.tag in (qn("w:tab"), qn("w:br")))
            literal = any(ch in (t.text or "") for t in acc_el.iter(qn("w:t")) for ch in "\t\n")
            layout_kept &= n_layout == new_t.count("\t") + new_t.count("\n") and not literal
    return {"supported": True, "accept_ok": [norm(t) for t in acc] == [norm(t) for t in out_intended],
            "reject_ok": [norm(t) for t in rej] == [norm(t) for t in original],
            "word_level": stats.get("replaced_whole", 0) == 0, "noise": round(marked / real, 1) if real else 1.0,
            "layout_kept": layout_kept,
            "format_kept": fmt_kept, "ppr_kept": ppr_kept, "others_same": others_same, "marks_ok": _marks_ok(out),
            "leftover_ns": bool(_TAGNS.search(etree.tostring(after_ps[0]._p))), "stats": stats}


def run(seeds: list[int], tag: str) -> dict:
    import contextlib

    from evals.p40.arms import redline_t1

    results = []
    cases = [(s, c) for s in seeds for c in build_cases(s)]
    for arm, ctx in (("T0 today", contextlib.nullcontext), ("T1 tabs+ids", redline_t1.applied)):
        with ctx():
            for s, c in cases:
                r = check(c)
                results.append({"arm": arm, "seed": s, "kind": c["kind"], "doc": c["doc"].name, "features": c.get("features"), **r})
    rows = []
    for arm, kind in [(a, k) for k in KINDS + ["ALL"] for a in ("T0 today", "T1 tabs+ids")]:
        rs = [r for r in results if r["arm"] == arm and (kind == "ALL" or r["kind"] == kind)]
        sup = [r for r in rs if r["supported"]]
        pct = lambda k: f"{100 * sum(bool(r[k]) for r in sup) / len(sup):.0f}" if sup else "-"  # noqa: E731
        noise = [r["noise"] for r in sup if "noise" in r]
        rows.append({"arm": arm, "kind": kind, "cases": len(rs), "supported": len(sup), "accept_ok %": pct("accept_ok"),
                     "reject_ok %": pct("reject_ok"), "word-level %": pct("word_level"), "tabs as tabs %": pct("layout_kept"),
                     "noise (1=lightest)": f"{sum(noise) / len(noise):.1f}" if noise else "-",
                     "format kept %": pct("format_kept"), "pPr kept %": pct("ppr_kept"),
                     "others byte-same %": pct("others_same"), "marks ok %": pct("marks_ok")})
    cols = list(rows[0].keys())
    md = f"# S3 redline fidelity — {tag} (seeds {seeds})\n\n" + md_table(rows, cols)
    keys = ("accept_ok", "reject_ok", "word_level", "layout_kept", "format_kept", "ppr_kept", "others_same", "marks_ok")
    fails = [r for r in results if r["supported"] and not all(r[k] for k in keys)]
    md += "\n\n## Failures\n\n" + "\n".join(
        f"- {r['arm']} · {r['kind']} · {r['doc'][:50]} · " + ", ".join(k for k in keys if not r[k])
        + f" · noise {r['noise']}" for r in fails)
    md += "\n\n## Unsupported\n\n" + "\n".join(f"- {r['kind']} · {r['doc'][:50]} · {r['reason']}" for r in results if not r["supported"] and r["arm"] == "T0 today")
    write_result(f"s3_redline_{tag}", {"suite": "S3", "seeds": seeds, "rows": rows, "results": results}, md)
    print(md)
    return {"rows": rows}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--tag", default="dev")
    a = ap.parse_args()
    run([int(s) for s in a.seeds.split(",")], a.tag)
