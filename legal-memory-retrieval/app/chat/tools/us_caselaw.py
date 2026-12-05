"""US case law for the Assistant's research tools (plan 38, phase 7.3): CourtListener when the turn's forum is the
United States.

``research_tools`` hands a call here when the forum's legal system is ``us`` and the firm has a CourtListener
token. What leaves the firm is search words that passed the same outbound guard as web search (no client, party,
person or matter name of the turn's matters) and bare citation strings; each is written to ``web_queries`` with
provider ``courtlistener``, and a matter marked "no external research" is never searched for.

Every opinion read is a snapshot (``authority_snapshots``) and joins the turn's sources under its own doc-N label:
the court's opinion under one label, each concurrence and dissent under another, so a quote from a dissent can
never be cited as the holding. Labels (binding, persuasive, not binding) come from the ``us:`` rules, never from the
model. Requests per answer are capped (``courtlistener_calls_per_turn``).
"""
from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.chat.spotlight import spotlight
from app.chat.tools.document_tools import DocEntry, DocIndex, DocStore
from app.config import settings
from app.research import courtlistener_provider as cl
from app.research.legal_systems import Forum

READ_BUDGET_CHARS = 14_000
# A reporter citation of a US court: "347 U.S. 483", "920 F.3d 1", "123 F. Supp. 3d 45", "248 N.Y. 339".
US_CITATION = re.compile(
    r"\b\d{1,4}\s+(?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|F\.(?:\s?(?:2d|3d|4th))?|F\.\s?Supp\.(?:\s?(?:2d|3d))?|"
    r"F\.\s?App'x|[A-Z][A-Za-z.]{0,12}\s?(?:2d|3d)?)\s+\d{1,5}\b")


@dataclass
class _Turn:
    legal_system: str | None = None
    court: str | None = None
    scope_ids: list[str] = field(default_factory=list)
    budget: cl.Budget = field(default_factory=cl.Budget)
    clusters: dict[str, int] = field(default_factory=dict)   # doc-N label -> CourtListener cluster id
    courts: dict[int, str] = field(default_factory=dict)     # cluster id -> court id already known (saves a request)
    touched: float = field(default_factory=time.monotonic)


_turns: dict[str, _Turn] = {}
_lock = threading.Lock()


def _turn(nonce: str) -> _Turn:
    with _lock:
        now = time.monotonic()
        for k in [k for k, v in _turns.items() if now - v.touched > 3600]:
            del _turns[k]
        t = _turns.setdefault(nonce, _Turn())
        t.touched = now
        return t


def set_turn_forum(nonce: str, forum: dict[str, Any] | None) -> None:
    """The turn plan's forum (legal system, court, matters), so the research tools weigh authorities for it even when
    the conversation is not limited to one matter."""
    if not forum:
        return
    t = _turn(nonce)
    t.legal_system = (forum.get("legal_system") or None)
    t.court = forum.get("court") or None
    t.scope_ids = list(forum.get("scope_ids") or [])


def turn_forum(nonce: str) -> tuple[str | None, str | None]:
    t = _turns.get(nonce)
    return (t.legal_system, t.court) if t else (None, None)


def available() -> bool:
    return bool(settings.courtlistener_api_key)


def handles(forum: Forum) -> bool:
    return forum.legal_system == "us" and available()


# ── what leaves the firm ─────────────────────────────────────────────────────

def _audit(conn, member_id, matter_id, text, outcome, *, names=0, results=None) -> None:
    conn.execute("""INSERT INTO web_queries (query_id, member_id, matter_id, query_text, outcome, refused_terms,
                                             provider, result_count)
                    VALUES (%s, %s, %s, %s, %s, %s, 'courtlistener', %s)""",
                 (f"WQ-{uuid.uuid4().hex[:12]}", member_id, matter_id, text, outcome, names, results))
    conn.commit()


def _ids(t: _Turn, matter: dict | None) -> list[str]:
    mid = (matter or {}).get("matter_id")
    return list(dict.fromkeys([*t.scope_ids, *([mid] if mid else [])]))


def _refusal(conn, member_id, matter: dict | None, ids: list[str]) -> dict | None:
    from app.research.web import policy

    if policy.opted_out(conn, ids):
        _audit(conn, member_id, (matter or {}).get("matter_id"), "[not sent: matter opted out]", "refused_policy")
        return {"error": "This matter is marked 'no external research': CourtListener is not searched for it. "
                         "Say that US authorities were not searched."}
    return None


