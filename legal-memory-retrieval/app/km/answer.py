"""Ask the Firm orchestration: scope → records + passages → cited answer.

    question (+ optional structured scope)
      │
      ├─ resolve scope (explicit / "X: q" prefix / inline code)
      ├─ classify needs (people · overview · matter list)
      ├─ unscoped: resolve matter from identity fields (+ profile vectors)
      │
      ├─ evidence: matter records, team / people, client matter lists,
      │            ranked in-matter passages (or corpus passages if unscoped)
      │
      └─ LLM (JSON, temperature 0) → validate every cited id against the
         evidence → answer | not_found | deterministic records fallback
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterator
from app.db.firm_context import ContextThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx

from app.citation_ids import EVIDENCE_ID
from app.documents.exact_search import described_documents, find_exact_documents, lookup_only, split_named_file
from app.km import ask_answers, decision_quotes, decisions, directory, document_lookup, executed_fields, language, passages as passage_mod, text_matches
from app.km.panel import build_panel, linked_matters, mark_cited
from app.km.evidence import DECISION_CONTEXT_CHARS, evidence_ids, matter_block, pack, person_block
from app.km.intent import asks_about_reasoning, asks_for_holding, classify, decision_topic, normalize_legal_spelling
from app.km.docket import docket_scope_note, pin_docket
from app.km.resolver import resolve_matter
from app.km.scope import MatterRef, ScopeResolution, client_named_in, matters_by_title, resolve_scope

logger = logging.getLogger(__name__)

SYSTEM = """You are Ask the Firm, the knowledge-management desk of a law firm. You answer lawyers' questions about the firm's own matters, documents, clients and people, using ONLY the evidence provided.

Evidence blocks are headed by an id in square brackets:
  [MTR-…] MATTER RECORD — structured matter data (parties, facts, issues, team, documents, deadlines)
  [MEM-…] PERSON — a firm member, their role, office, specialisations and matters
  [DOC-…] passage — text from a document
  CANDIDATE MATTERS — nearest records by name; they may not be what was asked about.

Rules:
1. Use only facts stated in the evidence. Never guess dates, amounts, names or outcomes.
2. Cite every factual sentence inline with the id(s) it came from, e.g. (DOC-E9058749C1) or (MTR-2026-00901) or (MEM-00001). Only cite ids that appear in the evidence.
3. Be direct: answer the question in the first sentence. Then give supporting detail, without restating the key finding. Cite the one document that best states each fact (rule 8 says which); do not add sentences or bullets that only say another document or the matter record repeats the same figure. A question asking for one fact gets a one-sentence key finding and an answer of at most two sentences: where it is stated, and a differing draft if there is one. Use short paragraphs; use "- " bullet lists for lists of people, matters or documents. Keep answers under about 180 words unless the question asks for an overview, a summary or a list.
4. People questions: name each person with their role and role on the matter, citing their MEM id or the matter record.
5. Overview/"explain this" questions: cover what the matter is, the parties, key terms or issues, status, key documents and the team.
6. If the available evidence does not answer any part of the request, use status "not_found". A related matter or a similar file alone does not answer the request. Do not list unrelated records.
7. Use status "insufficient" when the evidence supports part of the information requested. Cite the part it supports and say what remains missing.
8. Documents can disagree: a draft, an execution version, a filed or issued copy. Give the figure from the executed, signed, filed or issued document and cite that document; if a draft differs, say so in one sentence, naming it as the draft.
9. When you refer to a document, name it by its title in words (for example "the Payment and Delivery Record"); the id belongs only in the citation. Cite a document for anything a document states; cite the matter record only for what no document in the evidence states.
10. For questions about what a court or tribunal held, attribute the outcome to the deciding body and cite the passage stating or reporting the decision. A party's submission, contractual clause or draft is evidence of its own contents only. If the available records discuss the issue without establishing a ruling, use status "insufficient" and state only what the relevant source establishes. When outcomes differ, explain which matter and facts each outcome concerns.
11. Refer to a person by name or role. Do not use he, she, him, her, his or hers for a person unless the evidence itself uses that pronoun for them; a name does not tell you a person's pronouns.

Return JSON only (no markdown fences):
{"status": "answered" | "not_found" | "insufficient", "key_finding": "<one or two sentences with citations>", "answer": "<full answer with inline citations>", "citations": ["<every id cited>"]}"""


def _llm(question: str, context: str, scope_note: str) -> tuple[str, str]:
    from app.llm.chat_gateway import chat_complete, chat_configured, preferred_provider, writer_model

    if not chat_configured():
        raise RuntimeError("chat_provider_not_configured")
    model = writer_model()
    user = f"{scope_note}Question: {question}\n\nEvidence:\n{context}"
    result = chat_complete(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        model=model,
        temperature=0.0,
        max_tokens=3000,
        json_mode=True,
        timeout=60.0,
    )
    return str(result.get("content") or ""), model


def _parse(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        try:
            payload = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return payload if isinstance(payload, dict) else None


def _validate(payload: dict, allowed: set[str]) -> dict[str, Any]:
    status = str(payload.get("status") or "answered").lower()
    answer = str(payload.get("answer") or "").strip()
    key = str(payload.get("key_finding") or "").strip()
    listed = payload.get("citations") or []
    if isinstance(listed, str):
        listed = evidence_ids(listed)
    cited = [c for c in [str(x).upper() for x in listed] + evidence_ids(answer) + evidence_ids(key) if c in allowed]
    cited = list(dict.fromkeys(cited))
    invented = [c for c in evidence_ids(answer + " " + key) if c not in allowed]
    return {"status": status, "answer": answer, "key_finding": key, "citations": cited, "invented": invented}


def _matter_label(row: Any) -> str:
    """Firm file number when the row has one. The external reference stays on the matter page."""
    if isinstance(row, dict):
        number = str(row.get("matter_number") or "").strip()
        return number or str(row.get("matter_code") or "")
    number = str(getattr(row, "matter_number", None) or "").strip()
    return number or str(getattr(row, "matter_code", "") or "")


def _fallback(intent, cards: list[dict], people: list[dict], passages: list[dict]) -> tuple[str, str, list[str]]:
    """Deterministic answer from structured records when the LLM is unavailable."""
    parts: list[str] = []
    cited: list[str] = []
    if intent.people:
        for c in cards[:3]:
            if c.get("team"):
                parts.append(f"Team on {c['title']} ({c['matter_id']}):\n" + "\n".join(
                    f"- {t['name']} — {t['role']}{', ' + t['role_on_matter'] if t.get('role_on_matter') else ''} ({t['member_id']})"
                    for t in c["team"]))
                cited += [c["matter_id"]] + [t["member_id"] for t in c["team"]]
        if people and not parts:
            parts.append("Firm members matching the question:\n" + "\n".join(
                f"- {p['name']} — {p['role']}, {p.get('office') or ''} ({p['member_id']})" for p in people))
            cited += [p["member_id"] for p in people]
    for c in cards[:5]:
        line = f"{c['title']} ({c['matter_id']}) — {_matter_label(c)}, client {c.get('client_name')}, status {c.get('status')}."
        if c.get("facts"):
            line += " " + " ".join(c["facts"][:3])
        parts.append(line)
        cited.append(c["matter_id"])
    for h in passages[:3]:
        parts.append(f"{h['title']} ({str(h['document_id']).upper()}): " + " ".join(str(h['text']).split())[:400])
        cited.append(str(h["document_id"]).upper())
    body = "\n\n".join(parts)
    key = parts[0].split("\n")[0] if parts else ""
    return key, body, list(dict.fromkeys(cited))


def _unscoped_passages(conn, question: str, member_id: str | None) -> tuple[list[dict], dict]:
    from app.retrieval.engine import retrieve

    t = time.perf_counter()
    preferred = decisions.decision_passages(conn, question, member_id)
    decision_ms = round((time.perf_counter() - t) * 1000, 1)
    if preferred:
        return preferred, {"decision_ms": decision_ms, "decision_hits": len(preferred)}

    hits, latency = retrieve(conn, question, member_id, k=20)
    rows = [dict(h) for h in hits]
    latency["decision_ms"] = decision_ms
    return passage_mod.rank_passages(question, rows, limit=12, per_doc=3), latency


def _text_lookup(conn, pasted: str, sc: ScopeResolution, member_id: str | None) -> dict | None:
    """The documents carrying a pasted piece of text, when the input is one (not a question, not a matter title)."""
    if any(m.score >= 0.9 for m in matters_by_title(conn, pasted, member_id, limit=1)):
        return None
    found = text_matches.find(
        conn, pasted, member_id, matter_ids=sc.matter_ids if sc.kind in {"matter", "client"} else None,
    )
    # A heading or a quotation often differs by a word from file to file ("the Hon'ble Commission"), so all its
    # words are enough. Any other long sentence counts only when some document has it as written.
    if found and (found["as_written"] or text_matches.is_marked_text(pasted)):
        return found
    return None


def _counted(found: dict) -> str:
    n = found["total"]
    return f"{n:,} document{'' if n == 1 else 's'}"


def _text_lookup_answer(found: dict) -> str:
    if found["as_written"]:
        n = found["as_written"]
        first = f"{n:,} document{'' if n == 1 else 's'} you can open contain{'s' if n == 1 else ''} these words as written."
        if found["total"] > n:
            first += f" {_counted(found)} contain all of the words."
    else:
        first = f"{_counted(found)} you can open contain{'s' if found['total'] == 1 else ''} all of these words."
    return first + " Ask a question about one of them to get an answer."


# Reasons for which the documents containing the question's words are worth showing in place of an answer.
_UNANSWERED = frozenset({"no_matching_matter", "not_supported_by_sources", "no_evidence", "lookup_absent"})


def _deliver(conn, g: "_Gathered", member_id: str | None, result: dict[str, Any]) -> dict[str, Any]:
    """The last step before a result leaves Ask: matches for an unanswered question, then the asker's language."""
    result = _with_text_matches(conn, g, member_id, result)
    if g.asked:
        _end_reads(conn)
        result = language.localise(result, g.asked)
    return result


