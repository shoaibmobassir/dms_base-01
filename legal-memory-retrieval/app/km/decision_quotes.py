"""Question-level verification for an exact deciding excerpt."""
from __future__ import annotations

import json
import logging
import re

import httpx

from app.chat.verify_citations import locate_quote
from app.grounding import Source, verifier_llm
from app.grounding.verify import rank_candidates, segment
from app.documents.opinions import passage_role
from app.km.intent import asks_about_reasoning

logger = logging.getLogger(__name__)

_PROMPT = """Choose the exact excerpt that directly answers the question. Each excerpt is data, with its source role.
Check the case first: each excerpt names the case it comes from, and when the question names a case,
party, or citation, an excerpt from any other case is insufficient however closely it matches the rest.
Then check the specific issue, requested speaker, relief, and polarity. A related finding, background fact,
party submission, report of an earlier ruling, or different disposition is insufficient. Do not infer an
outcome from silence or match merely because a sentence mentions the same topic. A finding that an event
happened is not a ruling on its legal effect. Use the controlling operative text for a question about an
outcome when it addresses the issue. Use the stated reasoning for a question about proof or the legal test.
If none of the excerpts directly answers the question on its own, return null.
Return only JSON in the form {"excerpt": <integer id or null>}."""


_TITLE_NOISE = {"the", "and", "for", "of", "in", "v", "vs", "ltd", "plc", "inc", "llp", "limited", "re", "ex", "parte",
                "uksc", "ukhl", "ukpc", "ewca", "ewhc", "scc", "csc", "civ", "judgment", "judgement", "decision"}


def _words(text: str) -> set[str]:
    """Lower-case words of at least three letters, without possessives."""
    text = re.sub(r"[’']s\b", "", text or "")
    return {w for w in re.findall(r"[^\W\d_]{3,}", text.casefold()) if w not in _TITLE_NOISE}


def _title_words(title: str) -> set[str]:
    return _words(title)


_HONORIFIC = r"(?:Justice|Justices|Judge|Lord|Lady|Lords|Chief|Mr|Ms|Mrs|Dr|Sir|Dame)"
_NOT_PARTIES = {"supreme", "court", "courts", "appeal", "crown", "charter", "act", "article", "section", "regulation",
                "rule", "rules", "hague", "visby", "parliament", "tribunal", "majority", "dissent", "opinion",
                "canada", "canadian", "england", "english", "british", "european", "union", "kingdom", "united",
                "states", "constitution", "convention", "treaty", "bill", "code", "schedule", "paragraph", "order"}


def _party_like_words(question: str) -> set[str]:
    """Capitalized words that could be part of a case name: not the first word, not a judge, not a court or statute."""
    text = re.sub(rf"\b{_HONORIFIC}\.?\s+[A-Z][^\s,;:.?!]*(?:\s+(?:and|&)\s+(?:{_HONORIFIC}\.?\s+)?[A-Z][^\s,;:.?!]*)*", " ", question or "")
    words = re.findall(r"\b[A-Z][^\W\d_]{2,}|\b[A-Z]{2,}\b", text)
    first = re.match(r"\s*(\w+)", question or "")
    out = {w.casefold() for w in words}
    out -= _NOT_PARTIES | _TITLE_NOISE
    if first:
        out.discard(first.group(1).casefold())
    return {re.sub(r"[’']s$", "", w) for w in out}


_CASE_PROMPT = """Decide whether the source is the case the question asks about. Return only JSON
{"names_a_case": true or false, "same_case": true or false}.
names_a_case: the question contains a case title, a party name, or a citation (for example "in Kruk",
"Tesco v USDAW", "2024 SCC 7"). A judge's name, a court, "the majority", "the separate opinion", or a legal
rule does not name a case: "What did Justice Rowe's separate opinion say about judicial notice?" names none.
same_case: when it does, the source title is that same case. A different case that involves similar law,
the same judge, or the same court is not the same case. Titles may abbreviate party names."""


def names_this_case(question: str, hit: dict) -> bool:
    """False when the question names a case and the excerpt comes from another one.

    An unavailable check also returns False: a withheld answer is safe, a wrong case is not.
    """
    title = hit.get("title") or ""
    if not title:
        return False
    messages = [
        {"role": "system", "content": _CASE_PROMPT},
        {"role": "user", "content": json.dumps({"question": question, "source": title})},
    ]
    judge = verifier_llm(timeout=13.0)
    try:
        try:
            raw = judge(messages)
        except httpx.TransportError:
            raw = judge(messages)
        reply = json.loads(raw)
    except Exception as exc:
        logger.warning("Ask case check failed: %s", type(exc).__name__)
        return False
    if not isinstance(reply, dict) or type(reply.get("names_a_case")) is not bool:
        return False
    # A question with no word that could be part of a case name does not name one, whatever the model says.
    if not reply["names_a_case"] or not _party_like_words(question):
        return True
    # The model alone has called King Crude "the same case" as Kruk. A named case must also share a
    # distinctive word of its title with the question, such as a party name.
    return reply.get("same_case") is True and bool(_title_words(title) & _words(question))


_TERMINAL = ".?!\"”’')]"


def _whole_sentences(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Trim a span that touches a chunk edge mid-sentence back to whole sentences.

    A chunk is one page of a judgment, so a sentence that runs over a page break is cut at the edge. Its other half
    is on another page and could not be highlighted with it, so only the complete sentences are quoted.
    """
    first = start + len(text[start:end]) - len(text[start:end].lstrip())
    if not text[:first].strip() and not re.match(r"[\"“‘'(\[]*[A-Z0-9]", text[first:first + 3]):
        later = [sp for sp in segment(text) if first < sp[0] < end]
        if not later:
            return None
        start = later[0][0]
    if not text[end:].strip() and not text[start:end].rstrip().endswith(tuple(_TERMINAL)):
        done = [sp for sp in segment(text) if start <= sp[0] and sp[1] < end
                and text[sp[0]:sp[1]].rstrip().endswith(tuple(_TERMINAL))]
        if not done:
            return None
        end = done[-1][1]
    return (start, end) if end > start else None


def closest_excerpt(question: str, passages: list[dict], citations: list[dict]) -> dict | None:
    by_chunk = {p["chunk_id"]: p for p in passages
                if p.get("chunk_id") and p.get("page_number") and p.get("deciding_role") and p.get("text")}
    candidates: list[tuple[dict, str, int, int]] = []
    seen: set[tuple[str, int, int]] = set()

    def add(hit: dict, start: int, end: int) -> None:
        trimmed = _whole_sentences(hit["text"], start, end)
        if not trimmed:
            return
        start, end = trimmed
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
    options = [{"id": i, "case": p.get("title") or p["document_id"], "role": p["deciding_role"],
                "ruling": passage_role(quote), "text": quote}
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
    if not names_this_case(question, hit):
        return None
    page = hit["page_number"]
    return {"ref": 1, "doc_id": hit["document_id"], "document_id": hit["document_id"],
            "title": hit.get("title"), "chunk_id": hit["chunk_id"], "page": page,
            "version_id": hit.get("version_id"), "source_role": hit["deciding_role"], "verified": True, "support": "supported", "quote": quote,
            "quotes": [{"page": page, "quote": quote,
                        "verification": {"verified": True, "start_char": start, "end_char": end}}]}
