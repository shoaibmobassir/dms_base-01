"""The operations an agent has on the firm's context (plan 32, phase 5).

One set of functions behind both doors: the HTTP routes under ``/api/context`` and the MCP tools. Each takes the
database connection and the person the agent acts for, and returns plain data. Every one of them reads only what
that person may read; a document they may not open answers exactly as one that does not exist.
"""
from __future__ import annotations

from typing import Any

from app import search_query
from app.agents import runtime as agent_runtime
from app.api.acl import ACL_CLAUSE
from app.context import permits
from app.context.search import find_context
from app.sources import registry

MAX_TEXT = 60_000          # characters of a document in one read; the rest is read by offset

AUTHORITY_MEANING = {
    "executed": "A signed or completed version. The strongest evidence of what was agreed.",
    "final": "An agreed final version, not yet recorded as signed.",
    "draft": "A draft, under review or still being developed. Do not treat it as agreed.",
    "superseded": "Replaced by a newer final or executed document.",
    "reference": "The firm's own library or precedent material, not client work product.",
    "withdrawn": "Moved to the trash.",
    "unspecified": "No status is recorded, so it is not known whether it is final.",
}


class ContextError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


NOT_FOUND = "No such item, or you cannot open it."


def resolve_matter(conn, member_id: str | None, ref: str) -> str:
    row = conn.execute(
        f"""SELECT m.matter_id FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE (upper(m.matter_id) = upper(%(ref)s) OR lower(m.matter_number) = lower(%(ref)s) OR lower(m.matter_code) = lower(%(ref)s))
              AND {ACL_CLAUSE}{agent_runtime.clause("m")} LIMIT 1""", {"ref": (ref or "").strip(), "member_id": member_id, **agent_runtime.params()}).fetchone()
    if row is None:
        raise ContextError(404, "No matter with that number, or you cannot open it.")
    return row["matter_id"]


def resolve_document(conn, member_id: str | None, ref: str) -> str:
    """A document id or number (85423, 85423.2) to its id, for a document the person may read; else not found."""
    from app.documents import numbers

    ref = (ref or "").strip()
    if not ref:
        raise ContextError(422, "Give the item's id or document number.")
    found = numbers.resolve(conn, member_id, ref)
    document_id = found["document_id"] if found else ref.upper()
    if not permits.may_read(conn, member_id, document_id):
        raise ContextError(404, NOT_FOUND)
    if agent_runtime.current().via_key:
        home = conn.execute("SELECT matter_id FROM documents WHERE document_id = %s", (document_id,)).fetchone()
        if not agent_runtime.allows_matter(conn, home["matter_id"] if home else None):
            raise ContextError(404, NOT_FOUND)          # outside the agent's bounds: exactly as if it did not exist
    return document_id


def search(conn, member_id: str | None, args: dict) -> dict:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ContextError(422, "Give a query.")
    matter_id = resolve_matter(conn, member_id, str(args["matter"])) if args.get("matter") else None
    try:
        limit, per_doc = int(args.get("limit") or 8), int(args.get("per_doc") or 3)
    except (TypeError, ValueError) as exc:
        raise ContextError(422, "limit and per_doc are numbers.") from exc
    return find_context(conn, member_id, query, limit=limit, per_doc=max(1, min(per_doc, 6)), matter_id=matter_id,
                        natural=bool(args.get("natural", True)))


def _card(conn, member_id: str | None, document_id: str) -> dict:
    row = conn.execute(
        """SELECT ci.*, m.matter_number, m.title AS matter_title, cl.name AS client_name
             FROM context_items ci LEFT JOIN matters m ON m.matter_id = ci.matter_id LEFT JOIN clients cl ON cl.client_id = m.client_id
            WHERE ci.item_id = %s""", (document_id,)).fetchone()
    if row is None:
        raise ContextError(404, NOT_FOUND)
    why = permits.explain(conn, member_id, document_id)
    if why is None:
        raise ContextError(404, NOT_FOUND)
    from app.agents.origin import origin_sql

    origin = conn.execute(f"SELECT {origin_sql('d')} AS o FROM documents d WHERE d.document_id = %s", (document_id,)).fetchone()["o"]
    return {
        "item_id": row["item_id"], "title": row["title"], "document_type": row["document_type"],
        "date": row["doc_date"].isoformat() if row["doc_date"] else None, "author": row["author_name"],
        "matter": {"matter_id": row["matter_id"], "number": row["matter_number"], "title": row["matter_title"]},
        "client": row["client_name"],
        "source": {"kind": row["source_kind"], "system": row["source_system"], "ref": row["source_ref"], "url": row["source_url"]},
        "authority": row["authority"], "authority_meaning": AUTHORITY_MEANING.get(row["authority"], ""),
        "origin": origin,
        "version": {"version_id": row["version_id"], "number": row["version_number"]},
        "permitted_because": why["reasons"],
    }