def _with_text_matches(conn, g: "_Gathered", member_id: str | None, result: dict[str, Any]) -> dict[str, Any]:
    """An unanswered question still lists the documents that contain its words, labelled as matches only."""
    if not result.get("abstained") or result.get("reason") not in _UNANSWERED or not g.q:
        return result
    # Search inside the matters the person chose; a matter Ask guessed may be the wrong one.
    chosen = g.sc.kind in {"matter", "client"} and not g.sc.method.startswith("resolver_")
    try:
        found = text_matches.find(
            conn, g.q, member_id, words=text_matches.content_words(g.q),
            matter_ids=g.sc.matter_ids if chosen else None,
        )
    except Exception as exc:  # the answer stands without the list
        logger.warning("Ask the Firm text matches failed: %s", type(exc).__name__)
        conn.rollback()
        return result
    if found:
        result["text_matches"] = found
        if result.get("status") == "not_found":
            result["answer"] = (f"I couldn’t answer this from the records. {_counted(found)} you can open "
                                f"contain{'s' if found['total'] == 1 else ''} these words.")
    return result


def _scoped_passages(
    conn, question: str, matter_ids: list[str], member_id: str | None,
    *, limit: int = 14, per_doc: int = 4, overview: bool = False,
) -> list[dict]:
    ranked = passage_mod.scoped_passages(
        conn, question, matter_ids, member_id, limit=limit, per_doc=per_doc, overview=overview,
    )
    preferred = decisions.decision_passages(conn, question, member_id, matter_ids=matter_ids)
    return decisions.merge_decision_passages(preferred, ranked, limit=limit, per_doc=per_doc)


def _refs_from_candidates(cands: list[dict]) -> list[MatterRef]:
    return [
        MatterRef(**{k: c.get(k) for k in ("matter_id", "matter_code", "title", "client_name", "opposing_party", "practice_area", "status")},
                  method="resolver", score=float(c.get("score") or 0))
        for c in cands
    ]


@dataclass
class _Gathered:
    """Everything the answer step needs, produced by ``gather_evidence``."""

    base: dict[str, Any]
    timings: dict[str, Any]
    t0: float
    q: str
    sc: ScopeResolution
    intent: Any
    cards: list[dict] = field(default_factory=list)
    people: list[dict] = field(default_factory=list)
    passages: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    compact: bool = False
    done: bool = False  # the base is already the final result (no evidence / unknown scope)
    panel: dict[str, Any] | None = None
    docket_note: str = ""
    check_holding: bool = False
    lookup: document_lookup.Purpose | None = None
    lookup_statuses: dict[str, str] = field(default_factory=dict)
    pages: dict = field(default_factory=dict)  # whole judgment pages behind the deciding passages
    asked: language.Question | None = None  # set when the question was not in English

    @property
    def check_fact(self) -> bool:
        from app.config import settings

        return bool(settings.ask_document_navigation_enabled and self.sc.kind == "matter" and not self.check_holding
                    and not (self.intent.people or self.intent.overview or self.intent.matter_list)
                    and _RECORD_FIELD.search(self.q))

    def panel_people(self) -> list[dict]:
        """Panel people not already in the context as a person record or a matter team."""
        known = {p["member_id"] for p in self.people} | {t["member_id"] for c in self.cards for t in c.get("team") or []}
        return [p for p in (self.panel or {}).get("people") or [] if p["member_id"] not in known]

    def context(self) -> tuple[str, set[str], str]:
        if self.check_holding:
            context, allowed = pack([], [], [h for h in self.passages if h.get("deciding_role")], [],
                                    budget_chars=DECISION_CONTEXT_CHARS)
        else:
            context, allowed = pack(self.cards, self.people, self.passages, self.candidates,
                                    compact_cards=self.compact, budget_chars=16000)
        extra = [] if self.check_holding else self.panel_people()
        if extra:
            # Lets the answer name who worked on the matters behind the evidence, with a record citation.
            context += "\n\nPEOPLE CONNECTED TO THESE MATTERS AND DOCUMENTS:\n" + "\n".join(
                f"[{p['member_id']}] {p['name']}, {p['role']} — {p['why']}" for p in extra)
            allowed |= {p["member_id"].upper() for p in extra}
        note = ""
        if self.docket_note:
            note = self.docket_note
        elif self.sc.matters:
            note = f"The user scoped this question to: {self.sc.label} ({', '.join(self.sc.matter_ids[:12])}).\n"
        if _RELATIVE_TO_TODAY.search(self.q):
            today = date.today()
            note += (f"Today is {today.day} {today:%B %Y}. Upcoming or next means dated today or later; "
                     "earlier dates are past and must be described as past.\n")
        if self.check_fact:
            note += _DIRECT_FACT_NOTE
        if self.check_holding:
            note += (
                _DIRECT_RULING_NOTE +
                "Use only the labeled source passages and attribute each statement to its speaker. "
                "For a holding, state what the court actually decided on the requested issue. "
                "A rule, submission, separate opinion or an account of another court cannot establish the holding. "
                "When asked about a separate opinion, report that author's view and distinguish it from the holding. "
                "Cite the exact wording that addresses the question. Abstain if the evidence cannot establish it.\n"
            )
            if asks_about_reasoning(self.q):
                note += "Cite the deciding body's answer to the requested evidence or reasoning. A general disposition is insufficient.\n"
            else:
                note += "When the Operative order addresses the question, cite its disposition first and quote its wording.\n"
        return context, allowed, note


def _new_base(raw_question: str, timings: dict[str, Any]) -> dict[str, Any]:
    from app.config import settings

    return {
        "deciding_passages_enabled": settings.ask_deciding_passages_enabled,
        "document_navigation_enabled": settings.ask_document_navigation_enabled,
        "query": raw_question, "answer": "", "key_finding": "", "citations": [], "abstained": True,
        "reason": "no_evidence", "provider": "none", "hits": [], "people": [], "matter_cards": [],
        "resolved_scope": None, "resolution": None, "km_intent": None, "latency_ms": timings,
        "panel": None, "answer_version": ANSWER_VERSION,
    }


def gather_evidence(
    conn,
    question: str,
    member_id: str | None,
    scope: dict[str, str] | None = None,
) -> _Gathered:
    """Put the question into English when it is not, then collect its evidence."""
    asked = language.understand(question, names=lambda: language.known_names(conn, member_id))
    g = _gather(conn, asked, member_id, scope)
    if asked.ms:
        g.timings["understand_ms"] = asked.ms
    if asked.language:
        g.asked = asked
    return g


