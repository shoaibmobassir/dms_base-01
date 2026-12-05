"""Before a Word document leaves the firm: the check names what the other side should not see, and the clean copy
removes it, except placeholders, which only the lawyer can fill."""
from __future__ import annotations

import io

from docx import Document

from app.documents import docx_identity, send_check
from app.documents.docx_review import core_properties, read_revisions
from tests.word_fixtures import build


def _messy() -> bytes:
    """The three-reviewer fixture (tracked changes, comments) plus hidden text, a placeholder, people and a company
    in the properties, and Precentis's identity stamp."""
    d = Document(io.BytesIO(build()))
    p = d.add_paragraph("The price is ")
    p.add_run("[●]")
    hidden = d.add_paragraph("Visible. ").add_run("Internal: client will accept 8%.")
    hidden.font.hidden = True
    d.core_properties.author = "Helena Voss"
    d.core_properties.last_modified_by = "Ravi Kalra"
    buf = io.BytesIO()
    d.save(buf)
    return docx_identity.stamp(buf.getvalue(), "DOC-123", "VER-456")


def _codes(report: dict) -> set[str]:
    return {f["code"] for f in report["findings"]}


def test_the_check_names_everything_the_other_side_should_not_see():
    report = send_check.check(_messy())
    assert not report["ready"]
    assert {"tracked_changes", "comments", "hidden_text", "metadata", "custom_properties", "placeholders"} <= _codes(report)
    changes = next(f for f in report["findings"] if f["code"] == "tracked_changes")
    assert "Ravi Kalra" in changes["detail"]["authors"]
    meta = next(f for f in report["findings"] if f["code"] == "metadata")
    assert meta["detail"]["creator"] == "Helena Voss" and meta["detail"]["lastModifiedBy"] == "Ravi Kalra"
    assert report["needs_the_lawyer"] == ["placeholders"]


def test_the_clean_copy_removes_what_it_can_and_keeps_the_placeholder_for_the_lawyer():
    clean = send_check.clean_copy(_messy())
    report = send_check.check(clean)
    assert _codes(report) == {"placeholders"}
    assert read_revisions(clean) == []
    assert not any(core_properties(clean).get(k) for k in ("creator", "lastModifiedBy"))
    assert docx_identity.identity(clean) == (None, None)
    text = "\n".join(p.text for p in Document(io.BytesIO(clean)).paragraphs)
    assert "within 30 days" in text                  # the insertion is accepted, not dropped
    assert "Internal: client will accept 8%." not in text and "Visible." in text
    assert "[●]" in text


def test_a_clean_file_is_ready():
    d = Document()
    d.add_paragraph("A short letter with nothing to hide.")
    d.core_properties.author = ""
    d.core_properties.last_modified_by = ""
    buf = io.BytesIO()
    d.save(buf)
    report = send_check.check(buf.getvalue())
    assert report["ready"] and report["findings"] == []


def test_the_clean_copy_still_opens_in_word():
    clean = send_check.clean_copy(_messy())
    assert Document(io.BytesIO(clean)).paragraphs   # python-docx parses every part it needs


def _with_header_change_and_people() -> bytes:
    """A header carrying a tracked insertion and deletion by a reviewer, and people.xml naming that reviewer."""
    import zipfile

    from lxml import etree

    d = Document()
    d.add_paragraph("Body text.")
    header_p = d.sections[0].header.paragraphs[0]
    header_p.add_run("Draft ")
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ins = etree.SubElement(header_p._p, f"{{{W}}}ins", {f"{{{W}}}id": "901", f"{{{W}}}author": "Ravi Kalra"})
    r = etree.SubElement(ins, f"{{{W}}}r")
    etree.SubElement(r, f"{{{W}}}t").text = "v3"
    dele = etree.SubElement(header_p._p, f"{{{W}}}del", {f"{{{W}}}id": "902", f"{{{W}}}author": "Ravi Kalra"})
    r2 = etree.SubElement(dele, f"{{{W}}}r")
    etree.SubElement(r2, f"{{{W}}}delText").text = "v2"
    buf = io.BytesIO()
    d.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in src.infolist():
            z.writestr(item, src.read(item.filename))
        z.writestr("word/people.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
                   '<w15:person w15:author="Ravi Kalra"><w15:presenceInfo w15:providerId="AD" w15:userId="ravi@firm.example"/>'
                   '</w15:person></w15:people>')
    return out.getvalue()


def test_changes_in_headers_and_reviewer_identities_are_found_and_removed():
    data = _with_header_change_and_people()
    report = send_check.check(data)
    assert {"tracked_changes", "reviewer_identities"} <= _codes(report)
    clean = send_check.clean_copy(data)
    assert not {"tracked_changes", "reviewer_identities"} & _codes(send_check.check(clean))
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(clean))
    header = next(z.read(n).decode() for n in z.namelist() if n.startswith("word/header"))
    assert "Ravi Kalra" not in header and "v3" in header and "v2" not in header
    assert "ravi@firm.example" not in z.read("word/people.xml").decode()
    assert Document(io.BytesIO(clean)).sections[0].header.paragraphs[0].text == "Draft v3"
