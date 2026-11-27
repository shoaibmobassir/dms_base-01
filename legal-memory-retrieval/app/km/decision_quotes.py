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


def _filtered(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    return bool(response is not None and response.status_code == 400 and "content_filter" in (response.text or ""))


def _judge(messages: list[dict]) -> str:
    """One verifier call, asked once more after a dropped connection.

    Judgments about sexual offences or violence can trip the provider's content filter even though the reply is
    one option number. Asking the same model again is often blocked again, so a filtered call is asked of the
    answer model's deployment instead. The quote is still verbatim from the page and the case check still applies.
    """
    from app.config import settings

    try:
        return verifier_llm(timeout=13.0)(messages)
    except httpx.TransportError:
        return verifier_llm(timeout=13.0)(messages)
    except httpx.HTTPStatusError as exc:
        fallback = settings.azure_openai_deployment
        if not _filtered(exc) or not fallback or fallback == settings.grounding_verifier_model:
            raise
        logger.warning("Ask excerpt check filtered by the provider; asking %s", fallback)
        return verifier_llm(fallback, timeout=13.0)(messages)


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
    try:
        reply = json.loads(_judge(messages))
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


_TERMINAL = (".", "?", "!", "\"", "”", "’", "'", ")", "]", ":", ";")
_CAPITAL = re.compile(r"[\"“‘'(\[]*[A-Z0-9]")
_FURNITURE = re.compile(r"[ \t]*(?:Page[ \t]+)?\d{1,4}[ \t]*")
_ONE_BLANK = re.compile(r"(?<=\S)[ \t]*\n[ \t]*\n[ \t]*(?=\S)")
_PAGE_BREAK = "[[PAGE_BREAK]]"


def _clean(text: str) -> str:
    """Page or passage text the sentence splitter can read.

    Page numbers at the top or bottom are dropped, and in double-spaced text (Canadian reports put a blank line after
    every line) the single blank lines are line wraps, not paragraph breaks. Quotes are compared with whitespace
    collapsed, so the result is still verbatim on the page.
    """
    lines = (text or "").split("\n")
    while lines and (not lines[0].strip() or _FURNITURE.fullmatch(lines[0])):
        lines.pop(0)
    while lines and (not lines[-1].strip() or _FURNITURE.fullmatch(lines[-1])):
        lines.pop()
    body = "\n".join(lines)
    filled = sum(1 for line in lines if line.strip())
    if filled >= 4 and len(_ONE_BLANK.findall(body)) >= 0.4 * filled:
        body = _ONE_BLANK.sub("\n", body)
    return body


def _ends(text: str) -> bool:
    return text.rstrip().endswith(_TERMINAL)


def _whole_sentences(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Trim a span that touches the edge of its text mid-sentence back to whole sentences."""
    first = start + len(text[start:end]) - len(text[start:end].lstrip())
    if not text[:first].strip() and not _CAPITAL.match(text[first:first + 3]):
        later = [sp for sp in segment(text) if first < sp[0] < end]
        if not later:
            return None
        start = later[0][0]
    if not text[end:].strip() and not _ends(text[start:end]):
        done = [sp for sp in segment(text) if start <= sp[0] and sp[1] < end and _ends(text[sp[0]:sp[1]])]
        if not done:
            return None
        end = done[-1][1]
    return (start, end) if end > start else None


def _sentence_bounds(text: str, start: int, end: int, limit: int = 1400) -> tuple[int, int]:
    """Widen a span within its text to whole sentences.

    The splitter also breaks at line wraps and list items, so a span can stop at "restore the" while the sentence
    goes on in the next line of the same page.
    """
    spans = segment(text)
    while text[end:].strip() and not _ends(text[start:end]):
        following = next((sp for sp in spans if sp[0] >= end), None)
        if not following or following[1] - start > limit:
            break
        end = following[1]
    first = start + len(text[start:end]) - len(text[start:end].lstrip())
    while text[:first].strip() and not _CAPITAL.match(text[first:first + 3]):
        before = next((sp for sp in reversed(spans) if sp[1] <= first), None)
        if not before or end - before[0] > limit:
            break
        start = first = before[0]
    # Keep the paragraph number with its sentence: "[27] For the following reasons", not "27] For ...".
    if number := re.search(r"\[?\d{1,4}\]\s*$", text[max(0, start - 8):start]):
        start -= len(number.group(0))
    elif start and text[start - 1] in "[(“\"‘":
        start -= 1
    return start, end


def load_pages(conn, passages: list[dict], limit: int = 4) -> dict:
    """Whole pages of the judgments behind deciding passages, with the opinion each page belongs to.

    Read with the evidence, before the answer model runs. Only documents the member already holds a passage of are
    read, in the version that passage comes from.
    """
    out: dict = {}
    for hit in passages:
        key = hit.get("document_id"), hit.get("version_id")
        if key in out or not hit.get("opinion_role") or len(out) >= limit:
            continue
        doc_id, version_id = key
        try:
            row = conn.execute("SELECT body, current_version_id FROM documents WHERE document_id = %s",
                               (doc_id,)).fetchone()
            body = row and row["body"]
            if row and version_id and row["current_version_id"] and version_id != row["current_version_id"]:
                older = conn.execute("SELECT body FROM document_versions WHERE document_id = %s AND version_id = %s "
                                     "AND deleted_at IS NULL", (doc_id, version_id)).fetchone()
                body = older and older["body"]
            if not body or "\f" not in body:
                continue
            chunks = conn.execute(
                "SELECT chunk_id, page_number, opinion_role FROM chunks WHERE document_id = %s "
                "AND NOT COALESCE(is_parent, false) AND (%s::text IS NULL OR version_id = %s) ORDER BY chunk_index",
                (doc_id, version_id, version_id)).fetchall()
        except Exception as exc:  # without pages the excerpt is chosen from the passages alone
            logger.warning("Ask page text unavailable for %s: %s", doc_id, type(exc).__name__)
            continue
        roles: dict[int, set] = {}
        first: dict[tuple[int, str], str] = {}
        previous = None
        for chunk in chunks:
            page = chunk["page_number"]
            if not page:
                continue
            if page not in roles:
                # The top of a page continues the chunk that began on an earlier page.
                roles[page] = {previous} if previous else set()
            roles[page].add(chunk["opinion_role"])
            first.setdefault((page, chunk["opinion_role"]), chunk["chunk_id"])
            previous = chunk["opinion_role"]
        out[key] = {"pages": body.split("\f"), "roles": roles, "chunk": first}
    return out


def closest_excerpt(question: str, passages: list[dict], citations: list[dict], pages: dict | None = None) -> dict | None:
    by_chunk = {p["chunk_id"]: p for p in passages
                if p.get("chunk_id") and p.get("page_number") and p.get("deciding_role") and p.get("text")}
    pages = pages or {}
    units: dict[str, dict] = {}  # what a quote can be taken from: a whole page of one opinion, or else a passage

    def page_unit(hit: dict, page: int) -> dict | None:
        store, role = pages.get((hit["document_id"], hit.get("version_id"))), hit.get("opinion_role")
        if not store or not role or not 1 <= page <= len(store["pages"]) or store["roles"].get(page) != {role}:
            return None
        key = f"{hit['document_id']}|{hit.get('version_id')}|{page}"
        if key not in units:
            meta = {**hit, "page_number": page, "chunk_id": store["chunk"].get((page, role), hit["chunk_id"])}
            units[key] = {"key": key, "hit": meta, "text": _clean(store["pages"][page - 1]), "page": page, "paged": True}
        return units[key]

    for hit in by_chunk.values():
        if page_unit(hit, hit["page_number"]):
            # The pages either side often hold the rest of the reasoning or the order itself.
            page_unit(hit, hit["page_number"] - 1)
            page_unit(hit, hit["page_number"] + 1)
        else:
            units[hit["chunk_id"]] = {"key": hit["chunk_id"], "hit": hit, "text": _clean(hit["text"]),
                                      "page": hit["page_number"], "paged": False}

    def continued(unit: dict, start: int, end: int) -> list[tuple[dict, int, int]] | None:
        """The span as whole sentences, carried onto the next or previous page when a sentence runs over."""
        text = unit["text"]
        start, end = _sentence_bounds(text, start, end)
        parts = [(unit, start, end)]
        first = start + len(text[start:end]) - len(text[start:end].lstrip())
        if not text[:first].strip() and not _CAPITAL.match(text[first:first + 3]):
            prev = unit["paged"] and page_unit(unit["hit"], unit["page"] - 1)
            spans = segment(prev["text"]) if prev else []
            if spans and not _ends(prev["text"][slice(*spans[-1])]):
                parts.insert(0, (prev, spans[-1][0], spans[-1][1]))
            elif trimmed := _whole_sentences(text, start, end):
                parts = [(unit, *trimmed)]
            else:
                return None
        last_unit, s, e = parts[-1]
        if not last_unit["text"][e:].strip() and not _ends(last_unit["text"][s:e]):
            nxt = last_unit["paged"] and page_unit(last_unit["hit"], last_unit["page"] + 1)
            spans = segment(nxt["text"]) if nxt else []
            if spans:
                parts.append((nxt, spans[0][0], spans[0][1]))
            elif trimmed := _whole_sentences(last_unit["text"], s, e):
                parts[-1] = (last_unit, *trimmed)
            else:
                return None
        return parts

    candidates: list[tuple[dict, str, list[tuple[dict, int, int]]]] = []
    seen: set = set()

    def add(unit: dict, start: int, end: int) -> None:
        parts = continued(unit, start, end)
        if not parts:
            return
        sig = tuple((u["key"], s, e) for u, s, e in parts)
        quote = " ".join(" ".join(u["text"][s:e].split()) for u, s, e in parts)
        if sig not in seen and 15 <= len(quote) <= 1400:
            seen.add(sig)
            candidates.append((parts[0][0]["hit"], quote, parts))

    # Consult the spans the claim verifier found and other responsive sentences
    # in the same authorized passages when the writer selected the wrong issue.
    for citation in citations[:8]:
        for unit in list(units.values()):
            hit = unit["hit"]
            if citation.get("document_id") != hit["document_id"] or citation.get("page") != unit["page"]:
                continue
            if location := locate_quote(unit["text"], citation.get("quote") or ""):
                add(unit, location.start, location.end)
                break
    sources = [Source(u["hit"]["document_id"], u["hit"]["document_id"], u["hit"].get("title") or "", u["text"],
                      chunk_id=key, page=u["page"]) for key, u in units.items()]
    nearby = {source.chunk_id: segment(source.text) for source in sources}
    for source, start, end, _ in rank_candidates(question, sources, 16):
        unit = units[source.chunk_id]
        add(unit, start, end)
        # A finding often uses a pronoun or qualifier whose antecedent is in
        # the adjacent sentence. Offer a contiguous extract from that paragraph.
        spans = nearby[source.chunk_id]
        index = spans.index((start, end))
        left = spans[max(0, index - 1)][0]
        right = spans[min(len(spans) - 1, index + 1)][1]
        if right - left <= 850 and "\n\n" not in source.text[left:right]:
            add(unit, left, right)
    if not candidates:
        return None
    if not asks_about_reasoning(question):
        candidates.sort(key=lambda item: passage_role(item[1]) != "Operative order")
    options = [{"id": i, "case": p.get("title") or p["document_id"], "role": p["deciding_role"],
                "ruling": passage_role(quote), "text": quote}
               for i, (p, quote, _) in enumerate(candidates, 1)]
    messages = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": json.dumps({"question": question, "options": options})},
    ]
    try:
        reply = json.loads(_judge(messages))
        choice = reply.get("excerpt") if isinstance(reply, dict) else None
    except Exception as exc:  # The excerpt is withheld when verification is unavailable.
        logger.warning("Ask deciding excerpt verification failed: %s", type(exc).__name__)
        return None
    if type(choice) is not int or not 1 <= choice <= len(candidates):
        return None
    hit, shown, parts = candidates[choice - 1]
    if not names_this_case(question, hit):
        return None
    quotes = [{"page": u["page"], "quote": " ".join(u["text"][s:e].split()),
               "verification": {"verified": True, "start_char": s, "end_char": e}} for u, s, e in parts]
    page = hit["page_number"]
    return {"ref": 1, "doc_id": hit["document_id"], "document_id": hit["document_id"],
            "title": hit.get("title"), "chunk_id": hit["chunk_id"], "page": page,
            "version_id": hit.get("version_id"), "source_role": hit["deciding_role"], "verified": True,
            "support": "supported", "quote": f" {_PAGE_BREAK} ".join(q["quote"] for q in quotes), "display": shown,
            "quotes": quotes}