def _gather(
    conn,
    asked: language.Question,
    member_id: str | None,
    scope: dict[str, str] | None,
) -> _Gathered:
    """Resolve scope and intent, then collect records and passages (no answer model)."""
    from app.config import settings

    t0 = time.perf_counter()
    timings: dict[str, Any] = {}
    raw_question = asked.english
    base = _new_base(asked.asked, timings)
    if not raw_question:
        return _Gathered(base, timings, t0, "", ScopeResolution(question=""), classify(""), done=True)

    t = time.perf_counter()
    sc: ScopeResolution = resolve_scope(conn, raw_question, scope, member_id)
    q = normalize_legal_spelling(sc.question or raw_question)
    intent = classify(q, scoped=bool(sc.matters))
    timings["scope_ms"] = round((time.perf_counter() - t) * 1000, 1)
    base["km_intent"] = intent.to_dict()

    if sc.unresolved:
        base.update(
            reason="scope_not_found",
            abstained=True,
            answer=f"No matter or client matching “{sc.label}” is available in the records you can access.",
            resolved_scope=sc.to_dict(),
        )
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return _Gathered(base, timings, t0, q, sc, intent, done=True)

    if _SMALL_TALK.fullmatch(raw_question):
        thanks = bool(re.search(r"\b(?:thanks|thank\s+you|thx|ty|cheers)\b", raw_question, re.I))
        base.update(answer=("You're welcome. " if thanks else "Hello. ") + _SMALL_TALK_REPLY, abstained=False,
                    reason="small_talk", status="answered", provider="records")
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return _Gathered(base, timings, t0, q, sc, intent, done=True)

    if sc.kind == "none" and (counted := _MATTER_COUNT.search(raw_question)):
        answer, panel = _matter_counts(conn, member_id, (counted.group("status") or counted.group("status2") or "").lower())
        base.update(answer=answer, abstained=False, reason="matter_counts", status="answered", provider="records",
                    panel=panel)
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return _Gathered(base, timings, t0, q, sc, intent, done=True, panel=panel)

    started = time.perf_counter()
    # Titles and pasted text are literal: look for what was typed, not its translation.
    typed = asked.asked if asked.language else sc.question or raw_question
    named, wanted = split_named_file(typed)
    if named and asked.language:
        # The request after the file name is answered in English like the rest of the question.
        wanted = split_named_file(raw_question)[1] or wanted
    scope_ids = sc.matter_ids if sc.kind in {"matter", "client"} else None
    exact = find_exact_documents(conn, named or typed, member_id, matter_ids=scope_ids,
                                 allow_lookup_phrase=named is None)
    if not exact and named is None:
        exact = described_documents(conn, typed, member_id)
    timings["exact_document_ms"] = round((time.perf_counter() - started) * 1000, 1)
    if exact and named and not lookup_only(wanted) and len(exact) == 1:
        # The question names one file and asks something of it: answer from that file's own text.
        doc = exact[0]
        sc = ScopeResolution(question=q, kind="matter", method="named_file", label=str(doc.get("matter_title") or doc["matter_label"]),
                             matters=[MatterRef(matter_id=doc["matter_id"], matter_code=str(doc.get("matter_code") or ""),
                                                title=str(doc.get("matter_title") or ""))])
        q = normalize_legal_spelling(f"{wanted} (about the document “{doc['title']}”)")
        started = time.perf_counter()
        passages = passage_mod.document_passages(conn, wanted, doc["document_id"], member_id)
        timings["named_file_ms"] = round((time.perf_counter() - started) * 1000, 1)
        if passages:
            base["named_document"] = {k: doc.get(k) for k in ("document_id", "title", "matter_id", "matter_title")}
            cards = directory.matter_cards(conn, [doc["matter_id"]], member_id)
            panel = build_panel(conn, member_id=member_id, scope_ids=[doc["matter_id"]], cards=cards,
                                passages=passages, candidates=[], experts=[], people_first=False)
            timings["panel_ms"] = panel.pop("ms", None)
            base.update(resolved_scope=sc.to_dict(), matter_cards=[_card_summary(c) for c in cards], hits=passages,
                        panel=panel, people=[])
            return _Gathered(base, timings, t0, q, sc, intent, cards=cards, passages=passages, panel=panel)
    if exact:
        # A complete title, document id or number is a lookup. Return the actual
        # file records even when extracted text is still unavailable.
        ambiguous = len(exact) > 1
        panel = {"matters": [], "people": [], "documents": [
            {**row, "cited": False,
             "why": {"number": "Exact document number", "id": "Exact document id",
                     "described": "Title matches your description"}.get(row["match_kind"], "Exact title")}
            for row in exact
        ]}
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        if ambiguous and len({row["title"] for row in exact}) > 1:
            files = "\n".join(f"- {row['title']} ({row.get('matter_title') or row['matter_label']})" for row in exact)
            answer = f"{len(exact)} files match:\n{files}\n\nOpen the one you mean below."
        elif ambiguous:
            copies = "\n".join(f"- {row.get('matter_title') or row['matter_label']} ({row['matter_label']})" for row in exact)
            answer = (f"“{exact[0]['title']}” is filed on {len(exact)} matters:\n{copies}\n\n"
                      "Open the copy you mean below, or name the matter in your question.")
        else:
            answer = (f"Found “{exact[0]['title']}” on {exact[0].get('matter_title') or exact[0]['matter_label']}. "
                      "Open it below, or ask a question about it.")
        base.update(
            answer=answer, abstained=False, reason="exact_document", status="answered", provider="records",
            resolved_scope=sc.to_dict() if sc.matters else None, hits=exact, panel=panel,
        )
        return _Gathered(base, timings, t0, q, sc, intent, done=True, panel=panel)
    if named and _DOCUMENT_ID_ONLY.fullmatch(named):
        base.update(reason="document_not_found", abstained=True, status="not_found",
                    answer=f"No document {named} is available in the records you can open.")
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return _Gathered(base, timings, t0, q, sc, intent, done=True)

    pasted = text_matches.pasted_text(typed)
    if pasted:
        started = time.perf_counter()
        found = _text_lookup(conn, pasted, sc, member_id)
        timings["text_lookup_ms"] = round((time.perf_counter() - started) * 1000, 1)
        if found:
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            base.update(
                answer=_text_lookup_answer(found), abstained=False, reason="text_lookup", status="answered",
                provider="records", resolved_scope=sc.to_dict() if sc.matters else None, text_matches=found,
            )
            return _Gathered(base, timings, t0, q, sc, intent, done=True)

    if settings.ask_document_navigation_enabled and sc.kind == "matter" and len(sc.matter_ids) == 1:
        started = time.perf_counter()
        executed = executed_fields.lookup(conn, q, member_id, sc.matter_ids[0], matter_title=sc.matters[0].title)
        if executed:
            value, citation, hit = executed
            panel = build_panel(conn, member_id=member_id, scope_ids=sc.matter_ids, cards=[], passages=[hit],
                                candidates=[], experts=[], people_first=False)
            panel.pop("ms")
            mark_cited(panel, {hit["document_id"]})
            display = re.sub(r"([\\\[\]*_`<>])", r"\\\1", value)
            base.update(
                key_finding=f"{display} [1]", status="answered", abstained=False,
                reason="verified_executed_field", provider="records", resolved_scope=sc.to_dict(),
                citations=[hit["document_id"]], span_citations=[citation], hits=[hit], panel=panel,
            )
            timings["executed_field_ms"] = round((time.perf_counter() - started) * 1000, 1)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return _Gathered(base, timings, t0, q, sc, intent, done=True, panel=panel)

        match = _LINK_LOOKUP.fullmatch(q) or _RELATED_LOOKUP.fullmatch(q)
        anchor = sc.matters[0]
        references = {str(value).casefold() for value in
                      (anchor.title, anchor.matter_code, anchor.matter_id, anchor.matter_number) if value}
        if match and match["anchor"].rstrip(". ").casefold() in references | {"this matter", "this case"}:
            kind = match["relation"].casefold()
            relation = next(value for prefix, value in _TYPED_LINKS if kind.startswith(prefix))
            links = linked_matters(conn, sc.matter_ids[0], member_id, relation)
            panel = {"matters": links, "people": [], "documents": []} if links else None
            base.update(
                answer="Open the linked matters below." if links else "No matching link in the records you can access.",
                abstained=not links, reason="recorded_relationship", status="answered" if links else "not_found",
                provider="records", resolved_scope=sc.to_dict(), panel=panel,
            )
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return _Gathered(base, timings, t0, q, sc, intent, done=True, panel=panel)

    cards: list[dict] = []
    people: list[dict] = []
    passages: list[dict] = []
    candidates: list[dict] = []
    compact = False
    resolution = None
    engine_latency: dict = {}
    docket_note = ""

    t = time.perf_counter()
    if sc.kind == "matter":
        cards = directory.matter_cards(conn, sc.matter_ids[:3], member_id)
        passages = _scoped_passages(conn, q, sc.matter_ids[:3], member_id, overview=intent.overview)
    elif sc.kind == "client":
        compact = True
        cards = directory.matter_cards(conn, sc.matter_ids[:12], member_id, max_docs=5)
        if not intent.matter_list and not intent.overview:
            passages = _scoped_passages(conn, q, sc.matter_ids[:12], member_id, limit=10, per_doc=2)
    if sc.kind == "none" and intent.matter_list:
        # "which matters have we handled for Greece?" → every matter for that client.
        client_matters, client = client_named_in(conn, q, member_id)
        if client_matters:
            sc = ScopeResolution(question=q, kind="client", method="named_client", label=client,
                                 matters=client_matters)
            compact = True
            cards = directory.matter_cards(conn, sc.matter_ids[:25], member_id, max_docs=3)
    if sc.kind not in {"matter", "client"}:
        # Proceeding numbers pin before the stem resolver so a copy of the same
        # filing on another matter cannot widen the evidence.
        titled, copies, docket = pin_docket(conn, q, member_id)
        if titled and docket:
            pinned = titled[0]
            sc = ScopeResolution(
                question=q, kind="matter", method="docket", label=_matter_label(pinned),
                matters=[pinned],
            )
            docket_note = docket_scope_note(docket, pinned, copies)
            cards = directory.matter_cards(conn, [pinned.matter_id], member_id)
            passages = _scoped_passages(
                conn, q, [pinned.matter_id], member_id, overview=intent.overview,
            )
            timings["docket_ms"] = round((time.perf_counter() - t) * 1000, 1)
            base["docket"] = docket.label
            if copies:
                base["docket_copies"] = [
                    {"matter_id": c.matter_id, "matter_code": c.matter_code, "title": c.title}
                    for c in copies
                ]
        else:
            resolution = resolve_matter(conn, q, member_id)
            timings["resolver_ms"] = round((time.perf_counter() - t) * 1000, 1)
            about_record = _mentions_matter(q) or bool(_SECOND_QUESTION.search(q))
            if (compared := _compared_matters(q, resolution.candidates)):
                # "compare X's minutes with Y's": every matter named, not only the best match.
                resolution.resolved = compared
            if resolution.resolved and not (intent.people and not about_record):
                ids = [c["matter_id"] for c in resolution.resolved]
                sc = ScopeResolution(question=q, kind="matter", method=f"resolver_{resolution.method}",
                                     matters=_refs_from_candidates(resolution.resolved),
                                     label=", ".join(_matter_label(c) for c in resolution.resolved))
                cards = directory.matter_cards(conn, ids, member_id)
                passages = _scoped_passages(conn, q, ids, member_id, overview=intent.overview)
            else:
                if intent.matter_list:
                    strong = [c for c in resolution.candidates if c["score"] >= 0.35][:10]
                    if strong:
                        compact = True
                        cards = directory.matter_cards(conn, [c["matter_id"] for c in strong], member_id, max_docs=3)
                if not intent.people or about_record:
                    passages, engine_latency = _unscoped_passages(conn, q, member_id)
                    eng_scope = engine_latency.get("matter_scope") if isinstance(engine_latency.get("matter_scope"), dict) else {}
                    eng_ids = list(eng_scope.get("matter_ids") or [])
                    if not cards and 1 <= len(eng_ids) <= 2:
                        cards = directory.matter_cards(conn, eng_ids, member_id)
                if not cards and intent.people and resolution.method == "ambiguous":
                    # "who led X?" with near-tied matters: show each candidate's team.
                    close = [c for c in resolution.candidates if c["score"] >= resolution.top_score - 0.15][:3]
                    cards = directory.matter_cards(conn, [c["matter_id"] for c in close], member_id, max_docs=3)
                if not cards:
                    candidates = [c for c in resolution.candidates if c["score"] >= 0.2][:5]
    if sc.matters and _LISTS_DOCUMENTS.search(q) and not _ASKS_CONTENT.search(q):
        listing = _document_listing(conn, sc, cards, member_id)
        if listing is not None:
            answer, panel = listing
            base.update(answer=answer, abstained=False, reason="matter_documents", status="answered", provider="records",
                        resolved_scope=sc.to_dict(), panel=panel)
            timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return _Gathered(base, timings, t0, q, sc, intent, done=True, panel=panel, cards=cards)
    purpose = document_lookup.requested_purpose(q) if settings.ask_document_navigation_enabled else None
    if purpose:
        started = time.perf_counter()
        ranked, statuses = document_lookup.candidates(conn, q, member_id, purpose, sc.matter_ids, passages)
        timings["lookup_candidates_ms"] = round((time.perf_counter() - started) * 1000, 1)
        panel = build_panel(conn, member_id=member_id, scope_ids=sc.matter_ids[:12], cards=[], passages=ranked,
                            candidates=[], experts=[], people_first=False)
        base["resolved_scope"] = sc.to_dict() if sc.matters else None
        return _Gathered(base, timings, t0, q, sc, intent, passages=ranked, panel=panel,
                         lookup=purpose, lookup_statuses=statuses)

    check_holding = False
    judgment_pages: dict = {}
    if settings.ask_deciding_passages_enabled and not intent.people and not intent.matter_list:
        started = time.perf_counter()
        decisive, requested = decisions.opinion_passages(conn, q, member_id, passages)
        legacy = asks_for_holding(q)
        if not requested and legacy:
            decisive = decisions.deciding_passages(conn, q, member_id, passages)
        check_holding = requested or legacy
        if check_holding:
            timings["deciding_passages_ms"] = round((time.perf_counter() - started) * 1000, 1)
            base["holding_checked"] = True
            if not decisive:
                base.update(resolved_scope=sc.to_dict() if sc.matters else None)
                _withhold_ruling(base)
                timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return _Gathered(base, timings, t0, q, sc, intent, done=True, check_holding=True)
            passages = decisive
            started = time.perf_counter()
            judgment_pages = decision_quotes.load_pages(conn, passages)
            timings["judgment_pages_ms"] = round((time.perf_counter() - started) * 1000, 1)
    if intent.people and sc.kind != "matter":
        people = directory.people_search(conn, q, member_id)
    timings["evidence_ms"] = round((time.perf_counter() - t) * 1000, 1)
    # A question about one matter's facts is answered by that matter's team; firm-wide specialists are added only
    # when no matter was settled.
    experts = people if intent.people else [] if cards else [
        p for p in directory.people_search(conn, q, member_id, limit=3) if p["score"] >= 1.0
    ]
    panel = build_panel(
        conn, member_id=member_id, scope_ids=[c["matter_id"] for c in cards] or sc.matter_ids[:12],
        cards=cards, passages=passages, candidates=(resolution.candidates if resolution else []),
        experts=experts, people_first=intent.people and sc.kind != "matter",
        wants_similar=bool(_SIMILAR_RE.search(q)),
    )
    timings["panel_ms"] = panel.pop("ms")
    timings["engine"] = {
        k: engine_latency[k] for k in ("intent", "matter_scope_ms", "parallel_wall_ms", "scoped", "cache",
                                      "channel_timeouts", "decision_ms", "decision_hits")
        if k in engine_latency
    }

    base["resolved_scope"] = sc.to_dict() if sc.matters else None
    base["resolution"] = resolution.to_dict() if resolution else None
    base["people"] = people
    base["matter_cards"] = [_card_summary(c) for c in cards]
    base["hits"] = passages
    base["panel"] = panel

    g = _Gathered(
        base, timings, t0, q, sc, intent, cards, people, passages, candidates, compact,
        panel=panel, docket_note=docket_note, check_holding=check_holding, pages=judgment_pages,
    )
    if not (cards or people or passages or candidates or panel["matters"] or panel["people"]):
        # Said in words: an empty answer showed as a blank card with no status.
        base.update(reason="no_evidence", abstained=True, status="not_found",
                    answer="Nothing in the records you can open matches this. Try naming a matter, client, person or document.")
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        g.done = True
    return g



