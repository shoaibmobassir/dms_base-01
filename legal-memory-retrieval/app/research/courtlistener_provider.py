"""US case law from CourtListener, as a research provider beside the local authority corpus (plan 38, R7.3).

What it adds over a citation check:

* **Binding force.** Every decision is labelled for the forum — Supreme Court, the forum's own circuit, another
  circuit, a district court, a state's court of last resort — by the lawyer-reviewed ``us:`` rules in
  ``legal_systems.yaml``. A dissent is never labelled as the court's holding; a concurrence or plurality says so.
* **Checkable quotations.** Each opinion read is kept as fetched (``authority_snapshots``, with its hash), so a
  quotation is checked against exactly what was read, today or later.
* **Bounded.** Every request goes through the outbound guard (public address, timeout, size cap), carries the
  firm's API token, and counts against a per-turn budget; CourtListener's rate limit is reported, not retried.

Nothing the firm holds is sent: only the search words or the citation text the lawyer asked about.
CourtListener publishes no treatment (citator) data, so treatment stays ``unknown``.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from app.config import settings
from app.integrations import outbound
from app.research.legal_systems import Forum, label_for
from app.research.ocr_match import locate_ocr

PROVIDER = "courtlistener"
BASE = "https://www.courtlistener.com/api/rest/v4"
SITE = "https://www.courtlistener.com"
MAX_OPINIONS = 6
COMBINED = "010combined"
MAX_BYTES = 4_000_000
_ROLE = {"040dissent": "dissent", "030concurrence": "concurrence", "035concurrenceinpart": "concurrence",
         "025plurality": "plurality"}


class CourtListenerError(Exception):
    def __init__(self, detail: str, *, status: int = 502, retry_after: int | None = None):
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.retry_after = retry_after          # seconds CourtListener asked us to wait (its rate limit)


@dataclass
class Budget:
    """Requests one Assistant turn may make to CourtListener."""
    limit: int = 0
    used: int = 0

    def __post_init__(self) -> None:
        self.limit = self.limit or settings.courtlistener_calls_per_turn

    def spend(self) -> None:
        if self.used >= self.limit:
            raise CourtListenerError(f"This answer has used its {self.limit} case-law lookups; ask a narrower question", status=429)
        self.used += 1


def capabilities() -> dict[str, Any]:
    return {"provider": PROVIDER, "legal_systems": ["us"], "kinds": ["case"], "citator": False,
            "configured": bool(settings.courtlistener_api_key), "egress": "search words and citations only",
            "pinpoints": "opinion text as fetched (snapshotted)"}


# ── HTTP ─────────────────────────────────────────────────────────────────────

def _request(method: str, path_or_url: str, budget: Budget, *, params: dict | None = None, form: dict | None = None) -> Any:
    try:
        return _request_once(method, path_or_url, budget, params=params, form=form)
    except CourtListenerError as exc:
        # A new account is limited to a few requests a minute: a short wait is waited out once (it does not count
        # against the answer's budget twice); a long one is reported.
        if exc.status != 429 or exc.retry_after is None or exc.retry_after > settings.courtlistener_max_wait_seconds:
            raise
        time.sleep(exc.retry_after + 0.5)
        budget.used = max(0, budget.used - 1)
        return _request_once(method, path_or_url, budget, params=params, form=form)


def _request_once(method: str, path_or_url: str, budget: Budget, *, params: dict | None = None, form: dict | None = None) -> Any:
    if not settings.courtlistener_api_key:
        raise CourtListenerError("US case law is not set up for this firm (no CourtListener token)", status=503)
    budget.spend()
    url = path_or_url if path_or_url.startswith("http") else f"{BASE}{path_or_url}"
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    headers = {"Authorization": f"Token {settings.courtlistener_api_key}", "Accept": "application/json",
               "User-Agent": "Precentis-Research/1"}
    body = None
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode()
    try:
        reply = outbound.request(method, url, headers=headers, body=body, timeout=20, max_bytes=MAX_BYTES)
    except outbound.OutboundRefused as exc:
        raise CourtListenerError(exc.detail) from exc
    except OSError as exc:
        raise CourtListenerError(f"CourtListener could not be reached: {exc}") from exc
    if reply.status == 429:
        wait = str(reply.headers.get("retry-after") or reply.headers.get("Retry-After") or "")
        raise CourtListenerError("CourtListener's rate limit was reached; try again in a minute", status=429,
                                 retry_after=int(wait) if wait.isdigit() else None)
    if reply.status in (401, 403):
        raise CourtListenerError("CourtListener refused the firm's token", status=502)
    if reply.status >= 400 and not (path_or_url.startswith("/citation-lookup") and reply.status in (300, 400, 404)):
        raise CourtListenerError(f"CourtListener answered {reply.status}")
    try:
        return json.loads(reply.body.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise CourtListenerError("CourtListener's answer was not understood") from exc


# ── normalising ──────────────────────────────────────────────────────────────

def authority_id(cluster_id: int | str) -> str:
    return f"{PROVIDER}:{cluster_id}"


def role_of(opinion_type: str | None) -> str:
    return _ROLE.get(opinion_type or "", "majority")


def _citations(raw: Any) -> list[str]:
    out = []
    for c in raw or []:
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, dict) and c.get("volume") and c.get("reporter") and c.get("page"):
            out.append(f"{c['volume']} {c['reporter']} {c['page']}")
    return out


def normalize(*, cluster_id: Any, case_name: str | None, court_id: str | None, court_name: str | None,
              date_filed: str | None, citations: list[str], url: str | None, status: str | None = None) -> dict[str, Any]:
    year = (date_filed or "")[:4]
    primary = f"{case_name}, {citations[0]}" + (f" ({year})" if year else "") if citations and case_name else (case_name or "")
    return {
        "authority_id": authority_id(cluster_id), "provider": PROVIDER, "cluster_id": cluster_id, "legal_system": "us",
        "kind": "case", "case_name": case_name, "title": case_name, "decision_date": date_filed,
        "court": {"id": court_id, "name": court_name}, "citation": {"primary": primary, "all": citations},
        "precedential_status": status, "url": f"{SITE}{url}" if url and url.startswith("/") else url,
        "treatment": {"signal": "unknown", "source": "none"},
        "license": {"llm_use": True, "store_text": True, "display": "full"},
    }


def from_search_hit(hit: dict) -> dict[str, Any]:
    a = normalize(cluster_id=hit.get("cluster_id"), case_name=hit.get("caseName"), court_id=hit.get("court_id"),
                  court_name=hit.get("court"), date_filed=hit.get("dateFiled"), citations=_citations(hit.get("citation")),
                  url=hit.get("absolute_url"), status=hit.get("status"))
    a["opinions"] = [{"opinion_id": o.get("id"), "role": role_of(o.get("type")), "snippet": html.unescape(re.sub(r"<[^>]+>", "", o.get("snippet") or ""))[:400]}
                     for o in hit.get("opinions") or [] if isinstance(o, dict)]
    return a


def label(authority: dict[str, Any], forum: Forum | None, role: str | None = None) -> dict[str, Any]:
    return label_for(authority, forum, {"role": role} if role else None).to_dict()


# ── what the Assistant calls ─────────────────────────────────────────────────

def search(query: str, *, forum: Forum | None = None, court: str | None = None, limit: int = 10,
           budget: Budget | None = None) -> list[dict[str, Any]]:
    """Opinions matching ``query`` (CourtListener's search), each labelled for the forum."""
    budget = budget or Budget()
    params = {"q": query, "type": "o", "order_by": "score desc"}
    if court:
        params["court"] = court
    data = _request("GET", "/search/", budget, params=params)
    out = []
    for hit in (data.get("results") or [])[: max(1, min(limit, 20))]:
        a = from_search_hit(hit)
        a["label"] = label(a, forum)
        out.append(a)
    return out


def _normal_args(c: dict) -> dict[str, Any]:
    return {"cluster_id": c.get("id"), "case_name": c.get("case_name"), "court_id": c.get("court_id"), "court_name": None,
            "date_filed": c.get("date_filed"), "citations": _citations(c.get("citations")), "url": c.get("absolute_url"),
            "status": c.get("precedential_status")}


def _same_case(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _docket_court(cluster: dict, budget: Budget) -> str | None:
    ref = cluster.get("docket") or (f"/dockets/{int(cluster['docket_id'])}/" if str(cluster.get("docket_id") or "").isdigit() else None)
    if not ref or budget.used >= budget.limit:
        return None
    return (_request("GET", str(ref), budget, params={"fields": "court_id"}) or {}).get("court_id")


def resolve_citations(text: str, *, forum: Forum | None = None, budget: Budget | None = None) -> list[dict[str, Any]]:
    """Every reporter citation in ``text`` with what it resolves to: resolved, ambiguous (several decisions),
    not_found, or invalid (not a citation CourtListener knows). Never guesses between candidates."""
    budget = budget or Budget()
    data = _request("POST", "/citation-lookup/", budget, form={"text": text[:64_000]})
    out = []
    for item in data if isinstance(data, list) else []:
        code = item.get("status")
        clusters = item.get("clusters") or []
        clusters = [c for c in clusters if isinstance(c, dict)]
        found = [normalize(**_normal_args(c)) for c in clusters]
        status = {200: "resolved", 300: "ambiguous", 404: "not_found", 400: "invalid", 429: "rate_limited"}.get(code, "error")
        if status == "resolved" and len(found) != 1:
            status = "ambiguous" if found else "not_found"
        duplicates = 0
        if status == "ambiguous" and len(found) > 1 and len({_same_case(c.get("case_name")) for c in clusters}) == 1:
            # CourtListener sometimes holds the same decision twice (same name, same citation). That is one decision,
            # not a choice between cases: keep the most-cited record and say there were copies.
            best = max(range(len(clusters)), key=lambda i: (clusters[i].get("citation_count") or 0, -int(clusters[i].get("id") or 0)))
            clusters, found, duplicates, status = [clusters[best]], [found[best]], len(found), "resolved"
        if status == "resolved" and not found[0]["court"]["id"]:
            # The lookup names the decision but not its court; the court comes from the docket. Without it the
            # decision cannot be weighed for the forum, so it is fetched while this answer's budget allows.
            court_id = _docket_court(clusters[0], budget)
            if court_id:
                found[0] = normalize(**{**_normal_args(clusters[0]), "court_id": court_id})
        for a in found:
            if a["court"]["id"]:
                a["label"] = label(a, forum)
        out.append({**({"duplicates": duplicates} if duplicates else {}), "citation": item.get("citation"), "normalized": item.get("normalized_citations") or [],
                    "start": item.get("start_index"), "end": item.get("end_index"), "status": status,
                    "authority": found[0] if status == "resolved" else None,
                    "candidates": found if status == "ambiguous" else [], "message": item.get("error_message") or None})
    return out


def _opinion_text(op: dict) -> str:
    raw = op.get("plain_text") or ""
    if not raw.strip():
        markup = op.get("html_with_citations") or op.get("html") or op.get("html_lawbox") or op.get("xml_harvard") or ""
        raw = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    return re.sub(r"[ \t]+", " ", raw).strip()


def _snapshot(conn, aid: str, part: str, url: str, text: str, meta: dict) -> tuple[str, str]:
    digest = hashlib.sha256(text.encode()).hexdigest()
    row = conn.execute("""INSERT INTO authority_snapshots (snapshot_id, provider, authority_id, part, url, text, sha256, meta)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                          ON CONFLICT (firm_id, provider, authority_id, part, sha256) DO UPDATE SET fetched_at = now()
                          RETURNING snapshot_id""",
                       (f"AS-{uuid.uuid4().hex[:12]}", PROVIDER, aid, part, url, text, digest, json.dumps(meta))).fetchone()
    return row["snapshot_id"], digest


def read(conn, cluster_id: int | str, *, forum: Forum | None = None, budget: Budget | None = None,
         court_id: str | None = None) -> dict[str, Any]:
    """A decision with each of its opinions (majority, concurrences, dissents), each kept as a snapshot and labelled.
    ``court_id`` when already known (from a search hit) saves the docket request."""
    budget = budget or Budget()
    cluster = _request("GET", f"/clusters/{int(cluster_id)}/", budget)
    if not court_id and cluster.get("docket"):
        docket = _request("GET", str(cluster["docket"]), budget, params={"fields": "court_id"})
        court_id = docket.get("court_id")
    a = normalize(cluster_id=cluster.get("id", cluster_id), case_name=cluster.get("case_name"), court_id=court_id, court_name=None,
                  date_filed=cluster.get("date_filed"), citations=_citations(cluster.get("citations")),
                  url=cluster.get("absolute_url"), status=cluster.get("precedential_status"))
    # Every opinion of the decision in one request (a new account may make only a few requests a minute).
    listed = _request("GET", "/opinions/", budget, params={
        "cluster": int(cluster.get("id", cluster_id)), "page_size": MAX_OPINIONS + 2,
        "fields": "id,type,author_str,plain_text,html_with_citations"})
    ops = [o for o in (listed.get("results") or []) if isinstance(o, dict)]
    if any(o.get("type") != COMBINED for o in ops):
        # A "combined" text holds every opinion run together, dissents included: with the separate opinions at hand
        # it is left out, so a dissent's words can never be quoted as the court's.
        ops = [o for o in ops if o.get("type") != COMBINED]
    ops.sort(key=lambda o: (role_of(o.get("type")) != "majority", str(o.get("type") or "")))
    opinions = []
    for op in ops[:MAX_OPINIONS]:
        text = _opinion_text(op)
        if not text:
            continue
        role = role_of(op.get("type"))
        part = f"opinion:{op.get('id')}"
        ref = f"{BASE}/opinions/{op.get('id')}/"
        meta = {"role": role, "author": op.get("author_str"), "type": op.get("type"), "court_id": court_id,
                "case_name": a["case_name"], "citation": a["citation"]["primary"], "page_url": a["url"]}
        if op.get("type") == COMBINED:
            meta["combined"] = True
        sid, digest = _snapshot(conn, a["authority_id"], part, ref, text, meta)
        opinions.append({"opinion_id": op.get("id"), "part": part, "role": role, "author": op.get("author_str") or None,
                         "snapshot_id": sid, "sha256": digest, "chars": len(text), "text": text,
                         "label": label(a, forum, role),
                         **({"warning": "CourtListener holds this decision as one combined text, which may include "
                                        "concurring or dissenting opinions: check whose words a quote is."}
                            if op.get("type") == COMBINED else {})})
    conn.commit()
    a["opinions"] = opinions
    a["label"] = label(a, forum)
    a["source"] = "CourtListener (Free Law Project); fetched text kept for checking quotations"
    return a


def verify_quote(conn, aid: str, quote: str, *, forum: Forum | None = None) -> dict[str, Any]:
    """Is ``quote`` in an opinion of this decision as it was read? Says which opinion — a passage found only in a
    dissent is reported as the dissent's words, with the dissent's label."""
    rows = conn.execute("""SELECT DISTINCT ON (part) snapshot_id, part, text, sha256, meta, fetched_at FROM authority_snapshots
                           WHERE provider = %s AND authority_id = %s ORDER BY part, fetched_at DESC""", (PROVIDER, aid)).fetchall()
    if not rows:
        return {"found": False, "reason": "This decision has not been read yet; read it before quoting it"}
    best = None
    for r in rows:
        hit = locate_ocr(r["text"], quote)
        if hit and (best is None or hit[2] > best[1][2] or (hit[2] == best[1][2] and (r["meta"] or {}).get("role") == "majority")):
            best = (r, hit)
    if best is None:
        return {"found": False, "reason": "Not found in any opinion of this decision as read"}
    r, (start, end, similarity) = best
    meta = r["meta"] or {}
    role = meta.get("role") or "majority"
    authority = {"legal_system": "us", "court": {"id": meta.get("court_id")}, "role": role}
    return {"found": True, "exact": similarity == 1.0, "similarity": round(similarity, 3), "role": role, "part": r["part"],
            "snapshot_id": r["snapshot_id"], "sha256": r["sha256"], "fetched_at": r["fetched_at"],
            "passage": r["text"][start:end], "label": label_for(authority, forum, {"role": role}).to_dict()}
