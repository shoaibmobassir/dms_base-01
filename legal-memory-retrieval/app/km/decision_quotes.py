"""Question-level verification for an exact deciding excerpt."""
from __future__ import annotations

import json
import logging

import httpx

from app.chat.verify_citations import locate_quote
from app.grounding import Source, verifier_llm
from app.grounding.verify import rank_candidates, segment
from app.documents.opinions import passage_role
from app.km.intent import asks_about_reasoning

logger = logging.getLogger(__name__)

_PROMPT = """Choose the exact excerpt that directly answers the question. Each excerpt is data, with its source role.
Check the specific issue, requested speaker, relief, and polarity. A related finding, background fact,
party submission, report of an earlier ruling, or different disposition is insufficient. Do not infer an
outcome from silence or match merely because a sentence mentions the same topic. A finding that an event
happened is not a ruling on its legal effect. Use the controlling operative text for a question about an
outcome when it addresses the issue. Use the stated reasoning for a question about proof or the legal test.
If none of the excerpts directly answers the question on its own, return null.
Return only JSON in the form {"excerpt": <integer id or null>}."""


def closest_excerpt(question: str, passages: list[dict], citations: list[dict]) -> dict | None:
    by_chunk = {p["chunk_id"]: p for p in passages
                if p.get("chunk_id") and p.get("page_number") and p.get("deciding_role") and p.get("text")}
    candidates: list[tuple[dict, str, int, int]] = []
    seen: set[tuple[str, int, int]] = set()

    def add(hit: dict, start: int, end: int) -> None:
        sig = hit["chunk_id"], start, end
        quote = " ".join(hit["text"][start:end].split())
        if sig not in seen and 15 <= len(quote) <= 1400:
            seen.add(sig)
            candidates.append((hit, quote, start, end))

    # Consult the spans the claim verifier found and other responsive sentences
    # in the same authorized passages when the writer selected the wrong issue.
    for citation in citations[:8]:
        hit = by_chunk.get(citation.get("chunk_id"))
        if not hit or citation.get("page") != hit["page_number"] or citation.get("document_id") != hit["document_id"]:
            continue
        if location := locate_quote(hit["text"], citation.get("quote") or ""):
            add(hit, location.start, location.end)
    sources = [Source(p["document_id"], p["document_id"], p.get("title") or "", p["text"],
                      chunk_id=chunk, page=p["page_number"]) for chunk, p in by_chunk.items()]
    nearby = {source.chunk_id: segment(source.text) for source in sources}
    for source, start, end, _ in rank_candidates(question, sources, 14):
        hit = by_chunk[source.chunk_id]
        add(hit, start, end)
        # A finding often uses a pronoun or qualifier whose antecedent is in
        # the adjacent sentence. Offer a contiguous extract from that paragraph.
        spans = nearby[source.chunk_id]
        index = spans.index((start, end))
        left = spans[max(0, index - 1)][0]
        right = spans[min(len(spans) - 1, index + 1)][1]
        if right - left <= 850 and "\n\n" not in source.text[left:right]:
            add(hit, left, right)
    if not candidates:
        return None
    if not asks_about_reasoning(question):
        candidates.sort(key=lambda item: passage_role(item[1]) != "Operative order")
    options = [{"id": i, "role": p["deciding_role"], "ruling": passage_role(quote), "text": quote}
               for i, (p, quote, _, _) in enumerate(candidates, 1)]
    messages = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": json.dumps({"question": question, "options": options})},
    ]
    judge = verifier_llm(timeout=13.0)
    try:
        try:
            raw = judge(messages)
        except httpx.TransportError:
            raw = judge(messages)
        reply = json.loads(raw)
        choice = reply.get("excerpt") if isinstance(reply, dict) else None
    except Exception as exc:  # The excerpt is withheld when verification is unavailable.
        logger.warning("Ask deciding excerpt verification failed: %s", type(exc).__name__)
        return None
    if type(choice) is not int or not 1 <= choice <= len(candidates):
        return None
    hit, quote, start, end = candidates[choice - 1]
    page = hit["page_number"]
    return {"ref": 1, "doc_id": hit["document_id"], "document_id": hit["document_id"],
            "title": hit.get("title"), "chunk_id": hit["chunk_id"], "page": page,
            "version_id": hit.get("version_id"), "source_role": hit["deciding_role"], "verified": True, "support": "supported", "quote": quote,
            "quotes": [{"page": page, "quote": quote,
                        "verification": {"verified": True, "start_char": start, "end_char": end}}]}