def _grounding_sources(g: "_Gathered"):
    from app.grounding import Source

    sources = [
        Source(key=str(h["document_id"]).upper(), document_id=str(h["document_id"]).upper(),
               title=str(h.get("title") or h["document_id"]), text=str(h.get("text") or ""),
               chunk_id=h.get("chunk_id"), page=h.get("page_number"),
               source_role=h.get("deciding_role"))
        for h in g.passages if h.get("text") and (not g.check_holding or h.get("deciding_role"))
    ]
    if g.check_holding:
        return sources
    sources += [Source(key=c["matter_id"], document_id=None, title=c["title"], text=matter_block(c))
                for c in g.cards]
    sources += [Source(key=p["member_id"], document_id=None, title=p["name"], text=person_block(p))
                for p in g.people]
    sources += [Source(key=p["member_id"], document_id=None, title=p["name"],
                       text=f"[{p['member_id']}] PERSON — {p['name']}, {p['role']}. {p['why']}.")
                for p in g.panel_people()]
    return sources


_FULL_TEXT_BUDGET = 400_000


def _full_documents(g: "_Gathered", conn: Any) -> list:
    """Whole documents of the matters in scope, for checking "the records do not contain X"."""
    from app.chat.tools.document_tools import fetch_document_pages, paged_text
    from app.grounding import Source

    if conn is None:
        return []
    wanted: dict[str, str] = {}
    for c in g.cards:
        for d in c.get("documents") or []:
            wanted.setdefault(str(d["document_id"]).upper(), str(d.get("title") or d["document_id"]))
    for h in g.passages:
        wanted.setdefault(str(h["document_id"]).upper(), str(h.get("title") or h["document_id"]))
    out, used = [], 0
    for doc_id, title in list(wanted.items())[:25]:
        try:
            text = paged_text(fetch_document_pages(conn, doc_id))
        except Exception as exc:  # a document that cannot be read is simply not searched
            logger.debug("full text unavailable for %s: %s", doc_id, exc)
            continue
        if used + len(text) > _FULL_TEXT_BUDGET:
            break
        used += len(text)
        out.append(Source(key=doc_id, document_id=doc_id, title=title, text=text))
    return out


