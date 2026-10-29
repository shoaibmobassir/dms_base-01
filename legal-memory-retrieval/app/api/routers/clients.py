from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row

from app.api.acl import ACL_CLAUSE
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["clients"])

SERVICE = "clients"


@router.get("/health")
def clients_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("")
def clients_list(
    q: str | None = Query(default=None),
    limit: int = Query(default=100, le=500),
    offset: int = Query(default=0, ge=0),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Clients, with the caller's view of their matters: open count and who leads most of them.

    Counts and the lead come only from matters the caller may see.
    """
    params: dict = {"member_id": member_id, "limit": limit, "offset": offset}
    where = "c.merged_into IS NULL"   # a record merged into another is found through the one that stayed
    if q:
        # …by its name, its number, a name it used to have, or a number it used to have
        where += """ AND (c.name ILIKE %(like)s OR c.industry ILIKE %(like)s OR c.client_number ILIKE %(like)s
                          OR EXISTS (SELECT 1 FROM unnest(c.aliases) a WHERE a ILIKE %(like)s)
                          OR EXISTS (SELECT 1 FROM client_number_aliases na WHERE na.client_id = c.client_id AND na.client_number ILIKE %(like)s))"""
        params["like"] = f"%{q}%"
    visible = f"""
        SELECT m.matter_id, m.client_id, m.status FROM matters m
        LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE {ACL_CLAUSE}
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                WITH vis AS ({visible})
                SELECT c.client_id, c.client_number, c.name, c.industry, c.size, c.headquarters, c.status,
                       (SELECT count(*) FROM vis WHERE vis.client_id = c.client_id
                          AND lower(coalesce(vis.status, 'open')) = 'open') AS open_matters,
                       (SELECT count(*) FROM vis WHERE vis.client_id = c.client_id) AS total_matters,
                       rp.name AS relationship_lead, rp.member_id AS relationship_lead_id
                FROM clients c
                LEFT JOIN LATERAL (
                    SELECT mb.member_id, mb.name FROM vis
                    JOIN matter_members mm ON mm.matter_id = vis.matter_id
                    JOIN members mb ON mb.member_id = mm.member_id
                    WHERE vis.client_id = c.client_id AND lower(coalesce(mm.role_on_matter, '')) = 'lead'
                    GROUP BY mb.member_id, mb.name
                    ORDER BY count(*) DESC, bool_or(mb.role = 'Partner') DESC, mb.member_id
                    LIMIT 1
                ) rp ON TRUE
                WHERE {where}
                ORDER BY c.name, c.client_id
                LIMIT %(limit)s OFFSET %(offset)s
                """,
                params,
            )
            items = list(cur.fetchall())
            cur.execute(f"SELECT COUNT(*) AS n FROM clients c WHERE {where}", params)
            total = cur.fetchone()["n"]
            return {"service": SERVICE, "total": total, "items": items}


@router.get("/{client_id}/matters")
def client_matters(
    client_id: str,
    member_id: str | None = Depends(resolve_member),
    limit: int = Query(default=20, le=100),
) -> dict:
    params = {"client_id": client_id, "member_id": member_id, "limit": limit}
    sql = f"""
        SELECT m.matter_id, m.matter_code, m.title, m.client_name, m.practice_area,
               m.status, m.opened_date, m.claim_amount,
               COALESCE(p.restricted, FALSE) AS restricted
        FROM matters m
        LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE m.client_id = %(client_id)s AND {ACL_CLAUSE}
        ORDER BY m.opened_date DESC NULLS LAST
        LIMIT %(limit)s
    """
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            items = list(cur.fetchall())
    return {"service": SERVICE, "client_id": client_id, "items": items}


@router.get("/{client_id}")
def client_detail(client_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM clients WHERE client_id = %(cid)s", {"cid": client_id})
            client = cur.fetchone()
            if not client:
                raise HTTPException(status_code=404, detail="Client not found")
            from app.firm import profile_fields

            client["profile_sections"] = profile_fields.sections(conn, "client", client.get("profile"))

            params = {"cid": client_id, "member_id": member_id}
            cur.execute(
                f"""
                SELECT m.matter_id, m.matter_code, m.matter_number, m.title, m.practice_area, m.status, m.opened_date
                FROM matters m
                LEFT JOIN permissions p ON p.matter_id = m.matter_id
                WHERE m.client_id = %(cid)s AND {ACL_CLAUSE}
                ORDER BY m.opened_date DESC NULLS LAST
                LIMIT 10
                """,
                params,
            )
            matters = list(cur.fetchall())

            # Notes sourced from a restricted matter are hidden like the matter itself.
            cur.execute(
                f"""
                SELECT n.note_id, n.kind, n.text, n.source_matter_id,
                       sm.matter_code AS source_matter_code, sm.matter_number AS source_matter_number,
                       n.author_member_id,
                       mb.name AS author_name, n.created_at
                FROM client_notes n
                LEFT JOIN matters sm ON sm.matter_id = n.source_matter_id
                LEFT JOIN permissions p ON p.matter_id = n.source_matter_id
                LEFT JOIN members mb ON mb.member_id = n.author_member_id
                WHERE n.client_id = %(cid)s
                  AND (n.source_matter_id IS NULL OR {ACL_CLAUSE})
                ORDER BY n.kind, n.created_at DESC
                """,
                params,
            )
            notes = list(cur.fetchall())

    client["matters"] = matters
    client["notes"] = notes
    from app.firm import client_extras

    with connect() as conn:
        client.update(client_extras.extras(conn, client_id))
    client["service"] = SERVICE
    return client
