"""Before a Word document leaves the firm: what in the file the other side should not see, and a copy without it.

    check(data)       tracked changes (body, headers, footers, notes), comments, hidden text, the people and company
                      in the file's properties, Precentis's own identity stamp, and drafting placeholders ([●], [TBC],
                      [insert …]) that suggest the draft is unfinished
    clean_copy(data)  the same file with every change accepted, comments, hidden text and custom properties removed,
                      and the author, last editor, company, manager and template path blanked. Placeholders are
                      reported, never removed: only the lawyer can fill them.

Works on the file alone; access, audit and which version are the caller's business.
"""
from __future__ import annotations

import re
from typing import Any

from app.documents.docx_review import Package, core_properties, other_part_counts, read_revisions

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CORE_PEOPLE = ("creator", "lastModifiedBy")
APP_FIELDS = ("Company", "Manager", "Template")
COMMENT_PARTS = ("word/comments.xml", "word/commentsExtended.xml", "word/commentsIds.xml", "word/commentsExtensible.xml",
                 "word/people.xml")  # people.xml: every reviewer's name and sign-in identity
STORY_PARTS = re.compile(r"word/(header|footer|footnotes|endnotes)\d*\.xml$")
# Revision markup outside the body (accept_everything resolves the body only): kept text, dropped text, and the
# record of a formatting change.
KEEP_CONTENT = ("ins", "moveTo")
DROP_WITH_CONTENT = ("del", "moveFrom")
DROP_MARKER = ("rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "tblGridChange", "trPrChange", "tcPrChange",
               "tblPrExChange", "numberingChange", "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart",
               "moveToRangeEnd", "cellIns", "cellDel", "cellMerge")
PLACEHOLDER = re.compile(r"\[(?:●|•|\.{2,}|_+|\s*TBC\s*|\s*TBD\s*|\s*insert[^\]]{0,60}|\s*to be (?:confirmed|agreed)[^\]]{0,40}|\s*\?+\s*)\]",
                         re.IGNORECASE)


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def _local(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _hidden_runs(root) -> list:
    """Runs formatted as hidden text (w:rPr/w:vanish), not a hidden paragraph mark."""
    out = []
    for r in root.iter(_w("r")):
        rpr = r.find(_w("rPr"))
        if rpr is not None and rpr.find(_w("vanish")) is not None:
            out.append(r)
    return out


def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(_w("t")))


def _comment_count(pkg: Package) -> int:
    if not pkg.has("word/comments.xml"):
        return 0
    return sum(1 for _ in pkg.xml("word/comments.xml").iter(_w("comment")))


def _app_fields(pkg: Package) -> dict[str, str]:
    if not pkg.has("docProps/app.xml"):
        return {}
    out = {_local(el): (el.text or "").strip() for el in pkg.xml("docProps/app.xml")
           if _local(el) in APP_FIELDS and (el.text or "").strip()}
    if re.fullmatch(r"Normal\.dot[mx]?", out.get("Template", ""), re.IGNORECASE):
        out.pop("Template")  # Word's default template says nothing about the firm
    return out


def _custom_names(pkg: Package) -> list[str]:
    if not pkg.has("docProps/custom.xml"):
        return []
    return [el.get("name") or "" for el in pkg.xml("docProps/custom.xml") if _local(el) == "property"]