def _ground(g: "_Gathered", base: dict[str, Any], conn: Any = None) -> None:
    """Check every sentence of the answer against the evidence and rewrite it.

    Sentences whose cited text does not support them are removed; document citations
    become [n] markers pointing at verified spans (``span_citations``).
    """
    from app.grounding import ground_answer, verifier_llms

    t = time.perf_counter()
    sources = _grounding_sources(g)
    full = sources if g.check_holding else _full_documents(g, conn) or sources
    llm = verifier_llms()
    # The key finding and the body are independent checks; run them side by side.
    with ThreadPoolExecutor(max_workers=2) as pool:
        key_job = pool.submit(ground_answer, base.get("key_finding") or "", ref_style="ids",
                              cited_keys=lambda u: u.refs, offered_quotes=lambda u: [], sources=sources,
                              llm=llm, removed_note=False, empty_message=None, full_sources=full)
        # No empty_message here: with a checked key finding above it, an emptied body must not announce that the
        # records "do not contain a supported answer". The wording for a withheld answer is chosen below.
        body_job = pool.submit(ground_answer, base.get("answer") or "", ref_style="ids",
                               cited_keys=lambda u: u.refs, offered_quotes=lambda u: [], sources=sources,
                               llm=llm, removed_note=False, empty_message=None, full_sources=full)
        key, body = key_job.result(), body_job.result()
    # One numbering for the page: the key finding's citations come first, and a passage the body cites again keeps
    # the number it already has (the same words under [1] and [3] read as two sources).
    spans = list(key.citations)
    known = {_span_key(c): c["ref"] for c in spans}
    renum: dict[int, int] = {}
    for c in body.citations:
        sig = _span_key(c)
        if sig not in known:
            known[sig] = len(spans) + 1
            spans.append({**c, "ref": known[sig]})
        renum[c["ref"]] = known[sig]
    versions = {(h["document_id"], h.get("chunk_id")): h["version_id"]
                for h in g.passages if h.get("chunk_id") and h.get("version_id")}
    for span in spans:
        version = versions.get((span.get("document_id"), span.get("chunk_id")))
        if version:
            span["version_id"] = version
    answer = re.sub(r"\[(\d{1,3})\]", lambda m: f"[{renum.get(int(m.group(1)), int(m.group(1)))}]", body.text)
    answer = re.sub(r"(\[\d{1,3}\])(?:\s*\1)+", r"\1", answer)  # "[1] [1]" after merging
    report = body.report()
    for k in ("checked", "supported", "partial", "contradicted", "unverified", "removed"):
        report[k] = report.get(k, 0) + key.report().get(k, 0)
    report["removed_statements"] = key.removed + body.removed
    report["claims"] = key.report()["claims"] + report["claims"]
    kept = report["supported"] + report["partial"]
    base.update(answer=answer, key_finding=key.text, span_citations=spans, grounding=report)
    if report["checked"] and not kept and report.get("unverified"):
        # The checker gave no verdict on some or all of it and nothing was confirmed: say that, rather than blame the
        # records (plan 27, F-50). Some statements may have been ruled unsupported, but that is not the whole story.
        base.update(abstained=True, reason="verifier_unavailable", status="unverified",
                    answer="The answer could not be checked against the sources just now, so it is not shown.")
    elif report["checked"] and not kept:
        base.update(abstained=True, reason="not_supported_by_sources", status="insufficient",
                    answer="The records you can access do not contain a supported answer to this question.")
    elif report.get("unverified"):
        # Part of the answer was confirmed and part never got a verdict. What is shown is checked; the rest is
        # withheld, and the answer is not stored so that asking again checks it again (see answers._withheld).
        report["incomplete"] = True
    g.timings["grounding_ms"] = round((time.perf_counter() - t) * 1000, 1)
    g.timings["grounding"] = {"key": key.timings, "body": body.timings}


# Bumped when a stored answer would show something the current pipeline no longer shows (plan 37: whole-table
# quotes, citations to removed statements, runners-up in the panel; 38: a writer's "STATUS:" label shown as the
# answer). Asking an older stored answer's question again runs it afresh instead of replaying it.
ANSWER_VERSION = 47
_SIMILAR_RE = re.compile(r"\b(?:similar|comparable|analogous|precedents?|like (?:this|that|it)|other matters)\b", re.I)
_RECORD_FIELD = re.compile(
    r"\b(?:amount|rate|price|period|deadline|date|threshold|cap|fee|notice|value|percentage|interest|"
    r"deposit|bond|penalty|ceiling|limit|term)s?\b", re.I,
)
_DIRECT_FACT_NOTE = (
    "Answer only the requested fields. For each one, identify the source words that give this exact field's value. "
    "A value for a different field is no evidence, even in the same document. If none of the requested values is "
    "stated, use not_found and omit citations. If only some are stated, use insufficient, give those values "
    "with citations and name the missing fields.\n"
)
# "Upcoming", "next", "overdue": the writer must know today's date to answer these.
_RELATIVE_TO_TODAY = re.compile(r"\b(?:upcoming|next|overdue|coming|soon|today|this (?:week|month|year)|still open)\b", re.I)
_DIRECT_RULING_NOTE = (
    "Answer the specific issue and use the opinion labels to attribute it. Anchor the key finding in a short "
    "verbatim passage that states the requested disposition or reasoning. Distinguish the present decision "
    "from an earlier decision it quotes. Omit secondary details unless the question asks for them.\n"
)
_LINK_LOOKUP = re.compile(
    r"(?:(?:which|what)\s+(?:matters?\s+|cases?\s+)?(?:is|are)\s+(?:(?:linked|recorded)\s+as\s+)?"
    r"|(?:find|show(?:\s+me)?|list|open)\s+)(?:an?\s+|the\s+|our\s+)?"
    r"(?P<relation>precedents?\s+for|follow[ -]ups?(?:\s+matters?)?\s+(?:to|for))\s+"
    r"(?P<anchor>[^?!]+)[?!.]?",
    re.I,
)
_RELATED_LOOKUP = re.compile(
    r"(?:matters?\s+|(?:which|what)\s+(?:matters?|cases?)\s+(?:is|are)\s+)related\s+to\s+"
    r"(?P<anchor>[^?!]+?)\s+(?P<relation>with\s+(?:the\s+)?same\s+client|on\s+similar\s+facts)[?!.]?",
    re.I,
)
# "Who led X, and what did we advise?": the second part asks about the record, not only about people.
# A greeting or thanks on its own asks nothing of the records: searching them for "hi" quoted an engagement letter.
_SMALL_TALK = re.compile(
    r"(?:(?:hi|hii+|hello|hey|hiya|yo|good\s+(?:morning|afternoon|evening)|thanks|thank\s+you|thx|ty|ok(?:ay)?|cool|great|"
    r"bye|goodbye|cheers)(?:\s+(?:there|all|team|so\s+much|a\s+lot))?[\s!.,?]*)+",
    re.I,
)
_SMALL_TALK_REPLY = ("Ask me anything about the firm's matters, documents and people, for example "
                     "“Who leads the Fjordwind matter?” or paste a file name and ask what it says.")
_DOCUMENT_ID_ONLY = re.compile(r"DOC-[0-9A-F]{6,16}", re.I)

# "list all documents on the side letter matter", "build a table of all the docs related to Quartz": the answer is the
# matter's file list from its records, not the two or three documents whose passages ranked highest.
_LISTS_DOCUMENTS = re.compile(
    r"\b(?:list|show|table|tabulate|enumerate|index|inventory|what\s+are|which\s+are|give\s+me|all)\b[^?.]{0,60}?"
    r"\b(?:documents?|docs|files|papers|filings)\b",
    re.I,
)
_ASKS_CONTENT = re.compile(r"\b(?:say|says|said|mention|mentions|state|states|discuss|about\s+(?:the\s+)?(?!this|that|it\b))\b", re.I)
_LISTED_DOCUMENTS = 60

