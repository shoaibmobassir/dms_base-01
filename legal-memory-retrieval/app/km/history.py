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
        SELECT v.version_number, v.version_status, v.created_at, b.section_id, b.text, b.text_hash
        FROM document_versions v
        JOIN document_blocks b ON b.version_id = v.version_id
        WHERE v.document_id = %s AND v.deleted_at IS NULL
          AND length(b.text) >= 80
          AND coalesce(b.block_type, '') NOT IN ('header', 'footer', 'page_number')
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
            )
        )
    return out


def _compact(record, title: str) -> str:
    lines = [f"VERSION HISTORY of section {record.section_id} — each wording, oldest first"]
    for step in record.steps:
        text = " ".join(step.text.split())[:STEP_CHARS]
        lines.append(f"Version {step.version_number} ({step.version_status or 'stored'}, recorded {step.recorded_at[:19]}): {text}")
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
        if len({b.version_number for b in blocks}) < 2:
            continue
        records = build_change_records(blocks)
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
                chunk_id=f"{did}:history:{rec.section_id}",
                score=float(base.get("score") or 0) + 1.0,
            )
            out.append(base)
    return out
