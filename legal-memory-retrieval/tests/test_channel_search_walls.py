"""The keyword and vector channels rank passages first and join documents after; the permission clauses must hold."""
from __future__ import annotations

import asyncio

import psycopg

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.embeddings.pending import embed_pending_chunks
from app.storage.postgres import PgSearchStore, PgVectorStore
from tests.test_firm_embedding_profiles import FakeBge, bge_firm, fake_bge  # noqa: F401  (fixtures)

QUESTION = "notice of readiness tendered at the anchorage"


def _search(firm: str, member: str | None, matter_ids: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    async def run():
        async with await psycopg.AsyncConnection.connect(settings.app_database_url) as conn:
            await conn.execute("SELECT set_config('app.firm_id', %s, false)", (firm,))
            filters = {"matter_ids": matter_ids} if matter_ids else None
            words = await PgSearchStore().search(conn, QUESTION, member, limit=5, filters=filters)
            vector = FakeBge().encode([QUESTION])[0]
            near = await PgVectorStore().search(conn, vector, member, limit=5, filters=filters)
            return words, near

    with use_firm(firm):
        return asyncio.run(run())


def _set_access(firm: str, sql: str, params: tuple) -> None:
    with use_firm(firm), connect("system", fallback_firm=firm) as conn:
        conn.execute(sql, params)
        conn.commit()


def test_both_channels_rank_best_first_and_respect_walls(bge_firm):  # noqa: F811
    firm, matter, doc = bge_firm["firm"], bge_firm["matter"], bge_firm["doc"]
    with use_firm(firm):
        embed_pending_chunks([doc])
    best = f"{doc}-C01"

    for rows in _search(firm, "MEM-ANYONE"):
        assert rows[0]["chunk_id"] == best and rows[0]["title"] == "Charterparty" and rows[0]["matter_id"] == matter
        assert [r["score"] for r in rows] == sorted((r["score"] for r in rows), reverse=True)

    # The matter filter.
    assert all(rows for rows in _search(firm, "MEM-ANYONE", [matter]))
    assert _search(firm, "MEM-ANYONE", ["MTR-OTHER"]) == ([], [])

    # A walled matter: the outsider gets nothing, the listed member still does.
    _set_access(firm, "UPDATE permissions SET restricted = true, allowed_members = %s WHERE matter_id = %s",
                (["MEM-INSIDER"], matter))
    assert _search(firm, "MEM-ANYONE") == ([], [])
    assert all(rows for rows in _search(firm, "MEM-INSIDER"))

    # A screen beats the allow list.
    _set_access(firm, "UPDATE permissions SET denied_members = %s WHERE matter_id = %s", (["MEM-INSIDER"], matter))
    assert _search(firm, "MEM-INSIDER") == ([], [])

    # A private document narrows an open matter.
    _set_access(firm, "UPDATE permissions SET restricted = false, allowed_members = '{}', denied_members = '{}' "
                      "WHERE matter_id = %s", (matter,))
    _set_access(firm, "UPDATE chunks SET visible_to = %s WHERE document_id = %s", (["MEM-AUTHOR"], doc))
    assert _search(firm, "MEM-ANYONE") == ([], [])
    assert all(rows for rows in _search(firm, "MEM-AUTHOR"))

    # Another firm's session sees none of it.
    assert _search("FIRM-00001", "MEM-AUTHOR", [matter]) == ([], [])