# "compare the minutes of Ridgepath and Pacific", "Quartz versus Fjordwind": more than one matter is asked about.
_COMPARES = re.compile(r"\b(?:compare|comparison|contrast|versus|vs\.?|v\.?|differ(?:ence|ent|s)?|both|between|each\s+of)\b", re.I)
_SHORT_NAME_STOP = frozenset("the a an of and for in on re matter case project fund".split())


def _short_names(candidate: dict) -> set[str]:
    """Words a person uses for a matter: the part of its title before the dash, and the client's first word."""
    names = set()
    title = str(candidate.get("title") or "")
    head = re.split(r"\s+[—–-]\s+", title, maxsplit=1)[0]
    if head and head != title:
        names.add(head.lower())
    client = str(candidate.get("client_name") or "").split()
    if client and client[0].lower() not in _SHORT_NAME_STOP and len(client[0]) > 2:
        names.add(client[0].lower().strip(",."))
    return {n for n in names if len(n) > 2}


def _compared_matters(question: str, candidates: list[dict], limit: int = 4) -> list[dict]:
    """The matters a comparison names (two or more), else []."""
    if not _COMPARES.search(question):
        return []
    text = question.lower()
    named = [c for c in candidates
             if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in _short_names(c))]
    unique = list({c["matter_id"]: c for c in named}.values())
    return unique[:limit] if len(unique) >= 2 else []

# "how many matters do we have open?", "number of active matters": a count over the matter records.
_MATTER_COUNT = re.compile(
    r"\b(?:how\s+many|number\s+of|count(?:\s+of)?|total)\s+(?:(?P<status>open|active|closed|pending|live|current)\s+)?"
    r"(?:matters|cases|files)\b(?:[^?]{0,40}?\b(?P<status2>open|active|closed|pending|live))?",
    re.I,
)
_OPEN_STATUSES = {"open", "active", "live", "current", "pending"}


def _matter_counts(conn, member_id: str | None, status: str) -> tuple[str, dict]:
    """How many matters the member can open, by status; the asked status first, with its matters listed."""
    from app.km.scope import ACL_SQL, _fetch

    rows = _fetch(conn, f"""
        SELECT m.matter_id, m.matter_code, m.title, m.status, m.practice_area, cl.name AS client_name, m.opened_date
        FROM matters m JOIN clients cl ON cl.client_id = m.client_id JOIN permissions p ON p.matter_id = m.matter_id
        WHERE {ACL_SQL} ORDER BY m.opened_date DESC NULLS LAST, m.matter_id""", {"member_id": member_id})
    by_status: dict[str, int] = {}
    for r in rows:
        key = str(r.get("status") or "Unknown")
        by_status[key] = by_status.get(key, 0) + 1
    wanted_open = status in _OPEN_STATUSES
    if status == "closed":
        picked = [r for r in rows if str(r.get("status") or "").lower() == "closed"]
    elif wanted_open:
        picked = [r for r in rows if str(r.get("status") or "").lower() not in {"closed", "archived"}]
    else:
        picked = rows
    label = "closed" if status == "closed" else "open" if wanted_open else ""
    lines = [f"You can open {len(rows)} matter{'s' if len(rows) != 1 else ''}"
             + (f"; {len(picked)} of them {'are' if len(picked) != 1 else 'is'} {label}." if label else ".")]
    lines.append("By status: " + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items(), key=lambda kv: -kv[1])) + ".")
    shown = picked[:25]
    if shown:
        lines += ["", "| Matter | Client | Practice area | Status |", "|---|---|---|---|"]
        lines += [f"| {str(r['title']).replace('|', '/')} | {str(r.get('client_name') or '').replace('|', '/')} | "
                  f"{r.get('practice_area') or ''} | {r.get('status') or ''} |" for r in shown]
        if len(picked) > len(shown):
            lines.append(f"\n{len(picked) - len(shown)} more are on the Matters page.")
    panel = {"matters": [{k: r.get(k) for k in ("matter_id", "matter_code", "title", "client_name", "status")}
                         for r in shown], "people": [], "documents": []}
    return "\n".join(lines), panel


def _document_listing(conn, sc: ScopeResolution, cards: list[dict], member_id: str | None) -> tuple[str, dict] | None:
    """Every document the member can open on the scoped matters (at most five matters), as a table."""
    ids = sc.matter_ids[:5]
    if len(sc.matter_ids) > 5:
        return None
    cards = [c for c in cards if c["matter_id"] in ids] or []
    if {c["matter_id"] for c in cards} != set(ids):
        cards = directory.matter_cards(conn, ids, member_id, max_docs=_LISTED_DOCUMENTS)
    elif any(c.get("document_count", 0) > len(c.get("documents") or []) for c in cards):
        cards = directory.matter_cards(conn, ids, member_id, max_docs=_LISTED_DOCUMENTS)
    if not cards:
        return None
    several = len(cards) > 1
    head = "| # |" + (" Matter |" if several else "") + " Document | Type | Date |"
    lines = [head, "|---|" + ("---|" if several else "") + "---|---|---|"]
    panel_docs: list[dict] = []
    total = shown = 0
    for card in cards:
        total += int(card.get("document_count") or 0)
        for d in card.get("documents") or []:
            shown += 1
            title = str(d.get("title") or "").replace("|", "/")
            matter = f" {str(card.get('title') or '').replace('|', '/')} |" if several else ""
            lines.append(f"| {shown} |{matter} {title} | {d.get('document_type') or ''} | {d.get('doc_date') or ''} |")
            panel_docs.append({**d, "matter_id": card["matter_id"], "matter_code": card.get("matter_code"),
                               "matter_title": card.get("title"), "cited": False, "why": "Filed on the matter"})
    if not shown:
        return None
    where = "these matters" if several else f"{cards[0].get('title')}"
    intro = f"{total} document{'s' if total != 1 else ''} you can open {'are' if total != 1 else 'is'} filed on {where}."
    if shown < total:
        intro += f" The first {shown} are listed; open the matter to see the rest."
    panel = {"matters": [{k: c.get(k) for k in ("matter_id", "matter_code", "title", "client_name", "status")} for c in cards],
             "people": [], "documents": panel_docs[:_LISTED_DOCUMENTS]}
    return intro + "\n\n" + "\n".join(lines), panel


_SECOND_QUESTION = re.compile(
    r"(?:\band\b|\balso\b|[,;?])\s+(?:also\s+)?(?:what|when|why|how|where|whether|summari[sz]e|explain)\b", re.I,
)
_TYPED_LINKS = (("precedent", "precedent_for"), ("follow", "follow_up_to"),
                ("with", "same_client"), ("on", "similar_facts"))


def shown_citations(base: dict[str, Any]) -> list[str]:
    """Ids the shown answer cites: in its text, then behind its [n] markers, in order of first use."""
    ids = [ref for text in (base.get("key_finding"), base.get("answer")) for ref in evidence_ids(str(text or ""))]
    ids += [str(c.get("document_id") or "").upper() for c in base.get("span_citations") or [] if c.get("document_id")]
    return list(dict.fromkeys(ids))


def _span_key(c: dict[str, Any]) -> tuple:
    return (c.get("document_id"), c.get("chunk_id"), c.get("page"), tuple(q.get("quote") for q in c.get("quotes") or []) or c.get("quote"))


def _claim_core(text: str) -> str:
    """Strip citations and punctuation so two wordings of the same claim compare equal."""
    t = re.sub(rf"\[(?:\d{{1,3}}|{EVIDENCE_ID})\]", " ", text or "", flags=re.I)
    t = re.sub(r"\((?:DOC-|MTR-|MEM-)[^)]*\)", " ", t, flags=re.I)
    return re.sub(r"\W+", " ", t).lower().strip()


# Words that end in a full stop without ending the sentence ("File No. HO-2026-0042", "Quartz Chip Inc. and").
_ABBREVIATIONS = frozenset("""
no nos inc ltd co corp plc llp llc pty bv nv ag sa gmbh v vs mr mrs ms dr prof sr jr st art arts s ss sec para paras
cl cls p pp r rr ch vol fig e.g i.e etc cf approx dept govt est ibid op cit al viz
""".split())


def _first_sentence(text: str) -> list[str]:
    """[first sentence, rest]. A full stop after an abbreviation or initial, or inside brackets, does not end it."""
    for m in re.finditer(r"[.!?](?=\s+)", text):
        head = text[: m.start()]
        word = re.search(r"([\w.]+)$", head)
        token = (word.group(1) if word else "").lower()
        if m.group(0) == "." and (token in _ABBREVIATIONS or len(token) == 1 or token.endswith(".")):
            continue
        if head.count("(") > head.count(")") or head.count("[") > head.count("]"):
            continue
        return [text[: m.end()], text[m.end():].lstrip()]
    return [text]