def get_item(conn, member_id: str | None, ref: str, *, text: bool = False, offset: int = 0) -> dict:
    """The item's card; with ``text`` also a part of its text (view-only readers may not take text away)."""
    document_id = resolve_document(conn, member_id, ref)
    card = _card(conn, member_id, document_id)
    if not text:
        return card
    from fastapi import HTTPException

    from app.api.routers import documents_router

    try:
        documents_router._require_download(member_id, document_id)
        result = documents_router.document_text(document_id, member_id)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise ContextError(404, NOT_FOUND) from exc
        raise ContextError(exc.status_code, str(exc.detail)) from exc
    full = result.get("text") or result.get("full_text") or "\n\n".join(str(p.get("text") or "") for p in (result.get("pages") or []) if isinstance(p, dict))
    offset = max(0, int(offset or 0))
    part = full[offset:offset + MAX_TEXT]
    card["text"] = {"offset": offset, "characters": len(part), "total": len(full), "part": part,
                    "next_offset": offset + len(part) if offset + len(part) < len(full) else None}
    return card


def explain(conn, member_id: str | None, ref: str) -> dict:
    """Why the person may use this item, and what to be careful of."""
    from app.api.routers import documents_router
    from fastapi import HTTPException

    document_id = resolve_document(conn, member_id, ref)
    card = _card(conn, member_id, document_id)
    try:
        documents_router._require_download(member_id, document_id)
        may_take_text = True
    except HTTPException:
        may_take_text = False
    cautions = []
    if card["authority"] in ("draft", "superseded", "unspecified", "reference"):
        cautions.append({"code": card["authority"], "text": AUTHORITY_MEANING[card["authority"]]})
    return {"item_id": card["item_id"], "may_use": True, "permitted_because": card["permitted_because"], "authority": card["authority"],
            "authority_meaning": card["authority_meaning"], "source": card["source"], "may_read_full_text": may_take_text, "cautions": cautions}


def list_matters(conn, member_id: str | None, args: dict) -> dict:
    query = str(args.get("query") or "").strip()[:200]
    limit = max(1, min(int(args.get("limit") or 20), 50))
    params: dict[str, Any] = {"member_id": member_id, "limit": limit, **agent_runtime.params()}
    wheres = [ACL_CLAUSE + agent_runtime.clause("m")]
    parsed = search_query.parse(query, "matter")
    wheres += search_query.matter_clauses(parsed, params)
    words = search_query.text_clause(
        parsed.text, params, lambda n: f"(m.title ILIKE %({n})s OR m.matter_code ILIKE %({n})s OR m.matter_number ILIKE %({n})s OR m.client_name ILIKE %({n})s)")
    if words:
        wheres.append(words)
    if args.get("status"):
        wheres.append("m.status ILIKE %(status_like)s")
        params["status_like"] = f"%{args['status']}%"
    rows = conn.execute(
        f"""SELECT m.matter_id, m.matter_number, m.title, m.client_name, m.practice_area, m.status, m.opened_date
              FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
             WHERE {' AND '.join(wheres)} ORDER BY m.opened_date DESC NULLS LAST, m.matter_id LIMIT %(limit)s""", params).fetchall()
    return {"matters": [{**dict(r), "opened_date": r["opened_date"].isoformat() if r["opened_date"] else None} for r in rows], "acting_as": member_id}


def matter_summary(conn, member_id: str | None, ref: str) -> dict:
    from app.km import directory

    matter_id = resolve_matter(conn, member_id, ref)
    cards = directory.matter_cards(conn, [matter_id], member_id, max_docs=40)
    if not cards:
        raise ContextError(404, "No matter with that number, or you cannot open it.")
    card = cards[0]
    by_authority = conn.execute(
        """SELECT ci.authority, count(*) AS n FROM context_items ci
             JOIN documents d ON d.document_id = ci.item_id
            WHERE ci.matter_id = %(mid)s AND ci.archived_at IS NULL AND (%(member_id)s::text IS NULL OR d.visible_to IS NULL OR %(member_id)s::text = ANY(d.visible_to))
            GROUP BY 1 ORDER BY 2 DESC""", {"mid": matter_id, "member_id": member_id}).fetchall()
    return {
        "matter": {k: (str(card[k]) if card.get(k) is not None and k.endswith("_date") else card.get(k)) for k in
                   ("matter_id", "matter_code", "title", "client_name", "opposing_party", "practice_area", "matter_type", "jurisdiction", "court", "status",
                    "opened_date", "closed_date", "outcome", "facts", "legal_issues")},
        "team": card.get("team") or [],
        "documents": {"total": card.get("document_count"), "by_authority": {r["authority"]: r["n"] for r in by_authority},
                      "sample": [{"item_id": d["document_id"], "title": d["title"], "document_type": d.get("document_type"),
                                  "date": str(d["doc_date"]) if d.get("doc_date") else None} for d in (card.get("documents") or [])[:20]]},
        "open_deadlines": [{**d, "due_date": str(d["due_date"])} for d in card.get("deadlines") or []],
        "acting_as": member_id,
    }


def sources() -> dict:
    """The kinds of source the firm's context can come from, and which are available."""
    return {"sources": [k.describe() for k in registry.all_kinds()], "authority": AUTHORITY_MEANING}
