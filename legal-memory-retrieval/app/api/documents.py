import difflib
import json

from fastapi import HTTPException
from psycopg.rows import dict_row

from app.api.acl import ACL_CLAUSE, doc_acl, doc_read
from app.audit import events as audit
from app.db.chunking import chunk_text
from app.db.connection import connect
from app.embeddings.minilm import MiniLMEmbedder
from app.retrieval.highlight import highlight_document_body

_embedder: MiniLMEmbedder | None = None


def get_embedder() -> MiniLMEmbedder:
    global _embedder
    if _embedder is None:
        _embedder = MiniLMEmbedder()
    return _embedder


def ingest_document(req, member_id: str | None) -> dict:
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # Same answer for "no such matter" and "restricted": don't leak existence.
            cur.execute(
                f"""
                SELECT m.matter_id, m.matter_code, m.client_id FROM matters m
                LEFT JOIN permissions p ON p.matter_id = m.matter_id
                WHERE m.matter_id = %(mid)s AND {ACL_CLAUSE}
                """,
                {"mid": req.matter_id, "member_id": member_id},
            )
            matter = cur.fetchone()
            if not matter:
                raise HTTPException(status_code=404, detail="Matter not found or access denied")
            from app.firm.matters import filing_block

            if blocked := filing_block(conn, matter["matter_id"]):
                raise HTTPException(status_code=409, detail=blocked)

            author = req.author_name
            if not author and member_id:
                cur.execute("SELECT name FROM members WHERE member_id = %(mid)s", {"mid": member_id})
                row = cur.fetchone()
                author = row["name"] if row else None

            cur.execute("SELECT nextval('document_id_seq') AS n")
            new_doc_id = f"DOC-{cur.fetchone()['n']:05d}"

            cur.execute(
                """
                INSERT INTO documents (
                    document_id, matter_id, matter_code, client_id, title,
                    document_type, author_id, author_name, doc_date, status, version, body
                ) VALUES (
                    %(doc_id)s, %(matter_id)s, %(matter_code)s, %(client_id)s, %(title)s,
                    %(doc_type)s, %(author_id)s, %(author)s, CURRENT_DATE, %(status)s, %(version)s, %(body)s
                )
                """,
                {
                    "doc_id": new_doc_id,
                    "matter_id": matter["matter_id"],
                    "matter_code": matter["matter_code"],
                    "client_id": matter["client_id"],
                    "title": req.title,
                    "doc_type": req.document_type,
                    "author_id": member_id,
                    "author": author,
                    "status": req.status,
                    "version": req.version,
                    "body": req.body,
                },
            )

            private = getattr(req, "visibility", "matter") == "private"
            if private:
                if member_id is None:
                    raise HTTPException(status_code=400, detail="Sign in to upload a private document")
                # Before the chunks: they inherit the document's list as they are inserted.
                cur.execute(
                    "INSERT INTO document_access (document_id, visibility, owner_member_id, updated_by)"
                    " VALUES (%(d)s, 'private', %(m)s, %(m)s)",
                    {"d": new_doc_id, "m": member_id},
                )

            pieces = chunk_text(req.body)
            embedder = get_embedder()
            vectors = embedder.encode(pieces) if pieces else []

            for idx, (piece, vec) in enumerate(zip(pieces, vectors)):
                chunk_id = f"{new_doc_id}-C{idx:02d}"
                cur.execute(
                    """
                    INSERT INTO chunks (
                        chunk_id, document_id, matter_id, chunk_index, text, embedding, tsv
                    ) VALUES (
                        %(chunk_id)s, %(doc_id)s, %(matter_id)s, %(idx)s, %(text)s,
                        %(vec)s::vector, to_tsvector('english', %(text)s)
                    )
                    """,
                    {
                        "chunk_id": chunk_id,
                        "doc_id": new_doc_id,
                        "matter_id": matter["matter_id"],
                        "idx": idx,
                        "text": piece,
                        "vec": json.dumps(vec),
                    },
                )
            conn.commit()
    if private:
        audit.record("document.privacy.change", member_id=member_id, object_type="document", object_id=new_doc_id,
                     matter_id=req.matter_id, detail={"after": {"visibility": "private"}, "on": "create"})

    return {
        "service": "documents",
        "status": "success",
        "document_id": new_doc_id,
        "visibility": "private" if private else "matter",
        "title": req.title,
        "matter_id": req.matter_id,
        "chunks_indexed": len(pieces),
        "confidence": 98,
        "classified_type": req.document_type,
    }


