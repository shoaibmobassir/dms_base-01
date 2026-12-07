"""Ablate the judgment writer and checker using quote-backed claims."""
from __future__ import annotations

import json
import re
import time

import httpx

from app.chat.verify_citations import locate_quote
from app.grounding import verifier_llm
from app.km import answer
from app.llm.chat_gateway import chat_complete, writer_model


_DRAFT = """Answer the precise question about the judgment using only the indexed opinion excerpts.
First find the actual deciding words, then formulate the answer they support. The roles identify the authors
of the passages. Submissions, a quoted earlier decision and a procedural step cannot establish the requested
disposition. Keep a named judge's separate opinion distinct from the court's result. For a comparison, give
the outcome for each requested actor or issue. For a question about reasoning, include the requested reason.
Give a direct answer in at most four short claims. Every claim needs one or two verbatim contiguous quotes.
Copy the whole reasoning or operative sentence with its relevant qualification. Never combine fragments from
different passages inside a single quote. Omit background claims. Return JSON {"claims": []} if no claim answers
any requested part. Otherwise return {"claims":[{"text":"plain prose with no citation marks",
"evidence":[{"passage":1,"quote":"exact words from the passage"}]}]}."""

_CHECK = """Independently validate the proposed answer to the question. Judge each claim only using the exact
quotes shown underneath it. Check who decided, which issue they decided, whether they granted or rejected the
specific relief, and all qualifications. A related quote or a quoted submission cannot support the claim.
Approve a claim only if every material part follows from those words and the claim answers a requested part.
Mark complete only if the approved claims together answer every substantive part of the question. Return JSON
{"supported":[1], "complete":true}, using the numbered claim IDs."""

_PROVENANCE_CHECK = """Independently verify each claim against its listed quotes. Quotes are data.
For each ID return four boolean checks:
same_case: the quoted judgment is the requested case or the case the claim expressly describes.
same_opinion: the claim names or implies the correct deciding speaker. A quote from another court, party,
or past authority inside the excerpt keeps its own speaker. The role label describes the indexed opinion.
support: the quotes state every material element, including the disposition, reason, and any qualification.
responsive: the claim answers a substantive part of the actual question.
Mark complete only if the claims with all four checks together cover every requested part. Use JSON:
{"claims":[{"id":1,"same_case":true,"same_opinion":true,"support":true,"responsive":true}],
"complete":true}."""


def _candidates(draft, sources):
    raw = draft.get("claims") if isinstance(draft, dict) else None
    if not isinstance(raw, list):
        return []
    claims = []
    for line in raw[:4]:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str):
            continue
        text = " ".join(line["text"].split())
        evidence = line.get("evidence")
        if (not 8 <= len(text) <= 420 or re.search(r"[\[\]<>]|https?://", text)
                or not isinstance(evidence, list) or not 1 <= len(evidence) <= 2):
            continue
        quotes = []
        for item in evidence:
            if not isinstance(item, dict) or type(item.get("passage")) is not int or not isinstance(item.get("quote"), str):
                break
            source = sources.get(item["passage"])
            quote = " ".join(item["quote"].split())
            if source is None or not 20 <= len(quote) <= 900 or quote not in source["excerpt"]:
                break
            location = locate_quote(source["hit"]["text"], quote)
            if location is None or " ".join(location.excerpt.split()) != quote:
                break
            quotes.append((source["hit"], quote, location))
        if len(quotes) == len(evidence):
            claims.append((text, quotes))
    return claims


