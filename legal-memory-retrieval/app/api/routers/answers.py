import json
import time

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.api.schemas import AskRequest
from app.api.hits import hit_payload_highlighted
from app.answers.format import format_dms_response
from app.km import ask_answers, ask_history, follow_up
from app.km.answer import ask_the_firm, ask_the_firm_stream
from app.audit import events as audit
from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.observability.metrics import (
    ABSTENTIONS,
    REQUEST_TOTAL,
    RETRIEVAL_LATENCY,
    record_latency_breakdown,
)
from app.observability.tracing import span
from app.resilience.rate_limit import check_rate_limit

router = APIRouter(tags=["answers"])
logger = logging.getLogger(__name__)


@router.post("")
def ask_endpoint(
    body: AskRequest,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    t0 = time.perf_counter()
    scope = body.scope.model_dump() if body.scope else None
    question, scope, previous = _follow_up(body, scope, member_id)
    _remember(body.query, scope, member_id)
    if previous is None and not body.refresh:
        saved = _load_saved(body.query, scope, member_id)
        if saved is not None:
            REQUEST_TOTAL.labels(endpoint="ask").inc()
            return _publish_saved(saved, body, scope, member_id, time.perf_counter() - t0)
    # Refuse only a real search. Dropping a stored answer after the check keeps it
    # when this person is already over the limit.
    _limit(member_id)
    if body.refresh and previous is None:
        _drop_saved(body.query, scope, member_id)
    with span("ask", {"query": body.query[:120], "member_id": member_id or ""}):
        with connect() as conn:
            result = ask_the_firm(conn, question, member_id, scope)
    _mark_follow_up(result, body, previous)
    return _publish(result, body, scope, member_id, time.perf_counter() - t0)


@router.post("/stream")
def ask_stream_endpoint(
    body: AskRequest,
    member_id: str | None = Depends(resolve_member),
) -> StreamingResponse:
    """Server-sent events: ``evidence``, ``key_finding``, ``delta``*, then ``final``.

    ``final.result`` has exactly the shape of ``POST /api/answers``.
    When a stored answer exists and ``refresh`` is false, the stream returns that
    payload without calling the model, and without spending the per-minute limit.
    """
    scope = body.scope.model_dump() if body.scope else None
    question, scope, previous = _follow_up(body, scope, member_id)
    _remember(body.query, scope, member_id)
    saved = _load_saved(body.query, scope, member_id) if previous is None and not body.refresh else None
    if saved is not None:
        REQUEST_TOTAL.labels(endpoint="ask").inc()
    else:
        _limit(member_id)
        if body.refresh and previous is None:
            _drop_saved(body.query, scope, member_id)

    def events():
        t0 = time.perf_counter()
        if saved is not None:
            yield f"data: {json.dumps(_saved_evidence(saved), default=str)}\n\n"
            published = _publish_saved(saved, body, scope, member_id, time.perf_counter() - t0)
            yield f"data: {json.dumps({'type': 'final', 'result': published, 'replaced': False, 'saved': True}, default=str)}\n\n"
            yield "data: [DONE]\n\n"
            return
        try:
            with connect() as conn:
                for ev in ask_the_firm_stream(conn, question, member_id, scope):
                    if ev["type"] == "evidence":
                        hits = ev.pop("hits") or []
                        ev["sources"] = [hit_payload_highlighted(h, body.query, max_chars=380) for h in hits[:8]]
                    elif ev["type"] == "final":
                        _mark_follow_up(ev["result"], body, previous)
                        ev["result"] = _publish(ev["result"], body, scope, member_id, time.perf_counter() - t0)
                    yield f"data: {json.dumps(ev, default=str)}\n\n"
        except Exception as exc:  # the stream must end with a parseable event
            yield f"data: {json.dumps({'type': 'error', 'message': type(exc).__name__})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _follow_up(body: AskRequest, scope: dict | None, member_id: str | None) -> tuple[str, dict | None, dict | None]:
    """The question to retrieve for, the scope to use and the earlier answer (None unless a follow-up)."""
    if not body.follow_up_of:
        return body.query, scope, None
    with connect() as conn:
        previous = follow_up.load_previous(conn, member_id, body.follow_up_of)
    if previous is None:
        raise HTTPException(status_code=404, detail="The answer this question follows is no longer available")
    # A follow-up of a follow-up keeps the whole thread's topic, not just the last question.
    earlier = str(previous.get("retrieval_query") or previous.get("query") or "")
    question = follow_up.standalone_question(earlier, body.query)
    return question, follow_up.inherited_scope(previous, scope), previous


def _mark_follow_up(result: dict, body: AskRequest, previous: dict | None) -> None:
    """Keep the member's own wording on a follow-up and record what it follows."""
    if previous is None:
        return
    result["query"] = body.query
    result["follow_up_of"] = body.follow_up_of
    result["follow_up_query"] = previous.get("query")
    result["retrieval_query"] = follow_up.standalone_question(
        str(previous.get("retrieval_query") or previous.get("query") or ""), body.query,
    )


def _remember(query: str, scope: dict | None, member_id: str | None) -> None:
    """Add the question to the member's recent list; never fails the answer."""
    try:
        with connect() as conn:
            ask_history.record(conn, member_id, query, scope)
    except Exception as exc:
        logger.warning("[ask] could not save question history: %s", type(exc).__name__)


def _load_saved(query: str, scope: dict | None, member_id: str | None) -> dict | None:
    try:
        with connect() as conn:
            saved = ask_answers.load(conn, member_id, query, scope)
            return None if _withheld(saved) or _outdated(saved) else saved
    except Exception as exc:
        logger.warning("[ask] could not load saved answer: %s", type(exc).__name__)
        return None


def _drop_saved(query: str, scope: dict | None, member_id: str | None) -> None:
    try:
        with connect() as conn:
            ask_answers.drop(conn, member_id, query, scope)
    except Exception as exc:
        logger.warning("[ask] could not drop saved answer: %s", type(exc).__name__)


def _saved_evidence(saved: dict) -> dict:
    return {
        "type": "evidence",
        "resolved_scope": saved.get("resolved_scope"),
        "people": saved.get("people"),
        "matter_cards": saved.get("matter_cards"),
        "panel": saved.get("panel"),
        "sources": saved.get("sources") or [],
        "saved": True,
    }


@router.get("/saved/{answer_id}")
def ask_saved_by_id(
    answer_id: str,
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Reopen one Ask answer by id — same idea as loading a chat session."""
    with connect() as conn:
        saved = ask_answers.load_by_id(conn, member_id, answer_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="No saved answer")
    return saved


@router.get("/saved")
def ask_saved_get(
    q: str = Query(..., min_length=1, max_length=2000),
    scope: str | None = Query(None, max_length=200),
    scopeType: str | None = Query(None, pattern="^(matter|client|auto)$"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Return a previously grounded Ask answer when the member still has ACL access."""
    scope_arg = {"type": scopeType or "auto", "value": scope} if scope else None
    with connect() as conn:
        saved = ask_answers.load(conn, member_id, q, scope_arg)
    if saved is None:
        raise HTTPException(status_code=404, detail="No saved answer")
    return saved


@router.get("/history")
def ask_history_list(
    limit: int = Query(30, ge=1, le=100),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Recent Ask answers for this member. ``id`` is the reopen key (``/ask/{id}``)."""
    with connect() as conn:
        items = ask_answers.recent(conn, member_id, limit)
        if not items:
            # Fallback for older question-only history until every ask has a saved row.
            items = ask_history.recent(conn, member_id, limit)
    return {"items": items}


@router.delete("/history/{entry_id}", status_code=204)
def ask_history_delete(entry_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    with connect() as conn:
        removed = ask_answers.drop_by_id(conn, member_id, entry_id)
        if not removed:
            removed = ask_history.remove(conn, member_id, entry_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Question not found")


@router.delete("/history", status_code=204)
def ask_history_clear(member_id: str | None = Depends(resolve_member)) -> None:
    with connect() as conn:
        if member_id:
            conn.execute("DELETE FROM ask_answers WHERE member_id = %s", (member_id,))
            conn.commit()
        ask_history.remove(conn, member_id)


def _limit(member_id: str | None) -> None:
    """Count one search. A replay of a stored answer does not come through here."""
    check_rate_limit(
        f"ask:{member_id or 'anon'}",
        limit=settings.rate_limit_ask_per_minute,
        window_seconds=60.0,
    )
    REQUEST_TOTAL.labels(endpoint="ask").inc()


def _outdated(saved: dict | None) -> bool:
    """Stored before the current answer format: asking again re-runs it (the new answer replaces the row)."""
    from app.km.answer import ANSWER_VERSION

    return bool(saved) and (
        int(saved.get("answer_version") or 0) < ANSWER_VERSION
        or bool(saved.get("deciding_passages_enabled")) != settings.ask_deciding_passages_enabled
        or bool(saved.get("document_navigation_enabled")) != settings.ask_document_navigation_enabled
    )


def _withheld(result: dict | None) -> bool:
    """An answer held back, or only partly shown, because it could not be checked: asking again should check again.

    A stored answer that carries unchecked statements is never replayed either, so one bad run is not repeated
    for as long as the question stays in the person's saved answers.
    """
    if not result:
        return False
    if result.get("reason") in {"verifier_unavailable", "ruling_unverified", "grounding_failed", "source_access_changed"} or result.get("status") == "unverified":
        return True
    # The model's reply could not be used and passages stood in for it: asking again asks the model again.
    if result.get("status") == "fallback":
        return True
    return bool((result.get("grounding") or {}).get("unverified"))


def _store(result: dict, query: str, scope: dict | None, member_id: str | None) -> str | None:
    if _withheld(result):
        return None
    try:
        with connect() as conn:
            return ask_answers.save(conn, member_id, query, scope, result)
    except Exception as exc:
        logger.warning("[ask] could not store answer: %s", type(exc).__name__)
        return None


def _publish(result: dict, body: AskRequest, scope: dict | None, member_id: str | None, elapsed: float,
             *, store: bool = True) -> dict:
    """Metrics, DMS envelope fields and audit for one Ask answer. ``store`` keeps it in Ask the Firm's recent
    questions; a Search turn in a conversation is kept with the conversation instead."""
    RETRIEVAL_LATENCY.labels(endpoint="ask").observe(elapsed)
    latency = result.get("latency_ms", {})
    record_latency_breakdown(
        latency,
        result.get("provider", "unknown"),
        elapsed_ms=elapsed * 1000,
    )
    if result.get("abstained"):
        ABSTENTIONS.labels(reason=result.get("reason", "unknown")).inc()
    hits = result.pop("hits", None) or []
    result["hits"] = [hit_payload_highlighted(h, body.query, max_chars=380) for h in hits]

    # ── DMS portal format: add structured fields ─────────────────────
    try:
        dms = format_dms_response(body.query, result, _cited_first(hits, result.get("citations") or []), latency)
        # The key finding is Ask's own, checked like the body. When the checker removed it, the answer stands alone:
        # the first 300 characters of the body would repeat it, cut mid-sentence and without citations.
        result.setdefault("key_finding", "")
        result["structured_citations"] = dms.get("structured_citations", [])
        result["sources"] = dms.get("sources", [])
        result["matchedMatters"] = _matched_matters(result) or dms.get("matchedMatters", [])
        result["tags"] = dms.get("tags", [])
    except Exception:
        pass  # fail gracefully — DMS fields are additive

    result["service"] = "answers"
    cited = sorted({str(c.get("document_id")) for c in result.get("sources") or [] if c.get("document_id")})
    audit.record("ask", member_id=member_id, object_type="question", detail={
        "prompt": body.query, "scope": scope, "abstained": bool(result.get("abstained")),
        "cited_documents": cited, "provider": result.get("provider"),
    })
    saved_id = _store(result, body.query, scope, member_id) if store else None
    if saved_id:
        result["saved_id"] = saved_id
    return result


def _publish_saved(saved: dict, body: AskRequest, scope: dict | None, member_id: str | None, elapsed: float) -> dict:
    """Return a stored answer without re-grounding or calling the model."""
    RETRIEVAL_LATENCY.labels(endpoint="ask").observe(elapsed)
    result = dict(saved)
    result["hits"] = result.get("hits") or []
    result["service"] = "answers"
    result["saved"] = True
    if result.get("saved_id"):
        result["saved_id"] = result["saved_id"]
    audit.record("ask", member_id=member_id, object_type="question", detail={
        "prompt": body.query, "scope": scope, "abstained": bool(result.get("abstained")),
        "cited_documents": sorted({str(c.get("document_id")) for c in result.get("sources") or [] if c.get("document_id")}),
        "provider": result.get("provider"), "saved": True,
    })
    return result


def _cited_first(hits: list[dict], citations: list[str]) -> list[dict]:
    """Order passages so the documents the answer cites become the sources."""
    rank = {c.upper(): i for i, c in enumerate(citations)}
    return sorted(hits, key=lambda h: rank.get(str(h.get("document_id") or "").upper(), len(rank)))


def _matched_matters(result: dict) -> list[dict]:
    """The KM panel's ranked matters in the DMS portal shape (no invented similarity score)."""
    return [
        {
            "matter_id": m["matter_id"], "matter_code": m["matter_code"], "title": m["title"],
            "client_name": m.get("client_name"), "practice_area": m.get("practice_area"),
            "document_count": m.get("document_count", 0), "relation": m.get("relation"), "why": m.get("why"),
        }
        for m in (result.get("panel") or {}).get("matters") or []
    ]


@router.get("/suggestions")
def ask_suggestions(member_id: str | None = Depends(resolve_member)) -> dict:
    """Question ideas for Ask the Firm, drawn from the caller's own open matters."""
    from app.km.suggestions import starter_questions

    with connect() as conn:
        return {"service": "answers", "suggestions": starter_questions(conn, member_id)}


@router.get("/health")
def answers_health() -> dict:
    return {"service": "answers", "status": "ok"}
