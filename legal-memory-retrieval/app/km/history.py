"""Version-history evidence for Ask the Firm.

The chunk index holds one version of each document. A question about what a
clause used to say, or what changed, cannot find the earlier wording there.
When a question asks for history, this module reads the stored versions of the
documents the normal search already surfaced, builds change records for the
sections that were rewritten, and returns them as passages.

It reads only documents that normal search returned (so access is already
checked), never writes, and is off unless ``ASK_VERSION_HISTORY`` is set.
"""
from __future__ import annotations

import os
from collections import defaultdict
from typing import Any

from app.retrieval.version_timeline import (
    VersionBlock,
    build_change_records,
    execution_records,
    rank_texts,
    record_text,
    route,
)

MAX_DOCS = 3
MAX_RECORDS = 3
STEP_CHARS = 420


def enabled() -> bool:
    return os.environ.get("ASK_VERSION_HISTORY", "").strip().lower() in {"1", "true", "yes", "on"}


def wants_history(question: str) -> bool:
    return route(question) in {"history", "asof"}


def _blocks(conn, document_id: str) -> list[VersionBlock]:
    rows = conn.execute(
        """
        SELECT v.version_number, v.version_status, v.created_at, b.section_id, b.text, b.text_hash, b.section_title, b.sequence
        FROM document_versions v
        JOIN document_blocks b ON b.version_id = v.version_id
        WHERE v.document_id = %s AND v.deleted_at IS NULL
          AND length(b.text) >= 24
          AND coalesce(b.block_type, '') NOT IN ('heading', 'header', 'footer', 'page_number')
        ORDER BY v.version_number, b.sequence
        """,
        (document_id,),
    ).fetchall()
    out = []
    for r in rows:
        get = (lambda k, i: r[k] if isinstance(r, dict) else r[i])
        out.append(
            VersionBlock(
                version_number=int(get("version_number", 0)),
                version_status=str(get("version_status", 1) or ""),
                recorded_at=get("created_at", 2).isoformat(),
                section_id=str(get("section_id", 3) or ""),
                text=get("text", 4),
                text_hash=get("text_hash", 5),
                heading=str(r.get("section_title") or "") if isinstance(r, dict) else str(r[6] or ""),
                sequence=int(r.get("sequence", 0)) if isinstance(r, dict) else int(r[7]),
            )
        )
    return out


def _execution(conn, document_id: str):
    rows = conn.execute(
        """SELECT version_number, version_status, created_at, body, content_sha256
           FROM document_versions WHERE document_id = %s AND deleted_at IS NULL
           ORDER BY version_number""",
        (document_id,),
    ).fetchall()
    return execution_records([
        VersionBlock(r["version_number"], r["version_status"] or "", r["created_at"].isoformat(),
                     "", r["body"] or "", r["content_sha256"])
        for r in rows
    ])


def _compact(record, title: str) -> str:
    label = record.section_id if record.section_id[:1].isupper() else f"section {record.section_id}"
    lines = [f"VERSION HISTORY of {label} — each wording, oldest first"]
    for step in record.steps:
        text = " ".join(step.text.split())[:STEP_CHARS]
        section = f" · Section {step.section_id}" if step.section_id and step.section_id != record.section_id else ""
        lines.append(f"Version {step.version_number}{section} ({step.version_status or 'stored'}, recorded {step.recorded_at[:19]}): {text}")
    return "\n".join(lines)


def history_passages(conn, question: str, passages: list[dict]) -> list[dict[str, Any]]:
    """Change-record passages for the documents ``passages`` already surfaced."""
    if not enabled() or not wants_history(question):
        return []
    seen: list[str] = []
    meta: dict[str, dict] = {}
    for p in passages:
        did = p.get("document_id")
        if did and did not in meta:
            meta[did] = p
            seen.append(did)
    out: list[dict[str, Any]] = []
    for did in seen[:MAX_DOCS]:
        blocks = _blocks(conn, did)
        records = build_change_records(blocks) or _execution(conn, did)
        if not records:
            continue
        title = str(meta[did].get("title") or "")
        order = rank_texts(question, [(r.section_id, record_text(title, r)) for r in records])
        by_text = {record_text(title, r): r for r in records}
        for text in order[:MAX_RECORDS]:
            rec = by_text[text]
            base = dict(meta[did])
            base.update(
                text=_compact(rec, title),
                section_title=f"Section {rec.section_id} · version history",
                page_number=None,
                chunk_id=f"{did}:history:{rec.section_id}:{rec.earliest.text_hash[:12]}",
                score=float(base.get("score") or 0) + 1.0,
            )
            out.append(base)
    return out