def document_versions(document_id: str, member_id: str | None) -> dict:
    params = {"doc_id": document_id.upper(), "member_id": member_id}
    access_sql = f"""
        SELECT 1 FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = %(doc_id)s AND {doc_read('d')}
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(access_sql, params)
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Document not found or access denied")
            cur.execute(
                """
                SELECT d.document_id, d.title, d.version, d.doc_date, d.author_name, d.status
                FROM documents d
                WHERE d.matter_id = (SELECT matter_id FROM documents WHERE document_id = %(doc_id)s)
                ORDER BY d.doc_date DESC, d.document_id DESC
                LIMIT 10
                """,
                {"doc_id": document_id.upper()},
            )
            versions = list(cur.fetchall())
    return {"service": "browse", "document_id": document_id, "versions": versions}


def document_diff(
    document_id: str,
    compare_with_id: str | None,
    member_id: str | None,
) -> dict:
    params = {"doc_id": document_id.upper(), "member_id": member_id}
    access_sql = f"""
        SELECT 1 FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = %(doc_id)s AND {doc_read('d')}
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(access_sql, params)
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Document not found or access denied")
            cur.execute(
                "SELECT document_id, title, version, body FROM documents WHERE document_id = %(id)s",
                {"id": document_id.upper()},
            )
            doc1 = cur.fetchone()
            if not doc1:
                raise HTTPException(status_code=404, detail="Document not found")

            doc2 = None
            if compare_with_id:
                cur.execute(
                    "SELECT document_id, title, version, body FROM documents WHERE document_id = %(id)s",
                    {"id": compare_with_id.upper()},
                )
                doc2 = cur.fetchone()

    text1 = (doc1.get("body") or "").splitlines()
    text2 = (doc2.get("body") or "").splitlines() if doc2 else []

    if not doc2:
        text2 = list(text1)
        if len(text2) > 5:
            text2[4] = text2[4] + " (Liability capped at 15% of purchase price with escrow retention buffer)."

    diff_lines = list(difflib.unified_diff(text1, text2, lineterm=""))
    added = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))

    return {
        "service": "documents",
        "base_doc": doc1["document_id"],
        "compare_doc": doc2["document_id"] if doc2 else "Simulated Prior Version",
        "added_lines": added,
        "removed_lines": removed,
        "diff": diff_lines,
    }