def _dedupe_key_finding(key: str, answer: str) -> tuple[str, str]:
    """Keep the key finding once: drop it from the body when the first paragraph repeats it."""
    key = (key or "").strip()
    answer = (answer or "").strip()
    if not key or not answer:
        return key, answer
    core = _claim_core(key)
    if len(core) < 12:
        return key, answer
    parts = re.split(r"\n\s*\n", answer, maxsplit=1)
    first = parts[0].strip()
    first_core = _claim_core(first)
    # The whole first paragraph goes only when it says no more than the key finding; one that goes on keeps the rest.
    if first_core == core or (core.startswith(first_core) and len(first_core) >= 0.6 * len(core)):
        rest = parts[1].strip() if len(parts) > 1 else ""
        return key, rest
    # Also drop when the body's first sentence is the key finding.
    sentence = _first_sentence(first)
    sentence_core = _claim_core(sentence[0])
    if sentence_core == core or (core.startswith(sentence_core) and len(sentence_core) >= 0.6 * len(core)):
        remainder = (sentence[1] if len(sentence) > 1 else "").strip()
        if len(parts) > 1:
            remainder = (remainder + "\n\n" + parts[1]).strip() if remainder else parts[1].strip()
        return key, remainder
    return key, answer


def clean_abstention(base: dict[str, Any]) -> dict[str, Any]:
    """An unverified answer carries no records that could look like support."""
    if not base.get("abstained"):
        return base
    if base.get("reason") == "source_access_changed":
        base.pop("text_matches", None)
    # A reply that lists text matches, or was written in the asker's language, already says it found no answer.
    reworded = base.get("text_matches") or (base.get("language") or {}).get("translated")
    if base.get("status") == "not_found" and not reworded:
        base["answer"] = "I couldn’t find a matching record in the sources you can open."
    base.update(key_finding="", citations=[], span_citations=[], hits=[], sources=[], structured_citations=[],
                panel=None, matter_cards=[], people=[], matchedMatters=[], resolution=None, grounding=None)
    return base


def _withhold_ruling(base: dict[str, Any]) -> None:
    base.update(status="insufficient", reason="ruling_unverified", abstained=True,
                answer="I couldn’t verify the requested ruling from a deciding passage.")


def _show_deciding_excerpt(g: _Gathered, base: dict[str, Any]) -> bool:
    """Show a verified operative quote when the generated interpretation was only partly supported."""
    citation = decision_quotes.closest_excerpt(g.q, g.passages, base.get("span_citations") or [], g.pages)
    if not citation:
        return False
    role = citation.get("source_role")
    attribution = f"**{role}**\n\n" if role and role not in {"Deciding finding", "Operative order"} else ""
    base.update(status="insufficient", reason="deciding_excerpt", abstained=False, holding_checked=True,
                answer=f"{attribution}> {citation.pop('display', None) or citation['quote']} [1]", key_finding="", span_citations=[citation],
                citations=[citation["document_id"]], grounding=None)
    return True


def _finish(
    g: _Gathered, parsed: dict[str, Any] | None, provider: str, model: str | None, conn: Any = None,
) -> dict[str, Any]:
    """Accept a validated LLM answer, or fall back to a deterministic records answer."""
    base = g.base
    if model:
        base["model"] = model
    handled = bool(parsed and (parsed["status"] == "not_found" or parsed["answer"] and parsed["citations"]))
    if parsed and parsed["status"] == "not_found":
        reason = "not_supported_by_sources" if g.sc.matters else "no_matching_matter"
        base.update(provider=provider, status="not_found", abstained=True, reason=reason)
    elif parsed and parsed["answer"] and parsed["citations"]:
        key, body = _dedupe_key_finding(parsed["key_finding"], parsed["answer"])
        base.update(
            answer=body, key_finding=key, citations=parsed["citations"],
            provider=provider, status=parsed["status"], invented_citations=parsed["invented"],
        )
        if parsed["status"] == "insufficient":
            base.update(abstained=False, reason="partial_evidence")
        else:
            base.update(abstained=False, reason=None)
        from app.config import settings

        if settings.grounding_enabled:
            try:
                _ground(g, base, conn)
            except Exception as exc:  # an unchecked answer is not shown as checked
                logger.error("Ask the Firm grounding failed: %s", exc)
                base.update(abstained=True, reason="grounding_failed", status="insufficient",
                            answer="The answer could not be checked against its sources, so it is not shown.",
                            key_finding="")
            else:
                key, body = _dedupe_key_finding(base.get("key_finding") or "", base.get("answer") or "")
                base.update(key_finding=key, answer=body)
            # The writer's list named everything it cited, including statements the checker then removed. Keep only
            # what the shown answer still cites, so no page lists a document the answer no longer relies on.
            base["citations"] = [] if base.get("abstained") else shown_citations(base)
    if g.check_holding:
        spans = base.get("span_citations") or []
        claims = (base.get("grounding") or {}).get("claims") or []
        if (not base.get("abstained") and base["status"] == "answered" and spans
                and claims and all(c.get("support") == "supported" for c in claims if c.get("kind") != "non_claim")
                and all(c.get("support") == "supported" and c.get("page") for c in spans)):
            base["holding_checked"] = True
        elif not _show_deciding_excerpt(g, base):
            _withhold_ruling(base)
    elif not handled and decision_topic(g.q):
        base.update(
            answer="I couldn’t verify a ruling from the available records.",
            reason="ruling_unverified", status="fallback",
        )
    elif not handled:
        key, body, cited = _fallback(g.intent, g.cards, g.people, g.passages)
        base.update(
            answer=body, key_finding=key, citations=cited, abstained=not body,
            reason=None if body else "no_evidence",
            provider="records" if (g.cards or g.people) else f"extractive_after_{provider}",
            status="fallback",
        )
    cited = {str(c).upper() for c in base.get("citations") or [] if isinstance(c, str)}
    cited |= {str(c.get("document_id") or c.get("doc_id") or "").upper() for c in base.get("span_citations") or []}
    # A withheld answer cites nothing: its draft is not shown, so no document is "cited in the answer".
    mark_cited(base.get("panel"), set() if base.get("abstained") else cited)
    g.timings["total_ms"] = round((time.perf_counter() - g.t0) * 1000, 1)
    return clean_abstention(base)


def _end_reads(conn) -> None:
    """End the evidence reads' transaction before the model is called.

    The model can take a minute, and a streamed answer whose reader goes away leaves its generator suspended inside
    the caller's ``with connect()``: the open transaction then held its table locks for hours and blocked every
    migration (an ALTER TABLE waited behind it, and every query on ``documents`` waited behind the ALTER).
    """
    try:
        conn.commit()
    except Exception:  # noqa: BLE001 — a connection that cannot commit has no transaction worth keeping
        conn.rollback()


def _check_publish_access(conn, member_id: str | None, result: dict[str, Any]) -> dict[str, Any]:
    # The model call follows a commit. Check the now-current permissions before
    # yielding a verified result or persisting a reference to its sources.
    if (not ask_answers.member_can_see(conn, member_id, ask_answers.cited_matter_ids(result))
            or not ask_answers._documents_still_visible(conn, member_id, result)):
        result.update(status="not_found", reason="source_access_changed", abstained=True, resolved_scope=None)
    return clean_abstention(result)


def _finish_lookup(g: _Gathered, conn, member_id: str | None, *, use_llm: bool = True) -> dict[str, Any]:
    _end_reads(conn)
    started = time.perf_counter()
    hits = document_lookup.verify(g.q, g.lookup, g.passages, g.lookup_statuses) if use_llm else None
    g.timings["lookup_verify_ms"] = round((time.perf_counter() - started) * 1000, 1)
    g.timings["total_ms"] = round((time.perf_counter() - g.t0) * 1000, 1)
    base = g.base
    if hits is None:
        base.update(status="unverified", reason="lookup_unverified",
                    answer="I couldn’t check the matching documents just now.")
    elif not hits:
        base.update(status="not_found", reason="lookup_absent")
    else:
        panel_rows = {row["document_id"]: row for row in (g.panel or {}).get("documents", [])}
        docs = [{**panel_rows[hit["document_id"]], "why": f"Matches the requested {g.lookup.label}"}
                for hit in hits if hit["document_id"] in panel_rows]
        base.update(status="answered", reason="verified_document_lookup", abstained=False, provider="records",
                    answer="Found matching documents.", hits=hits,
                    panel={"documents": docs, "people": [], "matters": []})
    return _check_publish_access(conn, member_id, base)


