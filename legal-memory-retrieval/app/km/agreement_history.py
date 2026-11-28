"""Flag-gated Ask answers from named agreement versions and amendment evidence."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.api.acl import ACL_CLAUSE, doc_acl
from app.km.scope import ScopeResolution, _fetch
from app.retrieval.agreement_dates import azure_date_fallback, select_clause, timeline
from app.retrieval.agreement_history import DATE_TEXT, AgreementDocument, ClauseEdit, amendment_edits, family_edits, link_amendments, parsed_date
from app.retrieval.version_timeline import norm

_DOC = re.compile(r"\bDOC-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)
_TITLE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')
_WHEN = re.compile(rf"\b(?:as of|as at|on|by)\s+({DATE_TEXT})\b", re.I)
_KNOWN = re.compile(r"\b(?:on file|recorded|on record|(?:did|could) (?:we|the firm) know)\b", re.I)
_CHAIN = re.compile(r"\b(?:amendment history|amendment timeline|agreement timeline|list (?:the )?amendments)\b", re.I)
_CLAUSE = re.compile(r"\b(?:section|article|clause)\s+(\d+(?:\.\d+)*(?:\([a-z]\))?)(?!\w)", re.I)
_ELIGIBLE = f"d.archived_at IS NULL AND d.home_kind = 'matter' AND {ACL_CLAUSE} AND {doc_acl('d')}"
_COLUMNS = """d.document_id, d.matter_id, d.matter_code, v.title, d.document_type, d.doc_date,
              v.version_id, v.version_number, v.created_at, v.deleted_at, left(v.body, 300000) AS body"""


@dataclass(frozen=True)
class AgreementQuestion:
    document_id: str | None
    title: str | None
    day: date | None
    recorded: bool
    text: str
    invalid_date: bool = False


def parse(question: str) -> AgreementQuestion | None:
    from app.km.history import enabled

    if not enabled():
        return None
    title = [a or b for a, b in _TITLE.findall(question)]
    queries = _TITLE.sub(" ", question)
    ids = list(dict.fromkeys(x.upper() for x in _DOC.findall(queries)))
    when = _WHEN.search(queries)
    if len(ids) > 1 or not ids and len(title) != 1:
        return None
    if not when and not _CHAIN.search(queries):
        return None
    day = parsed_date(when[1]) if when else None
    return AgreementQuestion(ids[0] if ids else None, title[0] if title else None, day,
                             bool(_KNOWN.search(queries)), _DOC.sub(" ", queries), bool(when and not day))


def _documents(conn, request: AgreementQuestion, scope: ScopeResolution, member_id: str) -> tuple[str, list[dict]] | None:
    params = {"id": request.document_id, "title": request.title, "member_id": member_id,
              "all_matters": not scope.matters, "scope": scope.matter_ids,
              "cutoff": request.day + timedelta(days=1) if request.recorded and request.day else None}
    matched = _fetch(conn, f"""
        SELECT d.document_id, d.matter_id FROM documents d JOIN permissions p ON p.matter_id = d.matter_id
        WHERE {_ELIGIBLE}
          AND (%(all_matters)s OR d.matter_id = ANY(%(scope)s))
          AND (d.document_id = %(id)s OR (%(id)s::text IS NULL AND lower(d.title) = lower(%(title)s)))
        LIMIT 2
        """, params)
    if len(matched) != 1:
        return None
    target = matched[0]
    rows = _fetch(conn, f"""
        SELECT {_COLUMNS}
        FROM documents d JOIN permissions p ON p.matter_id = d.matter_id
        JOIN LATERAL (
          SELECT v.version_id, v.version_number, v.created_at, v.deleted_at, v.title, v.body
          FROM document_versions v
          WHERE v.document_id = d.document_id
            AND (%(cutoff)s::date IS NULL OR v.created_at < (%(cutoff)s::date::timestamp AT TIME ZONE 'UTC'))
          ORDER BY CASE WHEN %(cutoff)s::date IS NULL THEN (v.version_id = d.current_version_id)::int END DESC NULLS LAST,
                   v.created_at DESC, v.version_number DESC LIMIT 1
        ) v ON TRUE
        WHERE {_ELIGIBLE} AND d.matter_id = %(matter)s
          AND (d.document_id = %(anchor)s OR d.title ~* 'agreement|lease|amendment|addendum')
        ORDER BY d.document_id
        LIMIT 151
        """, params | {"matter": target["matter_id"], "anchor": target["document_id"]})
    return target["document_id"], rows


def _document(row: dict) -> AgreementDocument:
    return AgreementDocument(row["document_id"], row["matter_id"], row["title"],
                             row["body"] or "", row["created_at"], row["version_id"])


def _older_versions(conn, family: set[str], member_id: str) -> list[dict]:
    return _fetch(conn, f"""
        SELECT {_COLUMNS} FROM documents d JOIN permissions p ON p.matter_id = d.matter_id
        JOIN LATERAL (
          SELECT version_id, version_number, created_at, deleted_at, title, body
          FROM document_versions v WHERE v.document_id = d.document_id
          ORDER BY v.version_number DESC LIMIT 31
        ) v ON TRUE
        WHERE {_ELIGIBLE} AND d.document_id = ANY(%(family)s)
        ORDER BY d.document_id, v.version_number DESC
        """, {"family": sorted(family), "member_id": member_id})


def _clause(text: str, labels: set[str]) -> str | None:
    if m := _CLAUSE.search(text):
        return m[1].lower()
    query = f" {norm(text)} "
    exact = [label for label in labels if f" {label} " in query]
    return max(exact, key=len) if exact else None


def _literal(text: str) -> str:
    return re.sub(r"\[(\d+)\]", r"［\1］", " ".join(text.split()))


def answer(conn, request: AgreementQuestion, scope: ScopeResolution, member_id: str | None, base: dict) -> None:
    """Publish an extractive answer, with one citation per source version."""
    base.update(provider="version_temporal", status="insufficient", reason="historical_evidence_unavailable")

    def stop(message):
        base["answer"] = message

    if request.invalid_date:
        return stop("Give a valid calendar date, for example 2026-03-15.")
    resolved = _documents(conn, request, scope, member_id) if member_id else None
    if not resolved:
        return stop("I could not identify one agreement in the records you can access. Use its DOC ID.")
    target, rows = resolved
    metadata = {r["document_id"]: r for r in rows}
    if target not in metadata or len(rows) > 150:
        return stop("The stored versions in this scope could not be resolved for that date.")
    documents = [_document(r) for r in rows]
    links = link_amendments(documents)
    agreement = next((r.agreement for r in links if r.amendment.document_id == target),
                     next(d for d in documents if d.document_id == target))
    family = {agreement.document_id} | {r.amendment.document_id for r in links
                                       if r.agreement.document_id == agreement.document_id}
    if any(metadata[doc]["deleted_at"] for doc in family):
        return stop("Some content in the agreement family was purged and this snapshot is unavailable.")
    edits = family_edits(agreement, links)
    versions = []
    if request.day and not request.recorded:
        versions = _older_versions(conn, family, member_id)
        counts = {doc: 0 for doc in family}
        for row in versions:
            counts[row["document_id"]] += 1
        if max(counts.values()) > 30 or any(r["deleted_at"] for r in versions):
            return stop("The older version evidence is incomplete for this agreement.")
        for row in versions:
            doc_id = row["document_id"]
            if row["version_id"] == metadata[doc_id]["version_id"]:
                continue
            older = _document(row)
            if doc_id == agreement.document_id:
                edits.extend(family_edits(older, []))
            elif any(link.agreement.document_id == agreement.document_id
                     for link in link_amendments([older] + [d for d in documents if d.document_id != doc_id])
                     if link.amendment == older):
                edits.extend(amendment_edits(older))
    fallback = azure_date_fallback if os.environ.get("ASK_VERSION_HISTORY_LLM_DATES") == "1" else None
    label = _clause(request.text, {edit.clause for edit in edits})
    if not request.day and not label:
        present = {edit.document.document_id for edit in edits}
        edits.extend(ClauseEdit(r.amendment, "amendment", r.quote, r.quote)
                     for r in links if r.agreement.document_id == agreement.document_id
                     and r.amendment.document_id not in present and r.quote in r.amendment.text)
    dated = timeline(edits, fallback=fallback)
    if request.day:
        if not label:
            return stop("Name the clause or the full heading you want to look up.")
        dated = select_clause(dated, label, effective_at=request.day,
                              known_at=request.day if request.recorded else None, recorded_only=request.recorded)
    else:
        # Questions about the whole family are compact by default. A clause
        # request shows only its edits.
        if label:
            dated = [r for r in dated if r.edit.clause == label]
        else:
            first_per_document = {}
            for row in dated:
                first_per_document.setdefault(row.edit.document.document_id, row)
            dated = list(first_per_document.values())
    if not dated:
        return stop("The available versions do not establish the requested wording for that date.")
    spans, hits, lines, evidence = [], [], [], []
    version_index = {r["version_id"]: r for r in (*rows, *versions)}
    for row in dated[:20]:
        source = row.edit.document
        hit = version_index[source.version_id]
        if not source.version_id or row.edit.quote not in source.text:
            continue
        ref = len(spans) + 1
        version_number = hit["version_number"]
        spans.append({"ref": ref, "document_id": source.document_id, "matter_id": source.matter_id,
                      "title": source.title, "version_id": source.version_id, "version_number": version_number,
                      "quote": row.edit.quote, "verified": True})
        hits.append({**hit, "text": row.edit.quote})
        date_label = (f"recorded {row.dates.recorded_at.date()}" if request.recorded
                      else f"stated effective date {row.dates.effective.day}" if row.dates.effective
                      else "effective date unavailable")
        lines.append(f"- {_literal(source.title)} · {date_label} · “{_literal(row.edit.value)[:900]}” [{ref}]")
        evidence.append({"document_id": source.document_id, "version_id": source.version_id,
                         "value": row.edit.value,
                         "effective_date": row.dates.effective.day.isoformat() if row.dates.effective else None,
                         "recorded_at": row.dates.recorded_at.isoformat()})
    if not spans:
        return stop("The wording could not be verified against a stored version.")
    choices = {r.edit.value for r in dated}
    key = ("Several source wordings match this date." if request.day and len(choices) > 1 else
           f"Agreement evidence for {request.day}." if request.day else
           f"Agreement timeline for {_literal(agreement.title)}.")
    base.update(status="answered", abstained=False, provider="version_temporal", reason=None,
                key_finding=key, answer="\n".join(lines), span_citations=spans, hits=hits,
                temporal_evidence=evidence, citations=list(dict.fromkeys(c["document_id"] for c in spans)))