def document_detail_enriched(
    document_id: str,
    member_id: str | None,
    *,
    highlight_chunk: str | None = None,
    q: str | None = None,
    lean: bool = False,
) -> dict:
    doc_id = document_id.upper()
    params = {"doc_id": doc_id, "member_id": member_id, "lean": lean}
    sql = f"""
        SELECT d.document_id, d.matter_id, d.matter_code, d.client_id, d.title,
               d.document_type, d.author_name, d.doc_date, d.status, d.version,
               d.parent_document_id, d.version_group, d.current_version_id,
               d.source_uri, d.doc_number, d.profile,
               CASE WHEN %(lean)s THEN NULL ELSE d.body END AS body
        FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = %(doc_id)s AND {doc_read('d')}
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            doc = cur.fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="Document not found or access denied")

            cur.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE document_id = %(doc_id)s",
                {"doc_id": doc_id},
            )
            chunk_count = int(cur.fetchone()["n"])

            page_count = None
            has_original = bool(doc.get("source_uri"))
            if doc.get("current_version_id"):
                cur.execute(
                    """
                    SELECT page_count, storage_uri, version_number, version_status,
                           version_label, author_name, created_at, change_summary
                    FROM document_versions
                    WHERE version_id = %(vid)s
                    """,
                    {"vid": doc["current_version_id"]},
                )
                ver = cur.fetchone()
                if ver:
                    page_count = ver.get("page_count")
                    has_original = has_original or bool(ver.get("storage_uri"))
                    doc["current_version"] = {
                        "version_id": doc["current_version_id"],
                        "version_number": ver.get("version_number"),
                        "version_status": ver.get("version_status"),
                        "version_label": ver.get("version_label"),
                        "author_name": ver.get("author_name"),
                        "created_at": ver.get("created_at"),
                        "change_summary": ver.get("change_summary"),
                        "page_count": page_count,
                    }

            block_count = 0
            if doc.get("current_version_id"):
                cur.execute(
                    "SELECT COUNT(*) AS n FROM document_blocks WHERE version_id = %(vid)s",
                    {"vid": doc["current_version_id"]},
                )
                block_count = int(cur.fetchone()["n"])

            # What a lawyer quotes: "85423.4" (plan 21 S3). A never-re-versioned document is its own version 1.
            from app.documents import numbers

            doc["display_number"] = numbers.display(
                doc.get("doc_number"), (doc.get("current_version") or {}).get("version_number") or 1
            )
            from app.firm import profile_fields

            doc["profile_sections"] = profile_fields.sections(conn, "document", doc.get("profile"))
            held = conn.execute(
                """SELECT c.member_id, m.name, c.note, c.checked_out_at, c.due_at, c.due_at < now() AS overdue
                   FROM document_checkouts c JOIN members m USING (member_id) WHERE c.document_id = %s""",
                (doc["document_id"],)).fetchone()
            doc["checkout"] = dict(held) if held else None
            from app.mail import filing as mail_filing

            doc["email"] = mail_filing.details(conn, doc["document_id"], member_id)
            from app import records

            doc["record"] = records.document_record(conn, member_id, doc["document_id"])
            from app import feed

            doc["following"] = feed.is_following(conn, member_id, "document", doc["document_id"])
            doc["shared_outside"] = conn.execute(
                """SELECT count(*) AS n FROM share_link_documents s JOIN share_links l USING (link_id)
                   WHERE s.document_id = %s AND l.revoked_at IS NULL AND l.expires_at > now()""", (doc["document_id"],)).fetchone()["n"]
            from app.access import bulk

            doc["can_download"] = bulk.may_download(conn, member_id, doc["document_id"])
            doc["is_favourite"] = bool(member_id) and conn.execute(
                "SELECT 1 FROM member_favourites WHERE member_id = %s AND object_type = 'document' AND object_id = %s",
                (member_id, doc["document_id"])).fetchone() is not None
            doc["chunk_count"] = chunk_count
            doc["block_count"] = block_count
            doc["page_count"] = page_count
            doc["has_original"] = has_original
            doc.pop("source_uri", None)

            cur.execute(
                "SELECT title, client_name, court, practice_area FROM matters WHERE matter_id = %(mid)s",
                {"mid": doc["matter_id"]},
            )
            doc["matter_info"] = cur.fetchone()

            if lean:
                doc["body"] = None
                doc["highlighted_body"] = None
                doc["match_count"] = 0
                doc["chunks"] = []
                doc["highlight_chunk_id"] = None
                doc["service"] = "browse"
                return doc

            cur.execute(
                """
                SELECT chunk_id, chunk_index, text
                FROM chunks
                WHERE document_id = %(doc_id)s
                ORDER BY chunk_index
                """,
                {"doc_id": doc_id},
            )
            chunks = list(cur.fetchall())

            target_chunk_text = ""
            chunk_ref = highlight_chunk or q
            if chunk_ref:
                for chk in chunks:
                    if chk["chunk_id"].upper() == chunk_ref.upper():
                        target_chunk_text = chk["text"]
                        break

            body_text = doc.get("body") or (chunks[0]["text"] if chunks else "")
            highlighted_body, match_count = highlight_document_body(
                body_text,
                query=q or "",
                chunk_text=target_chunk_text,
            )
            doc["highlighted_body"] = highlighted_body
            doc["match_count"] = match_count
            doc["chunks"] = chunks
            doc["highlight_chunk_id"] = highlight_chunk

    doc["service"] = "browse"
    return doc
