from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from psycopg.rows import dict_row

from app.api.sorting import order_by
from app.api.acl import ACL_CLAUSE, doc_acl, doc_read
from app.api.documents import (
    document_detail_enriched,
    document_diff,
    document_versions,
    ingest_document,
)
from app.api.ingest_jobs import (
    create_ingest_job,
    get_ingest_job,
    retry_ingest_job,
    run_ingest_job,
)
from app.api.schemas import IngestDocumentRequest, IngestJobRequest, VersionCreate, DevelopingVersionRequest
from app.audit import events as audit
from app.auth.deps import resolve_member
from app import search_query
from app.context import nl_filters
from app.db.connection import connect
from app.documents import (
    create_version,
    create_developing_version,
    list_versions as list_doc_versions,
    get_version,
    diff_versions,
)
from app.documents import archive as archive_svc
from app import access
from app.documents import numbers
from app.firm import profile_fields
from app.documents.anchor import AnchorTarget, resolve_anchor
from app.documents.canonical import (
    get_version_blocks,
    parse_canonical_blocks,
    save_canonical_blocks,
)

router = APIRouter(tags=["documents"])

# What the documents list can be sorted by.
DOCUMENT_SORT = {
    "date": "d.doc_date",
    "title": "lower(d.title)",
    "type": "lower(d.document_type)",
    "author": "lower(d.author_name)",
    "matter": "lower(m.title)",
    "number": "d.doc_number",
    "opened": "rc.last_at",
}

SERVICE = "documents"


