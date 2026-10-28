"""Agent errors as Problem Details for HTTP APIs, RFC 9457 (plan 35 C1; design in docs/designs/agent-standards.md).

precentis.agent/1 answers ``{"detail": {"code", "message", "field"?, "retry_after"?}}``, and that body does not change.
A client that sends ``Accept: application/problem+json`` gets the same refusal as a problem document instead:

    {"type": "https://<server>/api/agent/problems#rate_limited", "title": "Too many requests", "status": 429,
     "detail": "<the message a person reads>", "instance": "urn:precentis:request:<request id>", "code": "rate_limited",
     "retry_after": 3600}

``type`` is absolute (RFC 9457 §3.1.1 advises against relative ones) and fetching it gives the list of codes;
``instance`` names this one occurrence by the request id that is also in the logs and the ``X-Request-ID`` header.
``code``, ``field`` and ``retry_after`` are extension members (§3.2). Implemented from the RFC's public text.
"""
from __future__ import annotations

from typing import Any

MEDIA_TYPE = "application/problem+json"
TYPE_PATH = "/api/agent/problems#"

# code -> (usual HTTP status, title). A title is the same for every occurrence of the code (RFC 9457 §3.1.3).
CODES: dict[str, tuple[int, str]] = {
    "unauthenticated": (401, "Sign-in or a key is required"),
    "forbidden": (403, "Not allowed"),
    "not_found": (404, "Not found"),
    "not_an_agent_key": (403, "Not an agent's key"),
    "owner_login": (503, "Agent routes are off on this server"),
    "agent_suspended": (403, "The agent is suspended"),
    "agent_retired": (403, "The agent is retired"),
    "agent_not_found": (404, "No such agent"),
    "kind_unknown": (422, "Unknown kind of proposal"),
    "kind_not_allowed": (403, "This agent may not propose that kind"),
    "matter_not_found": (404, "Matter not found"),
    "agent_not_allowed_on_matter": (409, "Agents are not allowed on this matter"),
    "matter_read_only": (403, "The matter is read-only for this person"),
    "matter_closed": (409, "The matter is closed"),
    "payload_invalid": (422, "The request is not valid"),
    "grounding_required": (422, "Sources are required"),
    "grounding_unresolvable": (422, "A cited source could not be found"),
    "grounding_unreadable": (409, "A cited source cannot be opened by the reviewer"),
    "idempotency_conflict": (409, "Idempotency key reused for a different request"),
    "idempotency_key_reused": (422, "Idempotency-Key header reused for a different request"),
    "idempotency_mismatch": (422, "Idempotency key in the header and the body differ"),
    "rate_limited": (429, "Too many requests"),
    "daily_cap": (429, "The agent's daily limit is reached"),
    "usage_unavailable": (503, "Usage could not be recorded"),
    "proposal_not_found": (404, "No such proposal"),
    "not_pending": (409, "The proposal is no longer waiting"),
    "expired": (409, "The proposal expired"),
    "stale_version": (409, "Changed since it was loaded"),
    "key_not_allowed": (403, "A person decides, not a key"),
    "key_revoked": (409, "The agent's key was revoked"),
    "not_a_reviewer": (403, "Not someone who may decide this proposal"),
    "not_allowed": (403, "Not allowed"),
    "attest_required": (422, "Confirmation of review is required"),
    "reason_required": (422, "A reason is required"),
    "proposer_lost_access": (409, "The person the agent acts for lost access"),
    "second_approval_needed": (403, "A second, different lawyer must approve"),
    "second_approval_unchanged": (422, "The second approval is of the first lawyer's version"),
    "apply_failed": (422, "The change could not be made"),
    "apply_interrupted": (409, "Making the change was interrupted"),
    "bulk_kind_not_allowed": (422, "Not approvable in bulk"),
    "name_taken": (409, "That name is taken"),
    "tool_unknown": (404, "No such tool"),
}
_BY_STATUS = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 422: "payload_invalid", 429: "rate_limited", 503: "owner_login"}


def wants_problem(accept: str | None) -> bool:
    """Whether the Accept header prefers ``application/problem+json`` to plain JSON. ``*/*`` alone does not."""
    if not accept:
        return False
    q_problem, q_json = 0.0, 0.0
    for part in accept.split(","):
        bits = [b.strip() for b in part.split(";")]
        media = bits[0].lower()
        q = 1.0
        for b in bits[1:]:
            if b.lower().startswith("q="):
                try:
                    q = max(0.0, min(1.0, float(b[2:])))
                except ValueError:
                    q = 0.0
        if media == MEDIA_TYPE:
            q_problem = max(q_problem, q)
        elif media == "application/json":
            q_json = max(q_json, q)
    return q_problem > 0 and q_problem >= q_json


def type_base() -> str:
    from app.config import settings

    return settings.public_base_url.rstrip("/") + TYPE_PATH


def instance() -> str:
    from app.observability.request_id import current_request_id

    rid = current_request_id()
    return f"urn:precentis:request:{rid}" if rid else "urn:precentis:request:unknown"


def document(status: int, detail: Any) -> dict[str, Any]:
    """A problem document for an error raised with ``detail`` (our ``{code, message, ...}`` or a plain string)."""
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        code = detail["code"]
        message = str(detail.get("message") or "")
        extra = {k: detail[k] for k in ("field", "retry_after") if detail.get(k) is not None}
    else:
        code = _BY_STATUS.get(status, "error")
        message = detail if isinstance(detail, str) else ""
        extra = {}
    if code.startswith("agent_") and code not in CODES:          # agent_<status> from the runtime
        title = "The agent is not active"
    else:
        title = CODES.get(code, (status, "Error"))[1]
    return {"type": type_base() + code, "title": title, "status": status, "detail": message, "instance": instance(), "code": code, **extra}


def catalogue() -> dict[str, Any]:
    base = type_base()
    return {"media_type": MEDIA_TYPE, "type_base": base,
            "problems": [{"code": c, "status": s, "title": t, "type": base + c} for c, (s, t) in sorted(CODES.items())]}


def idempotency_header(raw: str | None) -> str | None:
    """The key in an ``Idempotency-Key`` header (draft-ietf-httpapi-idempotency-key-header): a Structured Field
    sf-string (RFC 8941 §3.3.3, ``"…"`` with ``\\"`` and ``\\\\`` escapes). A bare token is accepted as leniency. None when
    absent or empty; ValueError when malformed."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    if text.startswith('"'):
        out, i = [], 1
        while i < len(text):
            ch = text[i]
            if ch == "\\":
                if i + 1 >= len(text) or text[i + 1] not in ('"', "\\"):
                    raise ValueError("bad escape")
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                if text[i + 1:].strip():
                    raise ValueError("text after the closing quote")
                break
            out.append(ch)
            i += 1
        else:
            raise ValueError("no closing quote")
        value = "".join(out)
    else:
        value = text
    if not value or len(value) > 200 or any(not (0x20 <= ord(c) <= 0x7E) for c in value):
        raise ValueError("1 to 200 visible ASCII characters")
    return value