def check(data: bytes) -> dict[str, Any]:
    pkg = Package(data)
    body = pkg.document
    findings: list[dict[str, Any]] = []

    revisions = read_revisions(data)
    elsewhere = other_part_counts(data)
    if revisions or elsewhere:
        authors = sorted({r.author for r in revisions if r.author})
        findings.append({"code": "tracked_changes", "count": len(revisions) + sum(elsewhere.values()),
                         "detail": {"authors": authors, "outside_body": elsewhere},
                         "text": f"{len(revisions) + sum(elsewhere.values())} tracked changes are still in the file"
                                 + (f" (by {', '.join(authors)})" if authors else "") + "."})
    comments = _comment_count(pkg)
    if comments:
        findings.append({"code": "comments", "count": comments, "detail": {},
                         "text": f"{comments} comments are still in the file."})
    hidden = [r for r in _hidden_runs(body) if _text(r).strip()]
    if hidden:
        sample = " ".join(_text(r) for r in hidden)[:120]
        findings.append({"code": "hidden_text", "count": len(hidden), "detail": {"sample": sample},
                         "text": f"{len(hidden)} pieces of hidden text are in the file."})
    people = {k: v for k, v in core_properties(data).items() if k in CORE_PEOPLE and v}
    app = _app_fields(pkg)
    if people or app:
        named = [f"{k}: {v}" for k, v in {**people, **app}.items()]
        findings.append({"code": "metadata", "count": len(named), "detail": {**people, **app},
                         "text": "The file's properties name " + "; ".join(named) + "."})
    reviewers = _people(pkg)
    if reviewers:
        findings.append({"code": "reviewer_identities", "count": reviewers, "detail": {},
                         "text": f"The file lists {reviewers} reviewers with their sign-in identities."})
    custom = _custom_names(pkg)
    if custom:
        findings.append({"code": "custom_properties", "count": len(custom), "detail": {"names": custom},
                         "text": f"The file carries {len(custom)} custom properties ({', '.join(custom[:6])})."})
    placeholders = [m.group(0) for p in body.iter(_w("p")) for m in PLACEHOLDER.finditer(_text(p))]
    if placeholders:
        findings.append({"code": "placeholders", "count": len(placeholders), "detail": {"examples": sorted(set(placeholders))[:8]},
                         "text": f"{len(placeholders)} drafting placeholders are unfilled (for example {placeholders[0]})."})
    removable = {"tracked_changes", "comments", "hidden_text", "metadata", "custom_properties", "reviewer_identities"}
    return {"ready": not findings, "findings": findings,
            "clean_copy_fixes": sorted(f["code"] for f in findings if f["code"] in removable),
            "needs_the_lawyer": sorted(f["code"] for f in findings if f["code"] not in removable)}


def _drop(el) -> None:
    parent = el.getparent()
    if parent is not None:
        parent.remove(el)


def _accept_story(root) -> None:
    """Accept every tracked change in a header, footer or note part."""
    for tag in DROP_MARKER:
        for el in list(root.iter(_w(tag))):
            _drop(el)
    for tag in DROP_WITH_CONTENT:           # deleted text (or, inside rPr, a deleted paragraph mark's marker)
        for el in list(root.iter(_w(tag))):
            _drop(el)
    for tag in KEEP_CONTENT:
        for el in list(root.iter(_w(tag))):
            parent = el.getparent()
            if parent is None:
                continue
            if _local(parent) == "rPr":
                _drop(el)          # an inserted paragraph mark: the marker only
                continue
            i = parent.index(el)
            for child in list(el):
                parent.insert(i, child)
                i += 1
            parent.remove(el)


def _people(pkg: Package) -> int:
    if not pkg.has("word/people.xml"):
        return 0
    return sum(1 for el in pkg.xml("word/people.xml") if _local(el) == "person")


def clean_copy(data: bytes) -> bytes:
    from app.documents.docx_review import accept_everything

    pkg = Package(accept_everything(data))
    for name in [n for n in pkg.names if n == "word/document.xml" or STORY_PARTS.match(n)]:
        root = pkg.xml(name)
        if name != "word/document.xml":
            _accept_story(root)
        for tag in ("commentRangeStart", "commentRangeEnd"):
            for el in list(root.iter(_w(tag))):
                _drop(el)
        for ref in list(root.iter(_w("commentReference"))):
            run = ref.getparent()
            _drop(run if run is not None and _local(run) == "r" else ref)
        for r in _hidden_runs(root):
            _drop(r)
        pkg.set_xml(name, root)
    for name in COMMENT_PARTS:
        if pkg.has(name):
            root = pkg.xml(name)
            for child in list(root):
                root.remove(child)
            pkg.set_xml(name, root)
    if pkg.has("docProps/core.xml"):
        root = pkg.xml("docProps/core.xml")
        for el in root:
            if _local(el) in CORE_PEOPLE:
                el.text = ""
        pkg.set_xml("docProps/core.xml", root)
    if pkg.has("docProps/app.xml"):
        root = pkg.xml("docProps/app.xml")
        for el in root:
            if _local(el) in APP_FIELDS:
                el.text = ""
        pkg.set_xml("docProps/app.xml", root)
    if pkg.has("docProps/custom.xml"):
        root = pkg.xml("docProps/custom.xml")
        for child in list(root):
            root.remove(child)
        pkg.set_xml("docProps/custom.xml", root)
    if pkg.has("word/settings.xml"):
        root = pkg.xml("word/settings.xml")
        for el in list(root.iter(_w("attachedTemplate"))):
            _drop(el)
        pkg.set_xml("word/settings.xml", root)
    return pkg.save()
