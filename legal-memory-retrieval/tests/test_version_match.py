"""Plan 40 V6: which stored document a returning file is a version of (pure matcher, no database)."""
from __future__ import annotations

import hashlib
import io
import random

from docx import Document

from app.documents import version_match as VM

rng = random.Random(3)
WORDS = "supplier customer services fees invoice notice term termination liability warranty confidential".split()
A = [f"{i}.1 " + " ".join(rng.choice(WORDS) for _ in range(25)) + f" Reference ORC-{1000 + i}." for i in range(1, 30)]
B = [f"{i}.1 " + " ".join(rng.choice(WORDS) for _ in range(25)) + f" Item KXT-{5000 + i}." for i in range(1, 30)]


def docx(paras):
    d = Document()
    for p in paras:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def lib():
    a = docx(A)
    return [VM.LibraryVersion("DOC-A", "VER-A1", 1, "\n".join(A), hashlib.sha256(a).hexdigest(), "Agreement"),
            VM.LibraryVersion("DOC-B", "VER-B1", 1, "\n".join(B), None, "Lease")], a


def test_same_bytes_and_same_text_are_the_stored_version():
    library, a = lib()
    assert VM.match(library, a, "\n".join(A)).relation == "same_as_current"
    m = VM.match(library, docx(A), "\n".join(A))                  # re-saved: other bytes, same text
    assert (m.document_id, m.band, m.relation) == ("DOC-A", "auto", "same_as_current")


def test_light_edit_is_added_automatically_heavy_rework_is_suggested_unrelated_is_new():
    library, _ = lib()
    light = list(A)
    light[3] += " Notices by email are valid."
    m = VM.match(library, None, "\n".join(light))
    assert (m.document_id, m.band, m.relation) == ("DOC-A", "auto", "edited_from")
    heavy = A[:21] + [f"{i}.1 " + " ".join(rng.choice(WORDS) for _ in range(25)) for i in range(21, 30)]
    m = VM.match(library, None, "\n".join(heavy))
    assert (m.document_id, m.band) == ("DOC-A", "suggest")
    other = [f"{i}.1 " + " ".join(rng.choice(WORDS) for _ in range(25)) + f" Lot ZZ-{9000 + i}." for i in range(1, 30)]
    assert VM.match(library, None, "\n".join(other)).document_id is None


def test_identity_stamp_wins():
    from app.documents.docx_identity import stamp

    library, _ = lib()
    stamped = stamp(docx(["Completely rewritten."]), "DOC-B", "VER-B1")
    m = VM.match(library, stamped, "Completely rewritten.")
    assert (m.document_id, m.band) == ("DOC-B", "auto")


def test_empty_library_is_new():
    assert VM.match([], None, "x").document_id is None
