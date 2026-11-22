"""Arm T1 for S3: tabs and line breaks are part of a word-level redline (plan 40, X2).

Today (T0) a run holding a ``w:tab`` or ``w:br`` (every "4.1⇥Clause…" numbered clause) makes the paragraph
"complex", so a one-word change strikes the whole paragraph and retypes it, losing run formatting and writing the tab
as a literal character. T1 treats tab and break as characters of the run (``\\t`` / ``\\n``) when diffing, writes them
back as ``w:tab`` / ``w:br``, and numbers revisions above the highest id already in the file.

Applied as a patch over ``app.drafting.docx_tracked`` so the same writer path is measured.
"""
from __future__ import annotations

import contextlib
import re

from docx.oxml.ns import qn

from app.drafting import docx_tracked as T

_TEXTLIKE = {qn("w:t"): None, qn("w:tab"): "\t", qn("w:br"): "\n"}


def _is_simple(p) -> bool:
    kids = [c for c in p._p if c.tag != qn("w:pPr")]
    return all(c.tag == qn("w:r") and {g.tag for g in c} <= {qn("w:rPr"), *_TEXTLIKE} for c in kids)


def _run_text(r) -> str:
    out = []
    for g in r:
        if g.tag == qn("w:t"):
            out.append(g.text or "")
        elif g.tag in _TEXTLIKE:
            out.append(_TEXTLIKE[g.tag])
    return "".join(out)


def _segments(p):
    out, pos = [], 0
    for r in T._runs(p):
        text = _run_text(r)
        out.append((pos, pos + len(text), r.find(qn("w:rPr"))))
        pos += len(text)
    return out


def _run(text: str, rpr, deleted: bool = False):
    import copy

    from docx.oxml import OxmlElement

    r = OxmlElement("w:r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    for piece in re.split(r"([\t\n])", text):
        if piece == "\t":
            r.append(OxmlElement("w:tab"))
        elif piece == "\n":
            r.append(OxmlElement("w:br"))
        elif piece:
            t = OxmlElement("w:delText" if deleted else "w:t")
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = piece
            r.append(t)
    return r


def _old_text(p) -> str:
    return "".join(_run_text(r) for r in T._runs(p)) if _is_simple(p) else p.text


@contextlib.contextmanager
def applied():
    """Patch the writer for the duration; ids continue above the file's highest revision id."""
    saved = {k: getattr(T, k) for k in ("_is_simple", "_segments", "_run", "_Ids", "apply_tracked_changes")}
    original_apply = T.apply_tracked_changes

    def apply(source: bytes, ops, *, author="Precentis Assistant", date=None):
        import io
        import zipfile

        with zipfile.ZipFile(io.BytesIO(source)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        top = max([int(x) for x in re.findall(r'<w:(?:ins|del)\b[^>]*\bw:id="(\d+)"', xml)] + [9000])

        class Ids(saved["_Ids"]):
            def __init__(self, start: int = 9000):
                super().__init__(max(start, top))

        T._Ids = Ids
        try:
            return original_apply(source, ops, author=author, date=date)
        finally:
            T._Ids = saved["_Ids"]

    T._is_simple, T._segments, T._run, T.apply_tracked_changes = _is_simple, _segments, _run, apply
    import app.documents.editing as E  # _edit_docx imports apply_tracked_changes at call time from the module
    try:
        yield
    finally:
        for k, v in saved.items():
            setattr(T, k, v)
        del E
