"""The editable form of a firm document: its paragraphs, and the original Word file when there is one.

Paragraph ids used by the edit engine and by ``docx_tracked`` must name the same paragraphs, so
a .docx is read from its ORIGINAL file (``Document.paragraphs``: body paragraphs, tables
excluded). Other formats are edited as text: the extracted pages split into paragraphs.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from app.api.acl import doc_read

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass
class EditableDocument:
    document_id: str
    title: str
    paragraphs: list[str]
    source: str                  # "docx" | "text"
    docx: bytes | None = None
    version_id: str | None = None


def load_editable(conn, document_id: str, member_id: str | None) -> EditableDocument | None:
    """None when the document does not exist or the member may not see it."""
    from app.storage.object_store import get_object_store

    row = conn.execute(
        f"""
        SELECT d.document_id, d.title, d.current_version_id,
               coalesce(v.storage_uri, d.source_uri) AS uri, coalesce(v.mime_type, d.mime_type) AS mime,
               coalesce(v.body, d.body) AS body
        FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN document_versions v ON v.version_id = d.current_version_id
        WHERE d.document_id = %(id)s AND {doc_read('d')}
        """,
        {"id": document_id, "member_id": member_id},
    ).fetchone()
    if not row:
        return None
    uri, mime = row["uri"], row["mime"]
    if uri and (mime == DOCX_MIME or str(uri).lower().endswith(".docx")):
        try:
            from app.documents.editing import _review_paragraphs

            data = get_object_store().get(uri)
            paragraphs, _ = _review_paragraphs(data, None)
            paras = [p["text"] for p in paragraphs]
            return EditableDocument(document_id, row["title"], paras, "docx", data, row["current_version_id"])
        except Exception:
            pass  # unreadable original: fall back to the extracted text
    from app.documents.editing import _text_paragraphs

    paras = [p["text"] for p in _text_paragraphs(row["body"] or "")]
    return EditableDocument(document_id, row["title"], paras, "text", None, row["current_version_id"])