@router.get("/health")
def documents_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("")
def documents_list(
    q: str | None = Query(default=None),
    natural: bool = Query(default=False, description="read q as plain language: dates, document types, clients, matters and people become filters"),
    matter_id: str | None = Query(default=None),
    client_id: str | None = Query(default=None),
    doc_type: str | None = Query(default=None),
    author: str | None = Query(default=None),
    status: str | None = Query(default=None, description="document status, e.g. Final"),
    checked_out: str | None = Query(default=None, pattern="^(mine|any)$", description="only documents checked out: by you, or by anyone"),
    mine: bool = Query(default=False, description="only documents you added or saved a version of"),
    favourite: bool = Query(default=False, description="only your favourites"),
    recent: bool = Query(default=False, description="only documents you opened recently (sort=opened lists them newest first)"),
    sort: str | None = Query(default=None, description="date, title, type, author, matter or number"),
    dir: str | None = Query(default=None, pattern="^(asc|desc)$"),
    homes: str = Query(default="matter", pattern="^(matter|all)$",
                       description="matter: the firm's matter documents (default); all: also projects, your library and templates"),
    home_kind: str | None = Query(default=None, pattern="^(matter|project|library|firm)$"),
    member_id: str | None = Depends(resolve_member),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    params: dict = {"member_id": member_id, "limit": limit, "offset": offset}
    # "all" is the reader's own list of everything they may open (doc_read is home-aware); firm-wide search, Ask
    # and retrieval keep the matter-only predicate.
    wheres = ([doc_read("d"), "d.archived_at IS NULL"] if homes == "all" else [ACL_CLAUSE, doc_acl("d")]) + \
        ["d.status IS DISTINCT FROM 'Deleted'"]
    if home_kind:
        wheres.append("d.home_kind = %(home_kind)s")
        params["home_kind"] = home_kind
    interpreted = None
    if natural and q:
        # Plain words become the same operators a person could type; the page shows them as chips they can remove.
        with connect() as nl_conn:
            interpreted = nl_filters.interpret(nl_conn, member_id, q)
        q = interpreted.query
    parsed = search_query.parse(q, "document")
    if q:
        # Operators (type:, status:, before:, is:…) become filters; the words left are searched in the name, the id,
        # the author, the text and every profile value (court filing number, parties, the firm's own fields).
        wheres += search_query.document_clauses(parsed, params)

        def term(name: str) -> str:
            return (f"(d.title ILIKE %({name})s OR d.document_id ILIKE %({name})s OR d.author_name ILIKE %({name})s"
                    f" OR d.body ILIKE %({name})s OR {profile_fields.search_clause('d', name)})")
        words = search_query.text_clause(parsed.text, params, term)
        if words:
            # A document number ("85423" or "85423.4") finds that document even when no text matches.
            if numbers.parse(parsed.text):
                params["q_number"] = numbers.parse(parsed.text)[0]
                words = f"({words} OR d.doc_number = %(q_number)s)"
            wheres.append(words)
    if matter_id:
        wheres.append("d.matter_id = %(matter_id)s")
        params["matter_id"] = matter_id
    if client_id:
        wheres.append("d.client_id = %(client_id)s")
        params["client_id"] = client_id
    if doc_type:
        wheres.append("d.document_type = %(doc_type)s")
        params["doc_type"] = doc_type
    if status:
        wheres.append("lower(d.status) = lower(%(status)s)")
        params["status"] = status
    if mine:
        wheres.append("""(EXISTS (SELECT 1 FROM document_versions mv WHERE mv.document_id = d.document_id AND mv.created_by_member_id = %(member_id)s)
                          OR EXISTS (SELECT 1 FROM upload_batch_files uf JOIN upload_batches ub ON ub.batch_id = uf.batch_id
                                     WHERE uf.document_id = d.document_id AND ub.created_by = %(member_id)s))""")
    if favourite:
        wheres.append("EXISTS (SELECT 1 FROM member_favourites mf WHERE mf.member_id = %(member_id)s AND mf.object_type = 'document' AND mf.object_id = d.document_id)")
    if recent:
        wheres.append("EXISTS (SELECT 1 FROM member_recents mr WHERE mr.member_id = %(member_id)s AND mr.object_type = 'document' AND mr.object_id = d.document_id)")
    if checked_out:
        wheres.append("EXISTS (SELECT 1 FROM document_checkouts co WHERE co.document_id = d.document_id"
                      + (" AND co.member_id = %(member_id)s)" if checked_out == "mine" else ")"))
    if author:
        wheres.append("d.author_name ILIKE %(author_like)s")
        params["author_like"] = f"%{author}%"
    where = " AND ".join(wheres)
    sql = f"""
        SELECT d.document_id, d.doc_number, d.matter_id, d.matter_code, d.title,
               d.document_type, d.author_name, d.doc_date, d.status, d.version,
               d.mime_type, m.title AS matter_title, m.matter_number, da.visibility AS privacy, d.profile,
               d.home_kind, d.home_id, coalesce(d.folder_path, '') AS folder_path,
               ck.member_id AS checked_out_by, ckm.name AS checked_out_by_name, ck.due_at < now() AS checkout_overdue,
               fv.object_id IS NOT NULL AS is_favourite, rc.last_at AS opened_at,
               CASE d.home_kind WHEN 'project' THEN pr.title
                    WHEN 'library' THEN CASE WHEN d.home_id = %(member_id)s THEN 'My library' ELSE 'Library of ' || lo.name END
                    WHEN 'firm' THEN 'Firm templates' ELSE m.title END AS home_label,
               -- someone else's library file nobody shared with the caller: seen only through Risk's oversight (audited on open)
               (d.home_kind = 'library' AND d.home_id IS DISTINCT FROM %(member_id)s AND %(member_id)s::text IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM document_shares s LEFT JOIN team_members tm ON s.principal_type = 'team' AND tm.team_id = s.principal_id
                                WHERE s.document_id = d.document_id
                                  AND ((s.principal_type = 'member' AND s.principal_id = %(member_id)s) OR tm.member_id = %(member_id)s))) AS oversight
        FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN matters m ON m.matter_id = d.matter_id
        LEFT JOIN projects pr ON d.home_kind = 'project' AND pr.project_id = d.home_id
        LEFT JOIN members lo ON d.home_kind = 'library' AND lo.member_id = d.home_id
        LEFT JOIN document_access da ON da.document_id = d.document_id
        LEFT JOIN document_checkouts ck ON ck.document_id = d.document_id
        LEFT JOIN members ckm ON ckm.member_id = ck.member_id
        LEFT JOIN member_favourites fv ON fv.member_id = %(member_id)s AND fv.object_type = 'document' AND fv.object_id = d.document_id
        LEFT JOIN member_recents rc ON rc.member_id = %(member_id)s AND rc.object_type = 'document' AND rc.object_id = d.document_id
        WHERE {where}
        {order_by(sort, dir, DOCUMENT_SORT, 'date', 'd.document_id')}
        LIMIT %(limit)s OFFSET %(offset)s
    """
    count_sql = f"""
        SELECT COUNT(*) AS n FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN matters m ON m.matter_id = d.matter_id
        WHERE {where}
    """
    count_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            items = list(cur.fetchall())
            cur.execute(count_sql, count_params)
            total = cur.fetchone()["n"]
    return {"service": SERVICE, "total": total, "items": items,
            # How the search box was read, so the page can show the filters and say what it could not use.
            "search": {"text": parsed.text, "filters": parsed.chips(), "problems": parsed.problems,
                       **({"interpreted": interpreted.as_dict()} if interpreted else {})}}


class ArchiveBody(BaseModel):
    reason: str


def _archive_call(fn, *args):
    try:
        with connect() as conn:
            out = fn(conn, *args)
    except archive_svc.ArchiveError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    if isinstance(out, list):
        return {"service": SERVICE, "items": [{**r, "archived_at": r["archived_at"].isoformat()} for r in out]}
    return {"service": SERVICE, **out}


@router.get("/archived")
def archived_documents(member_id: str | None = Depends(resolve_member)) -> dict:
    return _archive_call(archive_svc.list_archived, member_id)


@router.post("/{document_id}/archive")
def archive_document(document_id: str, body: ArchiveBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _archive_call(archive_svc.archive_document, member_id, document_id, body.reason)


@router.post("/{document_id}/withdraw")
def withdraw_document(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The undo after adding a document by mistake (plan 29 W6)."""
    return _archive_call(archive_svc.withdraw_addition, member_id, document_id)


@router.post("/{document_id}/restore")
def restore_document(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _archive_call(archive_svc.restore_document, member_id, document_id)


@router.get("/facets")
def documents_facets(member_id: str | None = Depends(resolve_member)) -> dict:
    """Document types in the caller's access scope, with counts (for the list filters)."""
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT d.document_type AS value, count(*) AS n
                FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
                WHERE {doc_read('d')} AND d.status IS DISTINCT FROM 'Deleted' AND d.document_type IS NOT NULL
                GROUP BY 1 ORDER BY 2 DESC, 1
                """,
                {"member_id": member_id},
            )
            types = list(cur.fetchall())
    return {"service": SERVICE, "document_types": types}


@router.post("/ingest")
def ingest_document_endpoint(
    req: IngestDocumentRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    result = ingest_document(req, member_id)
    result["service"] = SERVICE
    return result


def _require_integrations(member_id: str | None) -> None:
    """Server-side folder ingestion is an administrator's tool (it reads files from the server)."""
    from app import access

    with connect() as conn:
        if not access.has_permission(conn, member_id, "integrations.manage"):
            raise HTTPException(status_code=403, detail="Requires the 'integrations.manage' permission")


@router.post("/ingest/jobs")
def ingest_job_create(
    req: IngestJobRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _require_integrations(member_id)
    result = create_ingest_job(req.source_root, req.manifest, req.workers)
    if req.run_immediately:
        run_result = run_ingest_job(result["job_id"], req.manifest)
        result.update(run_result)
    result["service"] = SERVICE
    return result


@router.get("/ingest/jobs/{job_id}")
def ingest_job_status(
    job_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _require_integrations(member_id)
    result = get_ingest_job(job_id)
    result["service"] = SERVICE
    return result


@router.post("/ingest/jobs/{job_id}/retry")
def ingest_job_retry(
    job_id: str,
    req: IngestJobRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _require_integrations(member_id)
    result = retry_ingest_job(job_id, req.manifest)
    result["service"] = SERVICE
    return result


class ProfilePatch(BaseModel):
    """Any of: title, document_type, status, doc_date, author_name, profile ({field: value}; null clears a field)."""
    changes: dict


class ProfileBulk(BaseModel):
    document_ids: list[str]
    changes: dict


def _profile_call(fn, *args):
    from app.firm import FirmError

    with connect() as conn:
        try:
            return fn(conn, *args)
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **exc.extra}) from exc


@router.post("/profile/bulk")
def documents_profile_bulk(body: ProfileBulk, member_id: str | None = Depends(resolve_member)) -> dict:
    """Give many documents the same class, status, date or profile values; says which succeeded."""
    from app.documents import profile as doc_profile

    return {"service": SERVICE, **_profile_call(doc_profile.bulk_update, member_id, body.document_ids, body.changes)}


@router.get("/{document_id}/profile")
def document_profile(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.documents import profile as doc_profile

    return {"service": SERVICE, **_profile_call(doc_profile.get_profile, member_id, document_id)}


@router.patch("/{document_id}/profile")
def document_profile_update(document_id: str, body: ProfilePatch, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.documents import profile as doc_profile

    return {"service": SERVICE, **_profile_call(doc_profile.update_profile, member_id, document_id, body.changes)}


@router.get("/by-number/{ref}")
def document_by_number(ref: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Go to a document by the number lawyers quote: "85423", or "85423.4" for one version.

    A number the caller may not read answers exactly like one that does not exist.
    """
    with connect() as conn:
        found = numbers.resolve(conn, member_id, ref)
    if found is None:
        raise HTTPException(status_code=404, detail="No document with that number, or you cannot open it")
    return {"service": SERVICE, **found}


@router.get("/{document_id}")
def document_detail(
    document_id: str,
    highlight_chunk: str | None = Query(default=None, description="chunk_id to highlight"),
    chunk_id: str | None = Query(default=None, description="alias for highlight_chunk"),
    q: str | None = Query(default=None),
    lean: bool = Query(default=False, description="Header only — no body or chunks"),
    track: bool = Query(default=True, description="false: a lookup by a program, not a person opening the document (kept off their recent list)"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    chunk = highlight_chunk or chunk_id
    access.PRIVILEGED_LOOK.set(None)
    try:
        result = document_detail_enriched(
            document_id,
            member_id,
            highlight_chunk=chunk,
            q=q,
            lean=lean,
        )
    except HTTPException as exc:
        if exc.status_code == 404:
            audit.record("document.view", member_id=member_id, outcome="denied", object_type="document", object_id=document_id)
        raise
    # One audit row per look (plan 29 W10): a read allowed only through walls.manage (Risk opening a private file) is
    # recorded as a privileged read, once per look, and not also as an ordinary view.
    privileged = access.PRIVILEGED_LOOK.get() is not None
    if not privileged and member_id:
        with connect() as conn:
            info = access.document_access(conn, member_id, document_id)
        if info.get("privileged"):
            access.record_privileged_read(member_id, result.get("document_id") or document_id, result.get("matter_id"), "view")
            privileged = True
    if not privileged:
        audit.record("document.view", member_id=member_id, object_type="document", object_id=document_id,
                     matter_id=result.get("matter_id"))
    if track:
        from app import personal

        personal.touch(member_id, "document", result.get("document_id") or document_id.upper())
    result["service"] = SERVICE
    return result


# ── Related documents (plan 21 S10) ─────────────────────────────────────────

class RelateBody(BaseModel):
    document_id: str = Field(min_length=1, max_length=64)
    relation: str = Field(default="related", max_length=40)
    note: str = Field(default="", max_length=500)


@router.get("/{document_id}/related")
def get_related(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Documents linked to this one (either direction) that the caller may open."""
    from app import personal
    from app.api.routers.personal import run

    return {"service": SERVICE, "items": run(personal.related, member_id, document_id.upper()),
            "relations": [{"value": k, "label": v} for k, v in personal.RELATION_LABELS.items()]}


@router.post("/{document_id}/related", status_code=201)
def post_related(document_id: str, body: RelateBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Link another document: by its id or its number ("85423")."""
    from app import personal
    from app.api.routers.personal import run
    from app.documents import numbers

    other = body.document_id.strip()
    if numbers.parse(other):
        with connect() as conn:
            found = numbers.resolve(conn, member_id, other)
        other = (found or {}).get("document_id") or other
    return {"service": SERVICE, "items": run(personal.relate, member_id, document_id.upper(), other.upper(), body.relation, body.note)}


@router.delete("/{document_id}/related/{other_id}")
def delete_related(document_id: str, other_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app import personal
    from app.api.routers.personal import run

    return {"service": SERVICE, "items": run(personal.unrelate, member_id, document_id.upper(), other_id.upper())}


# ── Document Versioning ─────────────────────────────────────────────────────


def _check_doc_access(document_id: str, member_id: str | None) -> None:
    """Verify ACL allows access to the document."""
    doc_id = document_id.upper()
    params = {"doc_id": doc_id, "member_id": member_id}
    access_sql = f"""
        SELECT d.visible_to FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = %(doc_id)s AND {doc_read('d')}
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(access_sql, params)
            row = cur.fetchone()
            if not row:
                audit.record("document.access", member_id=member_id, outcome="denied", object_type="document", object_id=doc_id)
                raise HTTPException(status_code=404, detail="Document not found or access denied")
            if row["visible_to"] is not None and member_id is not None:
                # Private/restricted: someone let in only by walls.manage is audited on every read.
                from app import access

                info = access.document_access(conn, member_id, doc_id)
                if info["privileged"]:
                    access.record_privileged_read(member_id, doc_id, info["matter_id"], "documents_api")


@router.post("/{document_id}/versions")
def create_document_version(
    document_id: str,
    body: VersionCreate,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Create a new immutable version of the document."""
    # ACL check
    _check_doc_access(document_id, member_id)
    version = create_version(
        document_id=document_id.upper(),
        body=body.body,
        title=body.title,
        author_name=body.author_name,
        source=body.source,
        version_status=body.version_status,
        version_label=body.version_label,
        audit_event={"member_id": member_id},
    )
    return {"service": SERVICE, "status": "created", "version": version}


@router.post("/{document_id}/versions/developing")
def create_developing_version_endpoint(
    document_id: str,
    body: DevelopingVersionRequest | None = None,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Create a new developing/working version from the current document body."""
    _check_doc_access(document_id, member_id)
    req = body or DevelopingVersionRequest()
    version = create_developing_version(
        document_id=document_id.upper(),
        author_name=req.author_name,
    )
    return {"service": SERVICE, "status": "created", "version": version}


@router.get("/{document_id}/versions")
def document_versions_endpoint(
    document_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _check_doc_access(document_id, member_id)
    versions = list_doc_versions(document_id.upper())
    return {"service": SERVICE, "document_id": document_id, "versions": versions}


@router.get("/{document_id}/versions/{version_id}")
def document_version_detail(
    document_id: str,
    version_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _check_doc_access(document_id, member_id)
    version = get_version(document_id.upper(), version_id)
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return {"service": SERVICE, "version": version}


@router.get("/{document_id}/versions/{version_id}/diff")
def document_version_diff(
    document_id: str,
    version_id: str,
    compare_with: str = Query(description="version_id to compare against"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    _check_doc_access(document_id, member_id)
    # Both versions must belong to the document that was access-checked.
    if get_version(document_id.upper(), version_id) is None or get_version(document_id.upper(), compare_with) is None:
        raise HTTPException(status_code=404, detail="Version not found")
    result = diff_versions(version_id, compare_with)
    result["service"] = SERVICE
    return result


@router.get("/{document_id}/diff")
def document_diff_endpoint(
    document_id: str,
    compare_with_id: str | None = Query(default=None),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    result = document_diff(document_id, compare_with_id, member_id)
    result["service"] = SERVICE
    return result


@router.get("/{document_id}/chunks")
def document_chunks_endpoint(
    document_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int | None = Query(default=None, ge=1, le=200),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Return chunks for a document. Pass limit to page; omit for the full set."""
    doc_id = document_id.upper()
    params = {"doc_id": doc_id, "member_id": member_id}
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
                "SELECT COUNT(*) AS n FROM chunks WHERE document_id = %(doc_id)s",
                {"doc_id": doc_id},
            )
            total = int(cur.fetchone()["n"])
            if limit is None:
                cur.execute(
                    "SELECT chunk_id, chunk_index, text FROM chunks"
                    " WHERE document_id = %(doc_id)s ORDER BY chunk_index",
                    {"doc_id": doc_id},
                )
            else:
                cur.execute(
                    "SELECT chunk_id, chunk_index, text FROM chunks"
                    " WHERE document_id = %(doc_id)s ORDER BY chunk_index"
                    " LIMIT %(limit)s OFFSET %(offset)s",
                    {"doc_id": doc_id, "limit": limit, "offset": offset},
                )
            return {
                "service": SERVICE,
                "document_id": doc_id,
                "chunks": list(cur.fetchall()),
                "total": total,
                "offset": offset,
                "limit": limit,
            }


@router.get("/{document_id}/versions/{version_id}/chunks")
def get_version_hierarchical_chunks(
    document_id: str,
    version_id: str,
    children_only: bool = Query(default=False),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Version-scoped hierarchical chunks (parent section + child paragraph groups)."""
    _check_doc_access(document_id, member_id)
    from app.documents.hierarchical_chunks import get_version_chunks

    chunks = get_version_chunks(version_id, children_only=children_only)
    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "chunks": chunks,
        "count": len(chunks),
    }


@router.get("/chunks/{chunk_id}/context")
def get_chunk_context_envelope(
    chunk_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Full context envelope for a chunk (client/matter/folder/doc/section/page)."""
    from app.documents.hierarchical_chunks import build_context_envelope_for_chunk

    # The chunk's document decides access (unknown chunks and denied ones are both 404).
    with connect() as conn:
        row = conn.execute("SELECT document_id FROM chunks WHERE chunk_id = %s", (chunk_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Chunk not found")
    _check_doc_access(row["document_id"] if isinstance(row, dict) else row[0], member_id)
    envelope = build_context_envelope_for_chunk(chunk_id)
    if envelope is None:
        raise HTTPException(status_code=404, detail="Chunk not found")
    return {"service": SERVICE, "chunk_id": chunk_id, "context_envelope": envelope}


# ── Canonical AST Blocks & Intelligence ──────────────────────────────────────


def _blocks_of_version(document_id: str, version_id: str) -> list[dict]:
    """Blocks of one version of this document (404 when the version belongs to another document).

    Access is decided by the document, so the version must be one of its own.
    """
    ver = get_version(document_id.upper(), version_id)
    if ver is None:
        raise HTTPException(status_code=404, detail="Version not found")
    blocks = get_version_blocks(version_id)
    if not blocks and ver.get("body"):
        parsed = parse_canonical_blocks(ver["body"], document_id.upper(), version_id)
        save_canonical_blocks(parsed)
        blocks = [b.to_dict() for b in parsed]
    return blocks


@router.get("/{document_id}/versions/{version_id}/blocks")
def get_version_blocks_endpoint(
    document_id: str,
    version_id: str,
    offset: int = Query(default=0, ge=0, alias="from"),
    limit: int | None = Query(default=None, ge=1, le=200),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Canonical AST blocks. Pass from+limit to page; omit limit for the full set."""
    _check_doc_access(document_id, member_id)
    blocks = _blocks_of_version(document_id, version_id)

    total = len(blocks)
    if limit is not None:
        blocks = blocks[offset : offset + limit]

    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "blocks": blocks,
        "total": total,
        "total_blocks": total,
        "from": offset,
        "limit": limit,
    }


@router.get("/{document_id}/versions/{version_id}/search")
def search_version_blocks_endpoint(
    document_id: str,
    version_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Find a phrase in this version of the document (access checked like the blocks)."""
    from app.documents.block_search import search_blocks

    _check_doc_access(document_id, member_id)
    blocks = _blocks_of_version(document_id, version_id)
    return {"service": SERVICE, "document_id": document_id, "version_id": version_id, **search_blocks(blocks, q)}


@router.get("/{document_id}/versions/{version_id}/outline")
def get_version_outline_endpoint(
    document_id: str,
    version_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Heading tree for the left outline. Native headings only."""
    _check_doc_access(document_id, member_id)
    if get_version(document_id.upper(), version_id) is None:
        raise HTTPException(status_code=404, detail="Version not found")
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT block_id, section_id, section_title, page_number, sequence, block_type
                FROM document_blocks
                WHERE version_id = %(vid)s
                  AND (
                    block_type = 'heading'
                    OR (section_id IS NOT NULL AND section_id <> '')
                  )
                ORDER BY sequence ASC
                """,
                {"vid": version_id},
            )
            rows = list(cur.fetchall())
    # Prefer explicit headings; fall back to any block that carries a section_id.
    headings = [r for r in rows if r.get("block_type") == "heading"]
    if not headings:
        headings = rows
    outline = []
    for i, row in enumerate(headings):
        title = row.get("section_title") or row.get("section_id") or f"Section {i + 1}"
        outline.append(
            {
                "block_id": row["block_id"],
                "section_id": row.get("section_id"),
                "section_title": title,
                "page_number": row.get("page_number") or 1,
                "sequence": row.get("sequence"),
                "index": i,
                "outline_source": "native",
            }
        )
    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "outline": outline,
        "outline_source": "native" if outline else None,
    }


class ResolveAnchorRequest(BaseModel):
    quoted_text: str
    text_hash: str | None = None
    block_id: str | None = None
    page_number: int = 1
    start_offset: int = 0
    end_offset: int = 0


@router.post("/{document_id}/versions/{version_id}/resolve-anchor")
def resolve_anchor_endpoint(
    document_id: str,
    version_id: str,
    req: ResolveAnchorRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Resolve a content anchor (exact → fuzzy → semantic). PDF coords are not required."""
    _check_doc_access(document_id, member_id)
    target = AnchorTarget(
        version_id=version_id,
        quoted_text=req.quoted_text,
        text_hash=req.text_hash,
        block_id=req.block_id,
        page_number=req.page_number,
        start_offset=req.start_offset,
        end_offset=req.end_offset,
    )
    resolved = resolve_anchor(target)
    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "resolved": resolved.to_dict(),
    }


@router.get("/{document_id}/versions/{version_id}/findings")
def get_version_findings_endpoint(
    document_id: str,
    version_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Retrieve all structured AI findings and durable evidence anchors for a document version."""
    _check_doc_access(document_id, member_id)
    from app.documents import list_version_findings

    findings = list_version_findings(document_id.upper(), version_id)
    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "findings": findings,
        "count": len(findings),
    }


@router.post("/{document_id}/versions/{version_id}/diff/{compare_with_id}")
def document_multilevel_diff_endpoint(
    document_id: str,
    version_id: str,
    compare_with_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Compute complete dual-level diff: word-level redline + structured semantic legal delta."""
    _check_doc_access(document_id, member_id)
    from app.documents.diff import diff_document_versions

    result = diff_document_versions(version_id, compare_with_id)
    return {"service": SERVICE, "diff": result.to_dict()}


class AnnotationCreateRequest(BaseModel):
    quoted_text: str
    annotation_type: str = "user_highlight"
    block_id: str | None = None
    page_number: int = 1
    start_offset: int = 0
    end_offset: int = 0
    author_name: str | None = None
    finding_id: str | None = None
    content: str | None = None


@router.post("/{document_id}/versions/{version_id}/annotations")
def create_annotation_endpoint(
    document_id: str,
    version_id: str,
    req: AnnotationCreateRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Create a durable annotation attached to a canonical block.

    The author is always the signed-in member (``author_name`` in the request is ignored).
    Page comments go through ``/api/editor/documents/{id}/comments``, which applies the comment rules.
    """
    _check_doc_access(document_id, member_id)
    from app.documents import create_annotation
    from app.documents.editing import _member_name

    if req.annotation_type == "comment":
        raise HTTPException(status_code=422, detail="Add comments through /api/editor/documents/{id}/comments")
    with connect() as conn:
        owns = conn.execute("SELECT 1 FROM document_versions WHERE version_id = %s AND document_id = %s",
                            (version_id, document_id.upper())).fetchone()
        author_name = _member_name(conn, member_id) if member_id else None
    if not owns:
        raise HTTPException(status_code=404, detail="Version not found")

    ann = create_annotation(
        document_id=document_id.upper(),
        version_id=version_id,
        quoted_text=req.quoted_text,
        annotation_type=req.annotation_type,
        block_id=req.block_id,
        page_number=req.page_number,
        start_offset=req.start_offset,
        end_offset=req.end_offset,
        author_id=member_id,
        author_name=author_name,
        finding_id=req.finding_id,
        content=req.content,
    )
    return {"service": SERVICE, "status": "created", "annotation": ann}


@router.get("/{document_id}/versions/{version_id}/annotations")
def list_annotations_endpoint(
    document_id: str,
    version_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """List all active annotations for a version."""
    _check_doc_access(document_id, member_id)
    from app.documents import list_annotations

    anns = list_annotations(document_id.upper(), version_id)
    return {
        "service": SERVICE,
        "document_id": document_id,
        "version_id": version_id,
        "annotations": anns,
        "count": len(anns),
    }


# ---------------------------------------------------------------------------
# Document download URL (Phase 4: SourceDocument support)
# ---------------------------------------------------------------------------

def _original_file(
    document_id: str, version_id: str | None, member_id: str | None,
) -> tuple[bytes, str, str, str, str | None]:
    """Load the original bytes of a document version or an assistant-generated file.

    Returns (data, mime_type, filename, kind, resolved_version_id); kind is "document" or "generated".
    Access is decided before any bytes are read: the matter ACL for documents, the
    owner for generated files. Unknown ids and denied access are both 404.
    """
    from app.chat.tools.generation_tools import generated_dir
    from app.storage.object_store import get_object_store

    with connect() as conn:
        doc = conn.execute(
            "SELECT document_id, title, current_version_id, source_uri, mime_type, doc_number FROM documents WHERE document_id = %s",
            (document_id,),
        ).fetchone()

    if doc is None:
        with connect() as conn:
            art = conn.execute(
                "SELECT owner_member_id, filename, storage_path, mime_type FROM generated_artifacts WHERE artifact_id = %s",
                (document_id,),
            ).fetchone()
        # Generated files belong to the member whose conversation produced them.
        if art is None or art["owner_member_id"] is None or art["owner_member_id"] != member_id:
            audit.record("document.download", member_id=member_id, outcome="denied", object_type="generated", object_id=document_id)
            raise HTTPException(status_code=404, detail="Document not found")
        path = Path(art["storage_path"]).resolve()
        if not path.is_relative_to(generated_dir()) or not path.is_file():
            raise HTTPException(status_code=404, detail="Document file not available for download")
        return path.read_bytes(), art["mime_type"], art["filename"], "generated", None

    _check_doc_access(document_id, member_id)
    vid = version_id or doc["current_version_id"]
    uri, mime = doc["source_uri"], doc["mime_type"]
    version_number = 1  # a never-re-versioned document is its own version 1
    if vid:
        with connect() as conn:
            ver = conn.execute(
                "SELECT storage_uri, mime_type, deleted_at, version_number FROM document_versions WHERE version_id = %s AND document_id = %s",
                (vid, document_id),
            ).fetchone()
        if ver is None and version_id:
            raise HTTPException(status_code=404, detail="Version not found")
        if ver and ver["deleted_at"] is not None:
            # Never fall back to the document's first upload: for a deleted first version that is the purged file.
            raise HTTPException(status_code=410, detail="This version was deleted and its file is gone")
        if ver:
            version_number = ver["version_number"]
        if ver and ver["storage_uri"]:
            uri, mime = ver["storage_uri"], ver["mime_type"] or mime
    if not uri:
        raise HTTPException(status_code=404, detail="Document file not available for download")
    try:
        data = get_object_store().get(uri)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Document file not available for download") from None
    # "85423.4 - Title.docx": the number travels with the file so it can be matched back after editing in Word.
    filename = numbers.download_name(doc["title"], Path(uri).suffix or "", doc["doc_number"], version_number)
    return data, mime or "application/octet-stream", filename, "document", vid


def _require_download(member_id: str | None, document_id: str) -> None:
    """A view-only matter: people who can only read it may not take its documents away."""
    from app import access
    from app.access import bulk

    with connect() as conn:
        try:
            bulk.require_download(conn, member_id, document_id.upper())
        except access.AccessError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/{document_id}/download")
def document_download(
    document_id: str,
    version_id: str | None = Query(default=None, description="defaults to the current version"),
    for_word: bool = Query(default=False, description="a Word file to edit with the Word pane: it carries which document and version it is"),
    member_id: str | None = Depends(resolve_member),
):
    """Download the original file of a document version, or an assistant-generated file."""
    from fastapi.responses import Response

    data, mime, filename, kind, vid = _original_file(document_id, version_id, member_id)
    if kind != "generated":
        _require_download(member_id, document_id)
    if kind == "generated":
        audit.record("document.download", member_id=member_id, object_type="generated", object_id=document_id,
                     detail={"filename": filename})
    else:
        audit.record("document.download", member_id=member_id, object_type="document", object_id=document_id,
                     matter_id=audit.matter_of_document(document_id), detail={"version_id": vid})
        if for_word and filename.lower().endswith(".docx") and vid:
            from app.documents import docx_identity

            data = docx_identity.stamp(data, document_id.upper(), vid)
    return Response(
        content=data,
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


def _word_file_to_send(document_id: str, version_id: str | None, member_id: str | None) -> tuple[bytes, str, str | None]:
    data, _mime, filename, kind, vid = _original_file(document_id, version_id, member_id)
    if kind == "generated" or not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=422, detail="The send check is for Word documents.")
    _require_download(member_id, document_id)
    return data, filename, vid


@router.get("/{document_id}/send-check")
def document_send_check(
    document_id: str,
    version_id: str | None = Query(default=None, description="defaults to the current version"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """What in the Word file the other side should not see before it leaves the firm (tracked changes, comments,
    hidden text, people in the properties, unfilled placeholders), and which of those a clean copy removes."""
    from app.documents import send_check

    data, filename, vid = _word_file_to_send(document_id, version_id, member_id)
    return {"service": "documents", "document_id": document_id.upper(), "version_id": vid, "filename": filename,
            **send_check.check(data)}


@router.get("/{document_id}/send-copy")
def document_send_copy(
    document_id: str,
    version_id: str | None = Query(default=None, description="defaults to the current version"),
    member_id: str | None = Depends(resolve_member),
):
    """A copy to send: every change accepted; comments, hidden text, the people and company in the properties and
    Precentis's identity stamp removed. Placeholders stay for the lawyer to fill. The DMS version is not changed."""
    from fastapi.responses import Response

    from app.documents import send_check

    data, filename, vid = _word_file_to_send(document_id, version_id, member_id)
    clean = send_check.clean_copy(data)
    audit.record("document.send_copy", member_id=member_id, object_type="document", object_id=document_id.upper(),
                 matter_id=audit.matter_of_document(document_id), detail={"version_id": vid,
                                                                          "removed": send_check.check(data)["clean_copy_fixes"]})
    name = filename[:-5] + " (clean).docx"
    return Response(content=clean, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/{document_id}/render")
def document_render(
    document_id: str,
    version_id: str | None = Query(default=None, description="defaults to the current version"),
    view: str = Query(default="markup", pattern="^(markup|final|original)$",
                      description="Word files with tracked changes: as filed (markup), all accepted, or all rejected"),
    member_id: str | None = Depends(resolve_member),
):
    """Return the document as a PDF for the in-app viewer.

    PDFs are returned as they are. Word files are converted to PDF when a converter
    is installed on the server; otherwise 415 tells the viewer to show the text view.
    """
    from fastapi.responses import Response

    from app.documents.pdf_render import RenderUnavailable, to_pdf

    data, mime, filename, _kind, _vid = _original_file(document_id, version_id, member_id)
    if view != "markup" and filename.lower().endswith(".docx"):
        from app.documents.docx_review import accept_everything, reject_everything

        data = accept_everything(data) if view == "final" else reject_everything(data)
    try:
        pdf = to_pdf(data, mime, filename)
    except RenderUnavailable as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from None
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(Path(filename).stem)}.pdf",
            # A named version never changes; "the current version" does with every save, so the
            # browser must revalidate it (a stale copy would show the previous version's pages).
            "Cache-Control": "private, max-age=3600" if version_id else "private, no-cache",
        },
    )


def _generated_text(document_id: str, member_id: str | None) -> dict:
    """Text of an assistant-generated file (owner only), for the viewer's text view."""
    from app.ingest.extractors.dispatch import extract_from_bytes

    data, _mime, filename, _kind, _vid = _original_file(document_id, None, member_id)
    extracted = extract_from_bytes(filename, data)
    pages = [(p.page_number, p.text) for p in extracted.pages if p.text.strip()]
    return {
        "document_id": document_id,
        "title": filename,
        "text": extracted.text,
        "chunk_count": 0,
        "pages": [{"page": n, "text": t} for n, t in pages] or [{"page": 1, "text": extracted.text}],
    }


@router.get("/{document_id}/pages/{page_number}/words")
def document_page_words(
    document_id: str,
    page_number: int,
    version_id: str | None = Query(default=None),
    member_id: str | None = Depends(resolve_member),
):
    """OCR word boxes for one page, so the viewer can highlight quotes on scanned pages."""
    from app.documents.page_words import WordsUnavailable, page_words
    from app.documents.pdf_render import RenderUnavailable, to_pdf

    if page_number < 1:
        raise HTTPException(status_code=422, detail="page_number starts at 1")
    data, mime, filename, _kind, _vid = _original_file(document_id, version_id, member_id)
    try:
        return page_words(to_pdf(data, mime, filename), page_number)
    except (RenderUnavailable, WordsUnavailable) as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from None


@router.get("/{document_id}/text")
def document_text(
    document_id: str,
    member_id: str | None = Depends(resolve_member),
    version_id: str | None = Query(default=None, description="an earlier version (a citation's); defaults to the current"),
):
    """
    Return the full extracted text of a document by joining its leaf chunks.
    Used by the chat agent for read_document tool calls and the source viewer.

    With ``version_id`` it is that version's text (plan 38): a citation keeps showing the words it quoted after the
    document has newer versions. The search index holds only the current version, so an earlier one is read from its
    own blocks, or its stored text.
    """
    with connect() as conn:
        row = conn.execute(
            "SELECT d.document_id, d.title, d.body, d.current_version_id, v.version_number AS current_version_number "
            "FROM documents d LEFT JOIN document_versions v ON v.version_id = d.current_version_id WHERE d.document_id = %s",
            (document_id.upper(),),
        ).fetchone()
    if not row:
        return _generated_text(document_id, member_id)
    _check_doc_access(document_id, member_id)
    versions = {"current_version_id": row["current_version_id"], "current_version_number": row["current_version_number"]}
    if isinstance(version_id, str) and version_id and version_id != row["current_version_id"]:  # direct calls pass no Query
        return {"document_id": row["document_id"], "title": row["title"], **versions,
                **_earlier_version_text(row["document_id"], version_id)}
    with connect() as conn:

        chunks = conn.execute(
            """
            SELECT text FROM chunks
            WHERE document_id = %s AND NOT is_parent
            ORDER BY chunk_index ASC
            """,
            (row["document_id"],),
        ).fetchall()

        from app.chat.tools.document_tools import fetch_document_pages

        pages = fetch_document_pages(conn, row["document_id"])

    full_text = "\n".join(c["text"] for c in chunks) if chunks else ""
    if not full_text and not pages and (row.get("body") or "").strip():
        # Not chunked yet (e.g. a record created without a file): the stored body is the text.
        full_text = row["body"]
        pages = [(1, row["body"])]
    return {
        "document_id": row["document_id"],
        "title": row["title"],
        "text": full_text,
        "chunk_count": len(chunks),
        "pages": [{"page": page, "text": text} for page, text in pages],
        "version_id": row["current_version_id"],
        "version_number": row["current_version_number"],
        "is_current": True,
        **versions,
    }


def _earlier_version_text(document_id: str, version_id: str) -> dict:
    """An earlier version's text and pages, from its own blocks (exact pages) or else its stored text."""
    with connect() as conn:
        ver = conn.execute("SELECT version_id, version_number, body, deleted_at FROM document_versions "
                           "WHERE document_id = %s AND version_id = %s", (document_id, version_id)).fetchone()
        if ver is None:
            raise HTTPException(status_code=404, detail="Version not found")
        if ver["deleted_at"] is not None:
            raise HTTPException(status_code=410, detail="This version's content was deleted for good")
        blocks = conn.execute("SELECT page_number, text FROM document_blocks WHERE version_id = %s ORDER BY sequence",
                              (version_id,)).fetchall()
    pages: list[tuple[int, list[str]]] = []
    for b in blocks:
        page, text = int(b["page_number"] or 1), str(b["text"] or "").strip()
        if not text:
            continue
        if pages and pages[-1][0] == page:
            pages[-1][1].append(text)
        else:
            pages.append((page, [text]))
    body = ver["body"] or ""
    joined = [{"page": page, "text": "\n".join(parts)} for page, parts in pages] or ([{"page": 1, "text": body}] if body else [])
    return {"text": "\n".join(p["text"] for p in joined), "chunk_count": 0, "pages": joined,
            "version_id": ver["version_id"], "version_number": ver["version_number"], "is_current": False}
