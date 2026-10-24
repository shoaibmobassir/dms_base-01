"""A document's versions say what the document's status says (plan 33).

A lawyer sets a document's status (Draft, Final, Executed, Filed, Superseded). Its versions carry a drafting state
too (developing, draft, final, executed, superseded), and the agent context view and the history screen read that
one first. Left alone it never moved: an Executed agreement held a "draft" version, and every later version stayed
"being worked on" for good. This keeps the two in step:

  * the current version takes the state the document's status calls for (Draft leaves it as drafting);
  * every earlier version that was a draft or final is replaced by a later one ("superseded");
  * a version a person marked official keeps that mark.
"""
from __future__ import annotations

# document status (lower case) -> the state its current version takes; Draft is not here: it stays drafting.
_STATE_OF_STATUS = {"final": "final", "filed": "final", "executed": "executed", "superseded": "superseded"}
_DRAFTING = ("developing", "draft")


def version_state_for(status: str | None, *, drafting: str = "developing") -> str:
    """The state a new current version takes for a document with this status."""
    return _STATE_OF_STATUS.get((status or "").strip().lower(), drafting)


def sync_version_state(conn, document_id: str) -> None:
    """Make the document's versions agree with its status. Runs in the caller's transaction (they commit)."""
    row = conn.execute(
        "SELECT status, current_version_id FROM documents WHERE document_id = %s", (document_id,)).fetchone()
    if not row or not row["current_version_id"]:
        return
    wanted = _STATE_OF_STATUS.get((row["status"] or "").strip().lower())
    if wanted:
        conn.execute(
            "UPDATE document_versions SET version_status = %s WHERE version_id = %s AND NOT coalesce(is_official, false)",
            (wanted, row["current_version_id"]))
    else:  # a status moved back to Draft: its version is a draft again, not a final one
        conn.execute(
            "UPDATE document_versions SET version_status = 'draft' WHERE version_id = %s AND NOT coalesce(is_official, false)"
            " AND version_status IN ('final', 'executed', 'superseded')", (row["current_version_id"],))
    conn.execute(
        """UPDATE document_versions SET version_status = 'superseded'
            WHERE document_id = %s AND version_id <> %s AND NOT coalesce(is_official, false)
              AND version_status IN ('developing', 'draft', 'final', 'executed')""",
        (document_id, row["current_version_id"]))
