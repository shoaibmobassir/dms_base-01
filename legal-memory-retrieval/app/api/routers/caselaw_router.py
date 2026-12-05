"""
Case Law & Citation Verification API Router: Extraction, authority checks, and CourtListener lookups.
Clean-room independent implementation.
"""

from typing import List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

from app.caselaw.citation_parser import get_citation_parser
from app.caselaw.courtlistener_client import get_courtlistener_client

router = APIRouter(tags=["Case Law & Citations"])


class ExtractCitationsRequest(BaseModel):
    text: str


class VerifyCitationRequest(BaseModel):
    citation: str


@router.get("/health")
async def health():
    return {"status": "ok", "service": "caselaw_citations"}


@router.post("/extract-citations")
async def extract_citations_from_text(req: ExtractCitationsRequest):
    """Extracts all legal case law and statutory citations from raw text or brief."""
    parser = get_citation_parser()
    citations = parser.extract_citations(req.text)
    return [
        {
            "raw": c.raw_citation,
            "normalized": c.normalized_citation,
            "reporter": c.reporter,
            "volume": c.volume,
            "page": c.page,
            "type": c.citation_type,
        }
        for c in citations
    ]


@router.post("/verify")
async def verify_citation(req: VerifyCitationRequest):
    """Looks a citation up on CourtListener.

    ``verified`` is true only when CourtListener resolved it. Treatment status is
    always ``unknown`` (no citator data); a failed lookup is reported, never verified.
    """
    client = get_courtlistener_client()
    opinion = await client.verify_citation(req.citation)
    return {
        "citation": opinion.citation,
        "verified": opinion.verified,
        "resolution": opinion.resolution,
        "case_name": opinion.case_name,
        "court": opinion.court,
        "date_filed": opinion.date_filed,
        "precedential_status": opinion.precedential_status,
        "status": opinion.status,
        "reason": opinion.reason,
        "summary": opinion.summary,
        "courtlistener_url": opinion.courtlistener_url,
    }


# ── US case law as a research provider (plan 38 R7.3) ────────────────────────
# Labelled for the forum by the lawyer-reviewed US rules; opinions kept as fetched so quotations stay checkable.

from fastapi import Depends, HTTPException, Query  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402
from pydantic import Field  # noqa: E402

from app.auth.deps import resolve_member  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.research import courtlistener_provider as cl  # noqa: E402
from app.research.legal_systems import Forum  # noqa: E402


def _cl(fn, *args, **kwargs):
    try:
        return jsonable_encoder(fn(*args, **kwargs))
    except cl.CourtListenerError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def _forum(court: str | None) -> Forum:
    return Forum(legal_system="us", court=court)


class ResolveIn(BaseModel):
    text: str = Field(min_length=3, max_length=64_000)
    forum_court: Optional[str] = Field(default=None, max_length=120)


class QuoteIn(BaseModel):
    quote: str = Field(min_length=12, max_length=4000)
    forum_court: Optional[str] = Field(default=None, max_length=120)


@router.get("/us/capabilities")
def us_capabilities() -> dict:
    return cl.capabilities()


@router.get("/us/search")
def us_search(q: str = Query(min_length=2, max_length=500), forum_court: Optional[str] = Query(default=None, max_length=120),
              court: Optional[str] = Query(default=None, max_length=40), member_id: Optional[str] = Depends(resolve_member)) -> dict:
    """Opinions matching the words, each with its binding force for the forum (a court id or name, e.g. "N.D. Cal.")."""
    return {"items": _cl(cl.search, q, forum=_forum(forum_court), court=court)}


@router.post("/us/resolve")
def us_resolve(body: ResolveIn, member_id: Optional[str] = Depends(resolve_member)) -> dict:
    """Every reporter citation in the text: resolved, ambiguous (never guessed), not found or invalid."""
    return {"items": _cl(cl.resolve_citations, body.text, forum=_forum(body.forum_court))}


@router.get("/us/decisions/{cluster_id}")
def us_decision(cluster_id: int, forum_court: Optional[str] = Query(default=None, max_length=120),
                member_id: Optional[str] = Depends(resolve_member)) -> dict:
    """A decision with each opinion (majority, concurrences, dissents), labelled and kept as fetched."""
    with connect() as conn:
        return _cl(cl.read, conn, cluster_id, forum=_forum(forum_court))


@router.post("/us/decisions/{cluster_id}/verify-quote")
def us_verify_quote(cluster_id: int, body: QuoteIn, member_id: Optional[str] = Depends(resolve_member)) -> dict:
    """Whether the words are in an opinion of the decision as read, and whose words they are."""
    with connect() as conn:
        return _cl(cl.verify_quote, conn, cl.authority_id(cluster_id), body.quote, forum=_forum(body.forum_court))


@router.get("/us/snapshots/{snapshot_id}")
def us_snapshot(snapshot_id: str, member_id: Optional[str] = Depends(resolve_member)) -> dict:
    """An opinion as the Assistant read it (for the citation panel): its text, whose opinion it is, and the live page."""
    with connect() as conn:
        row = conn.execute("""SELECT snapshot_id, authority_id, part, text, sha256, meta, fetched_at FROM authority_snapshots
                              WHERE snapshot_id = %s AND provider = %s""", (snapshot_id, cl.PROVIDER)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    meta = row["meta"] or {}
    role = meta.get("role") or "majority"
    who = {"majority": "Opinion of the court", "concurrence": "Concurring opinion", "dissent": "Dissenting opinion",
           "plurality": "Plurality opinion"}.get(role, role.title())
    return {"document_id": row["snapshot_id"], "snapshot_id": row["snapshot_id"], "title": meta.get("citation") or meta.get("case_name") or "",
            "text": row["text"], "role": role, "author": meta.get("author"), "court_id": meta.get("court_id"),
            "content_sha256": row["sha256"], "fetched_at": row["fetched_at"], "final_url": meta.get("page_url"),
            "publisher": "CourtListener (Free Law Project)", "official": False,
            "label": who + (f" — {meta['author']}" if meta.get("author") else "")}