def ask_the_firm(
    conn,
    question: str,
    member_id: str | None,
    scope: dict[str, str] | None = None,
    *,
    use_llm: bool = True,
) -> dict[str, Any]:
    g = gather_evidence(conn, question, member_id, scope)
    if g.done:
        return _deliver(conn, g, member_id, clean_abstention(g.base))
    if g.lookup:
        return _deliver(conn, g, member_id, _finish_lookup(g, conn, member_id, use_llm=use_llm))
    context, allowed, scope_note = g.context()
    _end_reads(conn)
    parsed = None
    provider = "none"
    model = None
    t = time.perf_counter()
    if use_llm:
        try:
            raw, model = _llm(g.q, context, scope_note)
            payload = _parse(raw)
            if payload is not None:
                parsed = _validate(payload, allowed)
                from app.llm.chat_gateway import preferred_provider

                provider = preferred_provider()
        except Exception as exc:  # any provider failure → deterministic fallback
            logger.warning("Ask the Firm LLM failed: %s", exc)
            provider = "error"
    g.timings["llm_ms"] = round((time.perf_counter() - t) * 1000, 1)
    result = _finish(g, parsed, provider, model, conn)
    if g.check_holding or g.check_fact:
        result = _check_publish_access(conn, member_id, result)
    return _deliver(conn, g, member_id, result)


STREAM_FORMAT = """

Output format for this request (plain text, not JSON):
STATUS: answered | not_found | insufficient
KEY FINDING: <one or two sentences with citations>
---
<the full answer, markdown, with inline citations>"""

_HEADER_RE = re.compile(r"STATUS:\s*(\w+)\s*\n\s*KEY FINDING:\s*(.*?)\n\s*-{3,}\s*\n", re.S | re.I)
_STATUS_LINE_RE = re.compile(r"^[ \t]*STATUS:[ \t]*(\w+)[ \t]*$\n?", re.I | re.M)
_KEY_LINE_RE = re.compile(r"^[ \t]*KEY FINDING:[ \t]*(.+)$\n?", re.I | re.M)
_RULE_LINE_RE = re.compile(r"^[ \t]*-{3,}[ \t]*$\n?", re.M)


def _loose_payload(text: str) -> dict:
    """The writer's reply when it bent the STATUS / KEY FINDING / --- format (a line left out or reordered): the
    format's labels are taken out, so "STATUS: answered" never reaches the lawyer as part of the answer."""
    status, key_finding = "answered", ""
    if m := _STATUS_LINE_RE.search(text):
        status, text = m.group(1), text[: m.start()] + text[m.end():]
    if m := _KEY_LINE_RE.search(text):
        key_finding, text = m.group(1).strip(), text[: m.start()] + text[m.end():]
    answer = _RULE_LINE_RE.sub("", text, count=1).strip()
    if not answer:  # the whole answer on the KEY FINDING line: it is the answer, and the summary is taken from it
        answer, key_finding = key_finding, ""
    return {"status": status, "key_finding": key_finding, "answer": answer}


def _stream_llm(question: str, context: str, scope_note: str) -> tuple[Iterator[str], str]:
    from app.llm.chat_gateway import chat_configured, chat_stream, writer_model

    if not chat_configured():
        raise RuntimeError("chat_provider_not_configured")
    model = writer_model()
    system = SYSTEM.split("Return JSON only")[0].rstrip() + STREAM_FORMAT
    user = f"{scope_note}Question: {question}\n\nEvidence:\n{context}"
    return chat_stream(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        model=model, temperature=0.0, max_tokens=3000, timeout=90.0,
    ), model


def _start_writer(question: str, context: str, scope_note: str, timings: dict) -> tuple[Iterator[str], str]:
    """Recover once from a transport failure before the writer emits a token."""
    from itertools import chain

    def start():
        deltas, model = _stream_llm(question, context, scope_note)
        deltas = iter(deltas)
        first = next(deltas, None)
        return (deltas if first is None else chain((first,), deltas)), model

    try:
        return start()
    except httpx.TransportError:
        timings["writer_transport_restart"] = 1
        return start()


def ask_the_firm_stream(
    conn,
    question: str,
    member_id: str | None,
    scope: dict[str, str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Ask the Firm as events: ``evidence`` → ``key_finding`` → ``delta``* → ``final``.

    ``final`` carries the same payload as ``ask_the_firm``; when the streamed
    answer fails validation (no valid citations) ``final`` replaces it with the
    deterministic records answer and ``replaced`` is true.
    """
    from app.config import settings

    g = gather_evidence(conn, question, member_id, scope)
    if g.lookup:
        yield {"type": "verifying"}
        result = _deliver(conn, g, member_id, _finish_lookup(g, conn, member_id))
        yield {"type": "final", "result": result, "replaced": False}
        return
    if g.done:
        clean_abstention(g.base)
    guarded = g.check_holding or g.check_fact
    # A translated answer is shown once, in the asker's language: the English draft is not streamed.
    held = guarded or g.asked is not None
    evidence = {
        "type": "evidence",
        "resolved_scope": g.base.get("resolved_scope"),
        "km_intent": g.base.get("km_intent"),
        "resolution": g.base.get("resolution"),
        "people": g.base.get("people"),
        "matter_cards": g.base.get("matter_cards"),
        "panel": g.base.get("panel"),
        "hits": g.base.get("hits"),
        "evidence_ms": g.timings.get("evidence_ms"),
    }
    if not guarded or g.done:
        yield evidence
    if g.done:
        yield {"type": "final", "result": _deliver(conn, g, member_id, g.base), "replaced": False}
        return
    context, allowed, scope_note = g.context()
    _end_reads(conn)
    if guarded:
        yield {"type": "verifying"}
    t = time.perf_counter()
    text = ""
    header: re.Match | None = None
    sent = 0
    provider, model = "none", None
    try:
        if settings.ask_document_navigation_enabled or settings.ask_deciding_passages_enabled:
            deltas, model = _start_writer(g.q, context, scope_note, g.timings)
        else:
            deltas, model = _stream_llm(g.q, context, scope_note)
        from app.llm.chat_gateway import preferred_provider

        provider = preferred_provider()
        for delta in deltas:
            text += delta
            if header is None:
                header = _HEADER_RE.search(text)
                if header is None:
                    continue
                g.timings["first_token_ms"] = round((time.perf_counter() - t) * 1000, 1)
                if not held:
                    yield {"type": "key_finding", "status": header.group(1).lower(), "text": header.group(2).strip()}
                sent = header.end()
            if len(text) > sent:
                if not held:
                    yield {"type": "delta", "text": text[sent:]}
                sent = len(text)
    except Exception as exc:  # provider failure mid-stream → deterministic answer in `final`
        logger.warning("Ask the Firm stream failed: %s", exc)
        provider = "error"
    g.timings["llm_ms"] = round((time.perf_counter() - t) * 1000, 1)
    parsed = None
    if header is not None:
        payload = {"status": header.group(1), "key_finding": header.group(2).strip(), "answer": text[header.end():].strip()}
        parsed = _validate(payload, allowed)
    elif text.strip() and provider == "azure":
        parsed = _validate(_loose_payload(text), allowed)
    if not guarded:
        yield {"type": "verifying"}
    result = _finish(g, parsed, provider, model, conn)
    if guarded:
        result = _check_publish_access(conn, member_id, result)
        yield {**evidence, **{key: result.get(key) for key in ("people", "matter_cards", "panel", "hits", "resolution", "resolved_scope")}}
    result = _deliver(conn, g, member_id, result)
    yield {"type": "final", "result": result, "replaced": result.get("status") == "fallback"}


_MATTER_WORDS_RE = re.compile(
    r"\b(this matter|the matter|matter|case|deal|transaction|petition|work(?:ed|ing)? on|our work)\b", re.I,
)


def _mentions_matter(q: str) -> bool:
    return bool(_MATTER_WORDS_RE.search(q))


def _card_summary(c: dict) -> dict:
    return {
        "matter_id": c["matter_id"], "matter_code": c["matter_code"],
        "matter_number": c.get("matter_number"), "title": c["title"],
        "client_name": c.get("client_name"), "opposing_party": c.get("opposing_party"),
        "practice_area": c.get("practice_area"), "status": c.get("status"), "court": c.get("court"),
        "matter_type": c.get("matter_type"), "jurisdiction": c.get("jurisdiction"), "office": c.get("office"),
        "opened_date": str(c["opened_date"]) if c.get("opened_date") else None,
        "closed_date": str(c["closed_date"]) if c.get("closed_date") else None,
        "claim_amount": str(c["claim_amount"]) if c.get("claim_amount") is not None else None,
        "outcome": c.get("outcome"),
        "facts": list(c.get("facts") or [])[:6], "legal_issues": list(c.get("legal_issues") or [])[:6],
        "team": c.get("team") or [], "document_count": c.get("document_count", 0),
        "documents": [{k: (str(v) if k == "doc_date" and v else v) for k, v in d.items()} for d in (c.get("documents") or [])[:10]],
        "deadlines": [{k: (str(v) if k == "due_date" else v) for k, v in d.items()} for d in (c.get("deadlines") or [])[:5]],
    }