def _error(exc: cl.CourtListenerError) -> dict:
    return {"error": f"US case law could not be searched just now: {exc.detail}. Say so; do not cite US decisions "
                     "from memory."}


# ── doc-N labels for opinions ────────────────────────────────────────────────

def _slug(doc_index: DocIndex, document_id: str, name: str) -> str:
    for slug, entry in doc_index.items():
        if entry.document_id == document_id:
            return slug
    n = 1 + max((int(k.split("-")[1]) for k in doc_index if k.split("-")[-1].isdigit()), default=-1)
    slug = f"doc-{n}"
    doc_index[slug] = DocEntry(slug, document_id, name)
    return slug


def _cluster_of(t: _Turn, doc_index: DocIndex, ref: str) -> int | None:
    """A doc-N label from a US search or read, or "courtlistener:<id>"."""
    if ref in t.clusters:
        return t.clusters[ref]
    entry = doc_index.get(ref)
    target = entry.document_id if entry else ref
    m = re.fullmatch(r"courtlistener:(\d{1,10})", target.strip())
    return int(m.group(1)) if m else None


# ── the tools ────────────────────────────────────────────────────────────────

def search(arguments: dict[str, Any], doc_index: DocIndex, conn, member_id: str | None, matter: dict | None,
           nonce: str, forum: Forum) -> tuple[dict, list]:
    from app.research.web import guard

    t = _turn(nonce)
    ids = _ids(t, matter)
    refused = _refusal(conn, member_id, matter, ids)
    if refused:
        return refused, []
    raw = " ".join(str(arguments.get("query") or "").split())
    checked = guard.check(raw, guard.sensitive_terms(conn, member_id, ids))
    if not checked.sendable:
        _audit(conn, member_id, (matter or {}).get("matter_id"),
               "[not sent: names a confidential party or matter]" if checked.names_found else "[not sent: empty]",
               "refused_confidential", names=checked.names_found)
        return {"error": ("Not searched: the query names a client, party, person or matter of this matter, which never "
                          "leaves the firm. Search for the legal issue in general terms.") if checked.names_found
                else "Search query is empty."}, []
    try:
        hits = cl.search(checked.query, forum=forum, budget=t.budget, limit=max(1, min(int(arguments.get("limit") or 6), 12)))
    except cl.CourtListenerError as exc:
        _audit(conn, member_id, (matter or {}).get("matter_id"), checked.query, "failed")
        return _error(exc), []
    _audit(conn, member_id, (matter or {}).get("matter_id"), checked.query, "sent", results=len(hits))
    results = []
    for a in hits:
        slug = _slug(doc_index, a["authority_id"], a["citation"]["primary"])
        t.clusters[slug] = int(a["cluster_id"])
        if a["court"].get("id"):
            t.courts[int(a["cluster_id"])] = a["court"]["id"]
        results.append({"doc_id": slug, "citation": a["citation"]["primary"], "court": a["court"].get("name") or a["court"].get("id"),
                        "date": a.get("decision_date"), "binding": a.get("label"),
                        "opinions": [{"role": o.get("role"), "snippet": spotlight(o.get("snippet") or "", nonce)}
                                     for o in a.get("opinions") or []][:3]})
    return {"query_sent": checked.query, "count": len(results), "results": results,
            "coverage": ("US federal and state decisions from CourtListener (Free Law Project), weighed for the forum"
                         + (f" ({forum.court})" if forum.court else "") + ". No citator: say that later treatment "
                         "was not checked."),
            "next": "Read each decision you rely on with read_authority before citing it."}, \
        [{"type": "authority_results", "query": checked.query, "count": len(results), "provider": "courtlistener",
          "citations": [r["citation"] for r in results[:8]]}]


