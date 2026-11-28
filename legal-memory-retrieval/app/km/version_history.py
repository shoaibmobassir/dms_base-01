"""Version-aware evidence for explicitly identified matter documents in Ask."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher

from app.api.acl import ACL_CLAUSE, doc_acl
from app.chat.tools.document_tools import fetch_document_pages
from app.km.scope import ScopeResolution, _fetch
from app.retrieval.highlight import extract_keywords

_DOC_ID = re.compile(r"\bDOC-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)
_TITLE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')
_VERSION = re.compile(r"\b(?:versions?\s+|v)([1-9]\d{0,8})(?:\.0)?\b(?!\.\d)", re.I)
_PAIRED = re.compile(r"\b(?:versions?\s+|v)([1-9]\d{0,8})(?:\.0)?\s+(?:and|to|with|vs\.?|versus)\s+([1-9]\d{0,8})(?:\.0)?\b(?!\.\d)", re.I)
_HISTORY = re.compile(r"\b(?:version history|revision history|version timeline|list (?:the )?versions)\b", re.I)
_CHANGE = re.compile(r"\b(?:compare|difference|what changed|how (?:did|has) .+ change)\b", re.I)
_RECORD = re.compile(r"\b(?:on file|on record|recorded|did (?:we|the firm) know)\b", re.I)
_DATE = r"\d{4}-\d{2}-\d{2}|\d{1,2} [A-Za-z]+ \d{4}|[A-Za-z]+ \d{1,2},? \d{4}"
_ON_DATE = re.compile(rf"\b(?:as of|on|by)\s+({_DATE})\b", re.I)
_EFFECTIVE = re.compile(r"\b(?:in (?:effect|force)|effective|applied)\b", re.I)
_VERSION_TERMS = re.compile(
    r"\b(?:versions?|recorded|compare|differences?|changed?|say|says|latest|current|previous|"
    r"file|know|record|show|copy|contents?|versus)\b",
    re.I,
)
_MAX_PAGES_CHARS = 250_000
_MAX_COMPARE_LINES = 1500
_ACCESS = f"d.archived_at IS NULL AND d.home_kind = 'matter' AND {ACL_CLAUSE} AND {doc_acl('d')}"


@dataclass(frozen=True)
class Request:
    document_id: str | None
    title: str | None
    mode: str
    versions: tuple[int, ...]
    at: date | None
    terms: tuple[str, ...]


def parse(question: str) -> Request | None:
    titles = [a or b for a, b in _TITLE.findall(question)]
    unquoted = _TITLE.sub(" ", question)
    ids = list(dict.fromkeys(m.upper() for m in _DOC_ID.findall(unquoted)))
    if not ids and not titles:
        return Request(None, None, "identify", (), None, ()) if _HISTORY.search(question) else None
    body = _DOC_ID.sub(" ", unquoted)
    pair = _PAIRED.search(body)
    qualifiers = (_VERSION.findall(body[:pair.start()]) + list(pair.groups()) + _VERSION.findall(body[pair.end():])
                  if pair else _VERSION.findall(body))
    versions = tuple(map(int, qualifiers))
    on_date = _ON_DATE.search(body)
    change = _CHANGE.search(body)
    at = None
    if _HISTORY.search(body):
        mode = "timeline"
    elif not versions and _EFFECTIVE.search(body) and ("as of" in body.lower() or on_date):
        mode = "effective"
    elif not versions and ("as of" in body.lower() or (on_date and _RECORD.search(body))):
        if on_date:
            for fmt in ("%Y-%m-%d", "%d %B %Y", "%B %d %Y", "%d %b %Y", "%b %d %Y"):
                try:
                    at = datetime.strptime(on_date[1].replace(",", ""), fmt).date()
                    break
                except ValueError:
                    continue
        mode = "snapshot" if at else "need_date"
    elif change and (versions or re.search(r"\b(?:previous version|last version|last revision|what changed)\b", body, re.I)):
        mode = "compare"
    elif versions:
        mode = "read"
    else:
        return None
    if len(ids) > 1 or (not ids and len(titles) != 1):
        mode = "identify"
    terms = _ON_DATE.sub(" ", body)
    terms = _PAIRED.sub(" ", terms)
    terms = _VERSION_TERMS.sub(" ", _VERSION.sub(" ", terms))
    return Request(ids[0] if len(ids) == 1 else None, titles[0] if len(titles) == 1 else None,
                   mode, versions, at, tuple(t.lower() for t in extract_keywords(terms)))


def continue_question(question: str, previous: dict) -> str:
    """Carry forward the document, and a single version when no new one is specified."""
    document_id = previous["version_evidence"]["document_id"]
    if parse(question) and (_DOC_ID.search(question) or _TITLE.search(question)):
        return question
    named = f"{document_id} {question}"
    if parse(named):
        return named
    numbers = {c["version_number"] for c in previous.get("span_citations") or []}
    if len(numbers) == 1:
        return f"{named} (version {next(iter(numbers))})"
    if len(numbers) == 2:
        left, right = sorted(numbers)
        return f"{named} (compare v{left} and v{right})"
    return f"{named} (version history)"


def _document(conn, request: Request, member_id: str, scope: ScopeResolution) -> list[dict]:
    return _fetch(conn, f"""
        SELECT d.document_id, d.title, d.document_type, d.doc_date, d.current_version_id,
               d.matter_id, m.matter_code, m.title AS matter_title, m.client_name,
               m.court, m.practice_area
        FROM documents d JOIN permissions p ON p.matter_id = d.matter_id
        JOIN matters m ON m.matter_id = d.matter_id
        WHERE {_ACCESS}
          AND (%(all_matters)s OR d.matter_id = ANY(%(matter_ids)s))
          AND (d.document_id = %(id)s OR (%(id)s::text IS NULL AND lower(d.title) = lower(%(title)s)))
        LIMIT 2
        """, {"id": request.document_id, "title": request.title, "member_id": member_id,
              "all_matters": not scope.matters, "matter_ids": scope.matter_ids})


def _versions(conn, document_id: str, request: Request, current_id: str | None) -> list[dict]:
    # Keep purged rows in selection. If a requested snapshot was purged, an older copy cannot answer for it.
    return _fetch(conn, """
        SELECT v.version_id, v.version_number, v.title, v.created_at, v.author_name,
               v.parent_version_id, v.restored_from_version_id, v.deleted_at,
               restored.version_number AS restored_number
        FROM document_versions v
        LEFT JOIN document_versions restored ON restored.document_id = v.document_id
                                           AND restored.version_id = v.restored_from_version_id
        WHERE v.document_id = %(id)s
          AND CASE %(mode)s
              WHEN 'snapshot' THEN (v.created_at AT TIME ZONE 'UTC')::date <= %(at)s::date
              WHEN 'timeline' THEN TRUE
              ELSE (v.version_number = ANY(%(numbers)s) OR v.version_id = %(current)s
                    OR v.version_id = (SELECT parent_version_id FROM document_versions
                                      WHERE document_id = %(id)s AND version_id = %(current)s))
          END
        ORDER BY CASE WHEN %(mode)s = 'snapshot' THEN v.created_at END DESC NULLS LAST, v.version_number DESC
        LIMIT %(limit)s
        """, {"id": document_id, "mode": request.mode, "at": request.at, "numbers": list(request.versions),
              "current": current_id, "limit": {"snapshot": 1, "timeline": 9}.get(request.mode, 5)})


def versions_readable(
    conn, member_id: str | None, document_id: str, version_ids: set[str], *, lock: bool = False,
) -> bool:
    """Reauthorize saved historical excerpts against the exact versions they quote."""
    if not member_id or not version_ids:
        return False
    # The save path holds a shared version lock until it stores the answer.
    # A concurrent purge either removes that answer or makes this check fail.
    locking = "FOR SHARE OF v" if lock else ""
    rows = _fetch(conn, f"""
        SELECT v.version_id FROM documents d
        JOIN permissions p ON p.matter_id = d.matter_id
        JOIN document_versions v ON v.document_id = d.document_id
        WHERE {_ACCESS} AND d.document_id = %(id)s AND v.version_id = ANY(%(versions)s)
          AND v.deleted_at IS NULL
        {locking}
        """, {"id": document_id, "versions": list(version_ids), "member_id": member_id})
    return {r["version_id"] for r in rows} == version_ids


def _plain(text: str) -> str:
    return re.sub(r"\[(\d+)\]", r"［\1］", " ".join(text.split()))


def _lines(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    return [(page, line.strip()) for page, text in pages for line in text.splitlines() if line.strip()]


def _score(text: str, terms: tuple[str, ...]) -> int:
    words = set(re.findall(r"\w+", text.lower()))
    return sum(term in words for term in terms)


def _quote(text: str, terms: tuple[str, ...]) -> str:
    # Use a contiguous excerpt with no ellipsis inside the actual citation.
    if len(text) <= 420:
        return text
    words = "|".join(re.escape(t) for t in terms)
    match = re.search(rf"\b(?:{words})\b", text, re.I) if words else None
    start = max(0, match.start() - 100) if match else 0
    return text[start:start + 420].strip()


def answer(conn, request: Request, member_id: str | None, scope: ScopeResolution, base: dict) -> None:
    """Fill the normal Ask payload using only the requested versions and exact excerpts."""
    base.update(provider="version_records", status="insufficient", reason="version_unavailable")

    def stop(message: str) -> None:
        base["answer"] = message

    if request.mode == "identify":
        return stop('Name one document by its DOC ID or put its exact title in double quotes.')
    if not member_id:
        return stop("No matching document is available in the records you can access.")
    documents = _document(conn, request, member_id, scope)
    if len(documents) != 1:
        return stop("No single matching document is available in this scope. Use its DOC ID to identify it.")
    doc = documents[0]
    if request.mode == "effective":
        return stop("The document history shows when copies were recorded. It cannot establish when a legal term took effect.")
    if request.mode == "need_date":
        return stop("Give the date you want to look up, for example 2026-03-15.")
    if len(request.versions) > 2:
        return stop("Choose one version to read or two versions to compare.")
    rows = _versions(conn, doc["document_id"], request, doc["current_version_id"])
    if not rows:
        return stop("There is no saved version for that request.")
    spans: list[dict] = []
    dependencies: set[str] = set()

    def cite(version: dict, excerpt: str = "", page: int | None = None) -> str:
        ref = len(spans) + 1
        spans.append({"ref": ref, "document_id": doc["document_id"], "matter_id": doc["matter_id"],
                      "title": version["title"], "version_id": version["version_id"],
                      "version_number": version["version_number"], "verified": bool(excerpt),
                      **({"quote": excerpt, "page": page} if excerpt else {})})
        dependencies.add(version["version_id"])
        return f"[{ref}]"

    def finish(key: str, body: str) -> None:
        base.update(key_finding=key, answer=body, abstained=False, status="answered", reason=None,
                    span_citations=spans, citations=[doc["document_id"]] if spans else [],
                    hits=[doc] if spans else [],
                    version_evidence={"document_id": doc["document_id"], "version_ids": sorted(dependencies)})

    title = _plain(doc["title"])
    if request.mode == "timeline":
        lines = []
        for v in reversed(rows[:8]):
            number = v["version_number"]
            stamp = v["created_at"].isoformat()
            if v["deleted_at"]:
                lines.append(f"- Version {number} · {stamp} · content deleted")
                continue
            author = f" · {_plain(v['author_name'])}" if v["author_name"] else ""
            restored = f" · restored from version {v['restored_number']}" if v["restored_number"] else ""
            current = " · current" if v["version_id"] == doc["current_version_id"] else ""
            lines.append(f"- Version {number} · {stamp}{author}{restored}{current} {cite(v)}")
        label = "Latest eight recorded versions" if len(rows) > 8 else "Recorded versions"
        return finish(f"{label} of {title}.", "\n".join(lines))

    by_number = {v["version_number"]: v for v in rows}
    by_id = {v["version_id"]: v for v in rows}
    current = by_id.get(doc["current_version_id"])
    if request.mode == "snapshot":
        selected = [rows[0]]
    elif request.mode == "compare" and len(request.versions) < 2:
        if request.versions:
            selected = [by_number.get(request.versions[0]), current]
        else:
            selected = [by_id.get(current["parent_version_id"]) if current else None, current]
    else:
        selected = [by_number.get(n) for n in request.versions]
    if not selected or any(v is None or v["deleted_at"] for v in selected):
        return stop("The requested version is missing or its content has been deleted.")
    if len(selected) == 2 and selected[0]["version_id"] == selected[1]["version_id"]:
        return stop("Choose two different versions to compare.")

    if request.mode == "snapshot" and not request.terms:
        v = selected[0]
        return finish(f"{title}, version {v['version_number']}, was the latest version on file "
                      f"at the end of {request.at} UTC {cite(v)}.", "")

    pages = [fetch_document_pages(conn, doc["document_id"], version_id=v["version_id"]) for v in selected]
    if any(not p or sum(len(text) for _, text in p) > _MAX_PAGES_CHARS for p in pages):
        return stop("The requested versions have no readable text or exceed the text limit for version questions.")
    passages = [_lines(p) for p in pages]
    if len(selected) == 1:
        v = selected[0]
        stamp = f" on file at the end of {request.at} UTC" if request.at else ""
        key = f"{title}, version {v['version_number']}{stamp}"
        ranked = sorted(passages[0], key=lambda p: -_score(p[1], request.terms))
        matching = [p for p in ranked if _score(p[1], request.terms)]
        if not matching and request.terms:
            return stop(f"Version {v['version_number']} was found. The extractive search found no matching passage.")
        lines = []
        for page, text in (matching or ranked)[:3]:
            excerpt = _quote(text, request.terms)
            lines.append(f"- “{_plain(excerpt)}” {cite(v, excerpt, page)}")
        return finish(key + ".", "\n".join(lines))

    if any(len(p) > _MAX_COMPARE_LINES for p in passages):
        return stop("These versions exceed the line limit for comparison in Ask.")
    before, after = passages
    matcher = SequenceMatcher(None, [line for _, line in before], [line for _, line in after])
    changes = [(before[i:j], after[k:l]) for op, i, j, k, l in matcher.get_opcodes() if op != "equal"]
    old, new = selected
    label = f"{title}, version {old['version_number']} to version {new['version_number']}"
    if not changes:
        return finish(f"No text differences in {label} {cite(old)} {cite(new)}.", "")
    changes.sort(key=lambda change: -max(_score(line, request.terms) for side in change for _, line in side))
    lines = []
    truncated = len(changes) > 4 or any(len(side) > 2 for change in changes[:4] for side in change)
    for removed, added in changes[:4]:
        for version, verb, side in ((old, "Removed", removed), (new, "Added", added)):
            for page, text in side[:2]:
                excerpt = _quote(text, request.terms)
                lines.append(f"- {verb} in comparison · v{version['version_number']} · “{_plain(excerpt)}” "
                             f"{cite(version, excerpt, page)}")
    # Both versions support the comparison even for a one-sided insertion or deletion.
    refs = "".join(f" {cite(v)}" for v in selected if v["version_id"] not in dependencies)
    return finish(f"{'Selected text changes' if truncated else 'Text changes'} in {label}{refs}.",
                  "\n".join(lines))
