"""First-round ablation for Ask the Firm. Used only by the decision benchmark."""
from __future__ import annotations

import re

from app.km.passages import _FROM, _SELECT, _public
from app.km.scope import ACL_SQL, DOC_SQL, _fetch

SPELLINGS = {
    r"\bforce[ -]+(?:majuere|majure|majuer[e]?|majeur)\b": "force majeure",
    r"\bliqudated damages\b": "liquidated damages",
}
INTENT = re.compile(
    r"\bheld\b(?!\s+(?:on|at|a|the|in)\b)|\b(?:judg(?:e)?ment|ruling|outcome|dismissed|upheld)\b|"
    r"\b(?:court|tribunal|arbitrator)\b.{0,65}\b(?:rule[ds]?|hold[s]?|find[s]?|decid\w*|conclud\w*)\b", re.I
)
FILLER = re.compile(
    r"\b(?:held|hold|holds|rule[ds]?|ruling|finds?|found|decid\w*|conclud\w*|judg(?:e)?ment|outcome|"
    r"court|tribunal|arbitrator|case|cases|constitut\w*|qualif\w*|event|dismissed|upheld|"
    r"following|whether|where|when|how|show|give|list)\b|['’]s\b", re.I
)
SOURCE_RE = r"(^|[ -])(judg(e)?ment|award|order|decision|ruling)$"
FINDINGS_Q = "hold | held | conclude | rule | find | found | dismiss | grant | determine | (we <-> consider)"
NOISE_TYPE_RE = r"\m(draft|proposed|summary|note|memo|claim|submissions|letter|email)\M"

def normalize(question):
    for pattern, replacement in SPELLINGS.items():
        question = re.sub(pattern, replacement, question, flags=re.I)
    return question

def lookup(conn, q, member_id, *, matter_ids=None, authority=False):
    if not INTENT.search(q) or len(q) > 500:
        return []
    topic = FILLER.sub(" ", q)
    if not topic.strip():
        return []
    params = {"member_id": member_id, "topic": topic, "matters": matter_ids, "source": SOURCE_RE,
              "findings": FINDINGS_Q, "noise": NOISE_TYPE_RE}
    scoped = "AND c.matter_id = ANY(%(matters)s)" if matter_ids is not None else ""
    priority = """CASE WHEN lower(d.document_type) ~ %(source)s AND lower(d.document_type) !~ %(noise)s
                       AND c.tsv @@ to_tsquery('english', %(findings)s) THEN 2
                       WHEN lower(d.document_type) ~ %(source)s AND lower(d.document_type) !~ %(noise)s THEN 1
                       ELSE 0 END""" if authority else "0"
    rows = _fetch(conn, f"""
        WITH q AS (SELECT plainto_tsquery('english', %(topic)s) AS topic)
        SELECT {_SELECT}, {priority} AS priority, ts_rank_cd(c.tsv, q.topic, 32) AS score
        {_FROM} CROSS JOIN q
        WHERE {ACL_SQL} AND {DOC_SQL} AND d.archived_at IS NULL {scoped}
          AND c.tsv @@ q.topic
        ORDER BY priority DESC, score DESC, c.chunk_id
        LIMIT 24
    """, params)
    out = []
    seen = set()
    for row in rows:
        if row["document_id"] not in seen:
            seen.add(row["document_id"])
            out.append(_public(row))
    return out

def combine(probe, hybrid):
    priority = probe[:5]
    seen = {r["chunk_id"] for r in priority}
    return (priority + [r for r in hybrid if r["chunk_id"] not in seen])[:12]