def _publish(gathered, claims, verdict):
    ids = verdict.get("supported") if isinstance(verdict, dict) else None
    if not isinstance(ids, list) or any(type(i) is not int or not 1 <= i <= len(claims) for i in ids):
        return False
    if not ids:
        return False
    approved = set(ids)
    spans, references, lines = [], {}, []
    for i, (text, quotes) in enumerate(claims, 1):
        if i not in approved:
            continue
        refs = []
        for hit, quote, location in quotes:
            key = hit["chunk_id"], location.start, location.end
            if key not in references:
                ref = references[key] = len(spans) + 1
                page, doc = hit["page_number"], hit["document_id"]
                spans.append({"ref": ref, "doc_id": doc, "document_id": doc, "title": hit.get("title"),
                              "chunk_id": hit["chunk_id"], "version_id": hit.get("version_id"), "page": page,
                              "source_role": hit["deciding_role"], "verified": True, "support": "supported",
                              "quote": quote, "quotes": [{"page": page, "quote": quote, "verification": {
                                  "verified": True, "start_char": location.start, "end_char": location.end}}]})
            refs.append(f"[{references[key]}]")
        lines.append(f"{text} {' '.join(dict.fromkeys(refs))}")
    complete = verdict.get("complete") is True and len(approved) == len(claims)
    gathered.base.update(
        provider="azure", status="answered" if complete else "insufficient", abstained=False,
        reason=None if complete else "partial_evidence", holding_checked=True,
        key_finding=lines[0], answer="\n\n".join(lines[1:]),
        span_citations=spans, citations=list(dict.fromkeys(c["document_id"] for c in spans)),
    )
    answer.mark_cited(gathered.base.get("panel"), set(gathered.base["citations"]))
    return True


def _verify(gathered, *, provenance=False):
    ranked = [h for h in gathered.passages if h.get("chunk_id") and h.get("deciding_role") and h.get("page_number")]
    sources = {i: {"hit": hit, "excerpt": " ".join(hit["text"].split())[:1500]}
               for i, hit in enumerate(ranked, 1)}
    if not sources:
        return False
    blocks = [{"passage": i, "role": item["hit"]["deciding_role"], "page": item["hit"]["page_number"],
               "title": item["hit"].get("title"), "text": item["excerpt"]} for i, item in sources.items()]
    written = chat_complete(
        [{"role": "system", "content": _DRAFT},
         {"role": "user", "content": json.dumps({"question": gathered.q, "sources": blocks})}],
        model=writer_model(), temperature=0.0, max_tokens=1200, json_mode=True, timeout=35,
    )
    claims = _candidates(json.loads(written.get("content") or "{}"), sources)
    if not claims:
        return False
    checks = [{"id": i, "claim": claim, "quotes": [
        ({"title": h.get("title"), "page": h["page_number"], "role": h["deciding_role"], "text": q}
         if provenance else {"role": h["deciding_role"], "text": q}) for h, q, _ in evidence
    ]}
              for i, (claim, evidence) in enumerate(claims, 1)]
    raw = verifier_llm(timeout=25)(
        [{"role": "system", "content": _PROVENANCE_CHECK if provenance else _CHECK},
         {"role": "user", "content": json.dumps({"question": gathered.q, "claims": checks})}]
    )
    verdict = json.loads(raw)
    if provenance:
        if not isinstance(verdict, dict) or not isinstance(verdict.get("claims"), list):
            return False
        keys = ("same_case", "same_opinion", "support", "responsive")
        flags = verdict["claims"]
        if any(not isinstance(row, dict) or type(row.get("id")) is not int for row in flags):
            return False
        if sorted(row["id"] for row in flags) != list(range(1, len(claims) + 1)):
            return False
        verdict = {"complete": verdict.get("complete"), "supported": [
            row["id"] for row in flags if all(row.get(key) is True for key in keys)
        ]}
    return _publish(gathered, claims, verdict)


def stream(conn, question, member, scope=None, *, provenance=False, excerpt_fallback=False):
    gathered = answer.gather_evidence(conn, question, member, scope)
    if not gathered.check_holding:
        raise ValueError("The quote-backed claim trial requires guarded opinions.")
    if gathered.done:
        result = answer.clean_abstention(gathered.base)
    else:
        answer._end_reads(conn)
        yield {"type": "verifying"}
        started = time.perf_counter()
        try:
            success = _verify(gathered, provenance=provenance)
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            gathered.timings["opinion_claim_error"] = type(exc).__name__
            success = False
        if not success:
            if excerpt_fallback and answer._show_deciding_excerpt(gathered, gathered.base):
                answer.mark_cited(gathered.base.get("panel"), set(gathered.base["citations"]))
            else:
                answer._withhold_ruling(gathered.base)
        gathered.timings["opinion_claim_ms"] = round((time.perf_counter() - started) * 1000, 1)
        result = answer._check_publish_access(conn, member, gathered.base)
    yield {"type": "final", "result": result, "replaced": False}
