"""Document numbers (plan 21 S3).

Every document has a permanent firm-unique number (``documents.doc_number``). Lawyers
quote it alone ("85423") or with a version ("85423.4"). The internal ``document_id``
stays the key everywhere in the code; the number is what people see, type and print.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from app.api.acl import doc_read

# "85423", "85423.4", "#85423", "85423 v4", "85423-v4", "Doc 85423.4"
_REF = re.compile(r"^\s*(?:doc(?:ument)?\.?\s*)?#?\s*(\d{1,12})(?:\s*(?:\.|[-\s]?v\.?)\s*(\d{1,5}))?\s*$", re.I)

_UNSAFE = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')


def display(doc_number: int | None, version_number: int | None = None) -> str | None:
    """"85423" or "85423.4"; None for a row that has no number yet."""
    if doc_number is None:
        return None
    return f"{doc_number}.{version_number}" if version_number else str(doc_number)


def parse(ref: str) -> tuple[int, int | None] | None:
    """(number, version or None) if ``ref`` looks like a document number, else None."""
    m = _REF.match(ref or "")
    if not m:
        return None
    number, version = int(m.group(1)), int(m.group(2)) if m.group(2) else None
    if number < 1 or version == 0:
        return None
    return number, version


def download_name(title: str, extension: str, doc_number: int | None, version_number: int | None) -> str:
    """The name a downloaded file carries: "85423.4 - Share Purchase Agreement.docx".

    The number goes first so files sort and can be matched back to the DMS after an edit
    in Word. A title that already ends in the right extension keeps it once.
    """
    name = _UNSAFE.sub(" ", title or "").strip(" .") or "document"
    ext = extension if extension.startswith(".") or not extension else f".{extension}"
    if ext and PurePosixPath(name).suffix.lower() == ext.lower():
        name = name[: -len(ext)]
    elif not ext and PurePosixPath(name).suffix:
        ext = PurePosixPath(name).suffix
        name = name[: -len(ext)]
    name = name.strip(" .")[:150] or "document"
    prefix = display(doc_number, version_number)
    return f"{prefix} - {name}{ext}" if prefix else f"{name}{ext}"


def resolve(conn, member_id: str | None, ref: str) -> dict | None:
    """The document a number refers to, if the member may read it.

    Returns ``{document_id, doc_number, title, matter_id, version_id, version_number,
    current_version_number, display_number}`` or None. A number the member cannot read is
    indistinguishable from one that does not exist. A version that does not exist (or was
    deleted) is None too, not a silent fall back to the latest.
    """
    parsed = parse(ref)
    if parsed is None:
        return None
    number, version = parsed
    doc = conn.execute(
        f"""
        SELECT d.document_id, d.doc_number, d.title, d.matter_id, d.current_version_id,
               cv.version_number AS current_version_number
        FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN document_versions cv ON cv.version_id = d.current_version_id
        WHERE d.doc_number = %(n)s AND {doc_read('d')}
        """,
        {"n": number, "member_id": member_id},
    ).fetchone()
    if doc is None:
        return None
    version_id, version_number = doc["current_version_id"], doc["current_version_number"]
    if version is not None:
        if version == 1 and doc["current_version_id"] is None:
            version_id, version_number = None, 1  # a document that was never re-versioned is its own version 1
        else:
            row = conn.execute(
                """SELECT version_id, version_number FROM document_versions
                   WHERE document_id = %s AND version_number = %s AND deleted_at IS NULL""",
                (doc["document_id"], version),
            ).fetchone()
            if row is None:
                return None
            version_id, version_number = row["version_id"], row["version_number"]
    return {
        "document_id": doc["document_id"],
        "doc_number": doc["doc_number"],
        "title": doc["title"],
        "matter_id": doc["matter_id"],
        "version_id": version_id,
        # A never-re-versioned document is its own version 1, here and on its page.
        "version_number": version_number or 1,
        "current_version_number": doc["current_version_number"] or 1,
        "is_current_version": version is None or version_id == doc["current_version_id"],
        "display_number": display(doc["doc_number"], version_number or 1),
    }