def read(arguments: dict[str, Any], doc_index: DocIndex, doc_store: DocStore, conn, member_id: str | None,
         matter: dict | None, nonce: str, forum: Forum) -> tuple[dict, list] | None:
    """Read a US decision; None when ``authority`` is not one (the caller tries the firm's collection)."""
    ref = str(arguments.get("authority") or arguments.get("doc_id") or "").strip()
    t = _turn(nonce)
    cluster = _cluster_of(t, doc_index, ref)
    if cluster is None and US_CITATION.search(ref):
        refused = _refusal(conn, member_id, matter, _ids(t, matter))
        if refused:
            return refused, []
        try:
            res = cl.resolve_citations(" ".join(m.group(0) for m in US_CITATION.finditer(ref)), forum=forum, budget=t.budget)
        except cl.CourtListenerError as exc:
            return _error(exc), []
        hit = next((r for r in res if r["status"] == "resolved"), None)
        if not hit:
            return {"error": f"{ref} did not resolve to one US decision; do not cite it.",
                    "results": [{k: r[k] for k in ("citation", "status")} for r in res]}, []
        cluster = int(hit["authority"]["cluster_id"])
        if hit["authority"]["court"].get("id"):
            t.courts[cluster] = hit["authority"]["court"]["id"]
    if cluster is None:
        return None
    refused = _refusal(conn, member_id, matter, _ids(t, matter))
    if refused:
        return refused, []
    try:
        a = cl.read(conn, cluster, forum=forum, budget=t.budget, court_id=t.courts.get(cluster))
    except cl.CourtListenerError as exc:
        return _error(exc), []
    _audit(conn, member_id, (matter or {}).get("matter_id"), f"[read decision {cluster}]", "sent", results=len(a["opinions"]))
    main_slug = _slug(doc_index, a["authority_id"], a["citation"]["primary"])
    opinions, events, used = [], [], 0
    for op in a["opinions"]:
        who = f" ({op['author']})" if op.get("author") else ""
        if op["role"] == "majority" and doc_index[main_slug].text == "":
            slug = main_slug
        else:
            slug = _slug(doc_index, op["snapshot_id"], f"{a['citation']['primary']} — {op['role']}{who}")
        t.clusters[slug] = cluster
        entry = doc_index[slug]
        entry.document_id = op["snapshot_id"]          # the citation panel opens the opinion as read
        entry.text = op["text"]
        doc_store[slug] = op["text"]                    # quote checks run against exactly this text
        room = max(0, READ_BUDGET_CHARS - used)
        shown = op["text"][:room]
        used += len(shown)
        opinions.append({"doc_id": slug, "role": op["role"], "author": op.get("author"), "binding": op["label"],
                         "chars": op["chars"], "truncated": len(shown) < op["chars"],
                         "text": spotlight(shown, nonce) if shown else ""})
        events.append({"type": "authority_read", "doc_id": slug, "citation": f"{a['citation']['primary']} ({op['role']})",
                       "filename": entry.filename, "provider": "courtlistener"})
    out = {"citation": a["citation"]["primary"], "court": a["court"].get("name") or a["court"].get("id"),
           "date": a.get("decision_date"), "binding": a.get("label"), "opinions": opinions, "source": a.get("source"),
           "cite_as": ("Cite the court's opinion by its doc_id with a verbatim quote (page 1). A concurrence or dissent "
                       "has its own doc_id: never present its words as the holding.")}
    if not any(o["role"] == "majority" for o in a["opinions"]):
        out["warning"] = "No opinion of the court was found in this decision's text; do not state a holding from it."
    return out, events


def resolve(text: str, conn, member_id: str | None, matter: dict | None, nonce: str, forum: Forum,
            doc_index: DocIndex) -> list[dict[str, Any]] | dict:
    """US reporter citations in ``text`` checked against CourtListener (only the citation strings are sent)."""
    found = [m.group(0) for m in US_CITATION.finditer(text or "")]
    if not found:
        return []
    t = _turn(nonce)
    refused = _refusal(conn, member_id, matter, _ids(t, matter))
    if refused:
        return refused
    sent = "; ".join(dict.fromkeys(found))
    try:
        res = cl.resolve_citations(sent, forum=forum, budget=t.budget)
    except cl.CourtListenerError as exc:
        return _error(exc)
    _audit(conn, member_id, (matter or {}).get("matter_id"), sent, "sent", results=len(res))
    rows = []
    for r in res:
        row = {"citation": r["citation"], "resolution": r["status"], "source": "CourtListener"}
        if r["authority"]:
            a = r["authority"]
            slug = _slug(doc_index, a["authority_id"], a["citation"]["primary"])
            t.clusters[slug] = int(a["cluster_id"])
            if a["court"].get("id"):
                t.courts[int(a["cluster_id"])] = a["court"]["id"]
            row["matches"] = [{"doc_id": slug,
                               "citation": a["citation"]["primary"], "binding": a.get("label")}]
        if r["candidates"]:
            row["reason"] = "Several decisions share this citation; name the case to pick one."
            row["candidates"] = [c["citation"]["primary"] for c in r["candidates"][:5]]
        if r.get("message"):
            row["reason"] = r["message"]
        rows.append(row)
    return rows
