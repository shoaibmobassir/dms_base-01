"""One-call writer for Assistant turns over attached documents (plan 41, design A5).

The agent loop sends ~10k tokens of instructions and tool schemas on every round and lets the model gather what it
already has. When the lawyer has attached the documents and the task is not open research, this module writes the
answer instead:

    route (small model, one of ten task types)
      → one writer call: a short contract for the task type, the full documents, the lawyer's skill, and for drafts
        the elements the lawyer gave (names, figures, identifiers, trigger, placeholders), read from the request by code
      → code checks: quotations word for word; figures and identifiers present in the documents or the request; no
        standard term (governing law, jurisdiction, cap, indemnity, deemed acceptance…) the documents lack; no figure
        that only a superseded draft has; edit Before lines copied exactly; placeholders and brief elements kept;
        no talk about the app
      → one repair call with the list of problems, then the checks again (both results are recorded)

Measured on Codex's 384-case benchmark (holdout, frozen code): 98.4% vs 88.2% for the product prompt, blind judge
9.24 vs 8.74, 1.1k tokens per turn vs 4k (docs/experiments/assistant_architecture_2026-11-19.md).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.llm.chat_gateway import chat_complete

INTENTS: dict[str, str] = {
    "answer": "Answer the question in one to three sentences, each with its source. If the documents do not answer it, "
              "say plainly that the supplied records do not state it and name the documents you checked.",
    "quote": "Reproduce the requested sentence word for word inside quotation marks, with its own full stop inside the "
             "closing quotation mark and the citation after it. Never put a citation or marker inside a quotation.",
    "review": "Give: the current value (quote the clause), the approved position, the risk in one sentence that follows "
              "only from the difference, and a narrowly targeted revision as an edit block that changes only the value.",
    "draft_new": "Draft only what the lawyer asked for, as one short clause or letter. Add no rights, obligations, "
                 "procedures, remedies, deemed acceptance, definitions, party roles, dates or amounts the lawyer did not "
                 "give. Keep each period together with its trigger as the lawyer wrote them (\"47 calendar days from "
                 "system delivery\" stays one phrase). Keep every square-bracket placeholder exactly as written. A letter about a record (an invoice, "
                 "a notice) identifies it with the details the records give, such as its number, date and amount. "
                 "Name the parties neutrally (\"between X and Y\"); never say which party pays, notifies, delivers, "
                 "buys or sells unless a document or the request says so. Give only the draft: do not propose edits "
                 "to the documents.",
    "draft_precedent": "Start from the precedent sentence in the documents and change only what the lawyer asked. Write "
                       "it as a complete provision between the parties the lawyer names, by name. Keep the trigger "
                       "wording exactly, and add no conditions, notice mechanics or validity requirements. Name the "
                       "parties neutrally; never say which party notifies or pays unless a document says so. Do not "
                       "copy a document's heading or title line into the provision. Never carry a "
                       "figure over from a superseded or unexecuted draft, or the old figure being replaced. Give only "
                       "the new provision: do not propose edits to the documents.",
    "edit": "Begin with one sentence naming the document and the schedule or clause being changed, with its pinpoint. "
            "Then give one edit block per requested change. Before is the exact current sentence copied from the "
            "document; After is the same sentence with only the requested words changed. Do not repeat the revised "
            "text outside the edit blocks. Say nothing about cards, screens or saving.",
    "chronology": "Give a short dated table from the records, one source per row. Keep what a party asked for separate "
                  "from what the tribunal or court decided. A record with no date is listed as undated; never infer a "
                  "date, a sender or who did something that the record does not state. Pinpoint by schedule or "
                  "paragraph when the record gives one.",
    "handoff": "Give short bullets: what the records establish (with sources) and the evidence gaps. State periods and "
               "triggers in the document's own words. Make no new claims.",
    "triage": "For each standard term (parties, operative periods and triggers, notice channel, governing law, liability, "
              "termination, any deadline the lawyer names), quote the agreement or write 'Not stated in the agreement'. "
              "Never infer a term, jurisdiction or party role.",
    "research": "Separate 'What the source says' (with the official title and the pinpoint exactly as the source gives "
                "it — never a page or paragraph number the source does not state) from 'Advice'. Do not go beyond the "
                "source text. Use quotation marks only for words copied from the document; when the document summarises "
                "a provision, say that it summarises it rather than quoting the provision. If the request refers to a "
                "position, submission or fact that is not in the documents, say that it is not in them instead of "
                "describing it.",
}
DRAFTS = ("draft_new", "draft_precedent")

COMMON = ("You are the firm's drafting assistant. Use only the documents supplied. Never state a fact, date, figure, "
          "name, party role, jurisdiction or document detail that is not in them or in the lawyer's request. When a "
          "document is an unexecuted, negotiation or superseded draft, rely on the executed one and do not repeat the "
          "superseded figures. Do not describe this app, its cards or screens, or what you are about to do. If the "
          "lawyer selected a skill, follow it exactly, including any heading it requires. Cite with the pinpoint "
          "(schedule, section, paragraph) whenever the document gives one. When you quote, copy the words exactly.")

RENDER = """Output format (the lawyer reads this in the chat panel):
- Markdown. Short.
- Put a drafted clause, provision or letter inside one fenced block that starts with ```draft
- Put each proposed edit inside its own fenced block that starts with ```edit and has exactly three lines:
  Document: <document title>
  Before: <the exact current sentence>
  After: <the sentence as it should read>
- Cite a source by its document title, with the pinpoint when one is given, in square brackets after the sentence it
  supports, e.g. [Executed Agreement, Schedule Z11]."""

ROUTER = ("Classify the lawyer's request into exactly one intent. Intents:\n"
          + "\n".join(f"- {k}: {v.split('.')[0]}." for k, v in INTENTS.items())
          + "\nA short note or summary that reports facts is answer, even when it is called a review note; review is "
            "only for comparing a clause with a position the lawyer gives."
          + "\nA request to run a contract triage workflow is triage. A request to change existing document text is "
            "edit; a request to write new text using an existing clause as a model is draft_precedent. Reply with "
            'JSON only: {"intent": "<one of the intents>"}')

REPAIR = "Your answer has these problems. Rewrite it, fixing only these and keeping everything else:\n- "


@dataclass
class Source:
    title: str
    text: str


@dataclass
class Composed:
    intent: str
    text: str
    need: list[str] = field(default_factory=list)
    problems_first: list[str] = field(default_factory=list)
    problems_after: list[str] | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def repaired(self) -> bool:
        return self.problems_after is not None

    def trace(self) -> dict[str, Any]:
        """What the turn did, for the saved answer and the audit (no document text)."""
        return {"type": "composer", "intent": self.intent, "brief_elements": self.need,
                "problems_found": self.problems_first, "repaired": self.repaired,
                "problems_left": self.problems_after if self.repaired else self.problems_first,
                "calls": self.calls}


# ── text helpers ──────────────────────────────────────────────────────────────────────────────────────────────

def norm(s: str) -> str:
    """Compare text the way a reader would: curly quotes, dash and space variants and bold markers do not count."""
    s = (s or "").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub("[‐‑‒–−]", "-", s).replace(" ", " ").replace(" ", " ")
    s = re.sub(r"\*\*|__", "", s)
    return " ".join(s.split())


def display_title(filename: str) -> str:
    return re.sub(r"\.(docx?|pdf|txt|md|rtf)$", "", filename or "", flags=re.I).strip()


_FENCE = re.compile(r"```(\w+)?\s*\n(.*?)```", re.S)


def blocks(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"draft": [], "edit": []}
    for kind, body in _FENCE.findall(text or ""):
        k = (kind or "").lower()
        if k in out:
            out[k].append(body.strip())
    return out


def parse_edit(body: str) -> dict[str, str]:
    d: dict[str, str] = {}
    for line in body.splitlines():
        m = re.match(r"\s*(Document|Before|After)\s*:\s*(.*)", line)
        if m:
            d[m.group(1).lower()] = m.group(2).strip()
    return d


_LEAD = {"For", "Draft", "Use", "Set", "Preserve", "Add", "Request", "Change", "Edit", "Write", "In", "The", "A", "Our",
         "Carry", "Revise", "Replace", "Show", "Leave", "Word", "From", "To", "And"}


def brief_slots(request: str) -> list[str]:
    """What the lawyer gave that a draft must carry: party names, figures with units, identifiers, amounts, the
    trigger after 'from', and placeholders. A figure the lawyer says to replace is not one."""
    slots: list[str] = []
    for m in re.finditer(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+)+)\b", request):
        words = m.group(1).split()
        while words and words[0] in _LEAD:
            words = words[1:]
        if len(words) >= 2:
            slots.append(" ".join(words))
    slots += re.findall(r"\[[A-Z][^\]]{1,40}\]", request)
    slots += re.findall(r"\b[A-Z]{2,}-[A-Z0-9-]+\d\b", request)
    slots += re.findall(r"\b[A-Z]{3} \d[\d,]*\b", request)
    figs = re.findall(r"\b\d+ (?:calendar days|business days|hours|days)\b", request)
    dropped = set(re.findall(r"replace (\d+ \w+(?: days)?) with", request, re.I)) | \
        set(re.findall(r"from (\d+ \w+ days) to", request, re.I))
    joined = {m.group(1): m.group(0).rstrip(".,;").strip() for m in
              re.finditer(r"(\d+ (?:calendar days|business days|hours|days)) from ([a-z][a-z ]{2,40}?)[.,;]", request)}
    # A period and its trigger are one element ("69 hours from joint authorization"), so a draft cannot split them.
    slots += [joined.get(f, f) for f in figs if f not in dropped]
    inside = " ".join(re.findall(r"\[([^\]]+)\]", request))
    return [x for x in dict.fromkeys(slots) if x.startswith("[") or x not in inside]


# ── checks (no model) ─────────────────────────────────────────────────────────────────────────────────────────

CHATTER = re.compile(r"\b(edit cards?|review copy|cards? above|I'?ll (now )?(read|check|look|draft|prepare)|let me|"
                     r"click|accept (each|it|them|the edit)|before saving|I have (read|proposed)|I've (read|proposed))\b",
                     re.I)
_TOKEN = re.compile(r"[A-Za-z]*-?\d[\w,./:-]*\d|\b\d+\b")
TERMS = {"governing law": r"govern(ed|ing) (by|law)|laws? of (england|india|singapore|new york)|english law|indian law",
         "jurisdiction": r"jurisdiction of|courts? (of|in) [A-Z]|exclusive jurisdiction",
         "liability cap": r"liability (is |shall be )?(capped|limited)|limitation of liability|cap on liability",
         "indemnity": r"\bindemnif", "termination": r"terminat(e|ion) for convenience|may terminate",
         "deemed acceptance": r"deemed (to have been )?accept", "auto-renewal": r"auto-?renew"}
_NEG = re.compile(r"\b(not|no|silent|absent|none|does not|doesn't|without|missing|omit|unaddressed|n/a)\b", re.I)
_SUPERSEDED = re.compile(r"unexecuted|superseded|negotiation draft", re.I)
_FIGURE = re.compile(r"\d+ (?:calendar days|business days|hours|days)")


def _all_source_text(request: str, sources: list[Source], skill: str) -> str:
    return " ".join([request, skill] + [f"{s.text} {s.title}" for s in sources])


def superseded_only_figures(request: str, sources: list[Source]) -> set[str]:
    live = " ".join([request] + [s.text for s in sources if not _SUPERSEDED.search(f"{s.title} {s.text}")])
    old = " ".join(s.text for s in sources if _SUPERSEDED.search(f"{s.title} {s.text}"))
    return {t for t in set(_FIGURE.findall(old)) if t not in live}


def invented_tokens(text: str, request: str, sources: list[Source], skill: str = "") -> list[str]:
    src = norm(_all_source_text(request, sources, skill)).lower()
    out = []
    for t in _TOKEN.findall(text or ""):
        t2 = t.strip(".,:;")
        if not t2 or (t2.isdigit() and int(t2) <= 31) or t2.lower() in src:
            continue
        out.append(t2)
    return sorted(set(out))


def invented_terms(text: str, request: str, sources: list[Source], skill: str = "") -> list[str]:
    src = _all_source_text(request, sources, skill).lower()
    found = []
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    for k, line in enumerate(lines):
        nxt = lines[k + 1] if k + 1 < len(lines) else ""
        heading = len(line) < 60 and not line.rstrip().endswith(".")
        for sent in re.split(r"(?<=[.!?])\s+", line):
            for name, rx in TERMS.items():
                if re.search(rx, sent, re.I) and not _NEG.search(sent) and not re.search(rx, src, re.I) \
                        and not (heading and _NEG.search(nxt)):
                    found.append(name)
    return sorted(set(found))


def quote_problems(text: str, request: str, sources: list[Source]) -> list[str]:
    """A quotation of six or more words must be word for word from a document or the lawyer's request."""
    src = norm(" ".join([request] + [s.text for s in sources])).lower()
    bad = []
    for q in re.findall(r"[“\"]([^”\"]{20,600})[”\"]", text or ""):
        qq = norm(q).lower().strip(" .,;")
        if len(qq.split()) >= 6 and qq not in src:
            bad.append(q[:80])
    return [f"This quotation is not word for word from the document; copy it exactly or stop quoting it: '{b}'"
            for b in bad[:3]]


def check(text: str, request: str, sources: list[Source], need: list[str], skill: str = "",
          intent: str = "") -> list[str]:
    """Problems a reviewing lawyer would flag, found by code. Each is phrased as an instruction for the repair."""
    p: list[str] = []
    b = blocks(text)
    if intent in DRAFTS and b["edit"]:
        p.append("The lawyer asked for a draft, not changes to the documents: remove the edit blocks and give only "
                 "the draft.")
    if need:
        body = " ".join(b["draft"]) or text
        gone = [x for x in need if norm(x).lower() not in norm(body).lower()]
        if gone:
            p.append("The draft must contain, exactly as the lawyer wrote them: " + "; ".join(gone) + ".")
    inv = invented_tokens(text, request, sources, skill)
    if inv:
        p.append(f"These figures or identifiers are not in the documents or the request: {', '.join(inv[:8])}. Remove them.")
    terms = invented_terms(text, request, sources, skill)
    if terms:
        p.append(f"You state terms the documents do not contain ({', '.join(terms)}). Remove them or say they are not stated.")
    for x in re.findall(r"\[[A-Z][^\]]{1,40}\]", request):
        if b["draft"] and not any(x in d for d in b["draft"]):
            p.append(f"Keep the placeholder {x} exactly as written in the draft.")
    hot = " ".join(b["draft"] + [parse_edit(e).get("after", "") for e in b["edit"]])
    for t in sorted(superseded_only_figures(request, sources)):
        if t in hot:
            p.append(f"'{t}' comes from a superseded draft; do not use it in the draft or edit.")
    for e in b["edit"]:
        d = parse_edit(e)
        if d.get("before") and not any(norm(d["before"]) in norm(s.text) for s in sources):
            p.append(f"The Before line must be copied exactly from the document: '{d['before'][:80]}' is not.")
    talk = text or ""
    for s in sources:                       # a document may be titled "... Review Copy"; citing it is not chatter
        talk = talk.replace(s.title, "")
    if CHATTER.search(talk):
        p.append("Remove commentary about the app, cards, screens or what you are about to do.")
    if re.search(r"[“\"][^”\"]{5,400}\[[^\]]{1,60}\][^”\"]{0,3}[”\"]", text or ""):
        p.append("A citation sits inside a quotation; move it after the closing quotation mark.")
    return p + quote_problems(text, request, sources)


# ── model calls ──────────────────────────────────────────────────────────────────────────────────────────────

def _call(messages: list[dict[str, Any]], model: str, max_tokens: int, json_mode: bool = False,
          temperature: float = 0.2) -> tuple[str, dict[str, Any]]:
    t = time.perf_counter()
    r = chat_complete(messages, model=model, max_tokens=max_tokens, json_mode=json_mode, temperature=temperature,
                      timeout=120.0)
    usage = r.get("usage") or {}
    rec = {"model": r.get("model") or model, "ms": round((time.perf_counter() - t) * 1000, 1),
           "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")}
    text = r.get("content") or ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I).strip()
    return text, rec


def route(request: str) -> tuple[str, dict[str, Any]]:
    try:
        text, rec = _call([{"role": "system", "content": ROUTER}, {"role": "user", "content": request}],
                          settings.chat_composer_router_model, 60, json_mode=True, temperature=0.0)
        m = re.search(r"\{.*\}", text, re.S)
        intent = json.loads(m.group(0)).get("intent") if m else None
    except (ValueError, AttributeError):
        intent, rec = None, {"model": settings.chat_composer_router_model, "error": "unparsed"}
    return (intent if intent in INTENTS else "answer"), {**rec, "step": "route"}


def documents_block(sources: list[Source]) -> str:
    if not sources:
        return "(No documents are attached to this request.)"
    return "\n\n".join(f'<document title="{s.title}">\n{s.text}\n</document>' for s in sources)


def compose(request: str, sources: list[Source], intent: str, *, skill: str = "", route_call: dict | None = None,
            model: str | None = None, facts_given: str | None = None) -> Composed:
    """Write the answer for one routed turn, check it, repair once.

    ``facts_given`` is what the lawyer supplied, when ``request`` also carries a procedure's own wording (a workflow
    prompt names "governing law" as a term to look for; that is not the lawyer stating one). Default: the request."""
    model = model or settings.chat_composer_writer_model
    given = request if facts_given is None else facts_given
    need = brief_slots(request) if intent in DRAFTS else []
    system = f"{COMMON}\n\nTask type: {intent}. {INTENTS[intent]}\n\n{RENDER}"
    user = f"Documents in this matter:\n\n{documents_block(sources)}"
    if skill:
        user += f"\n\nSelected skill (chosen by the lawyer):\n{skill}"
    user += f"\n\nLawyer's request: {request}"
    if need:
        user += ("\n\nThe draft must contain each of these exactly as the lawyer wrote them: " + "; ".join(need)
                 + ". Add nothing else.")
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    text, rec = _call(msgs, model, settings.chat_composer_max_tokens)
    out = Composed(intent=intent, text=text, need=need, calls=[c for c in (route_call, {**rec, "step": "write"}) if c])
    out.problems_first = check(text, given, sources, need, skill, intent)
    if out.problems_first:
        fixed, rec2 = _call(msgs + [{"role": "assistant", "content": text},
                                    {"role": "user", "content": REPAIR + "\n- ".join(out.problems_first)}],
                            model, settings.chat_composer_max_tokens)
        out.calls.append({**rec2, "step": "repair"})
        if fixed.strip():
            out.text = fixed
        out.problems_after = check(out.text, given, sources, need, skill, intent)
    return out


# ── turning the written answer into the product's events ──────────────────────────────────────────────────────

def edits(text: str) -> list[dict[str, str]]:
    out = []
    for body in blocks(text)["edit"]:
        d = parse_edit(body)
        if d.get("before") and "after" in d:
            out.append(d)
    return out


def draft_text(text: str) -> str:
    return "\n\n".join(blocks(text)["draft"])


def wants_word_file(request: str) -> bool:
    return bool(re.search(r"\b(word document|word file|\.docx|docx|as a word)\b", request, re.I))


_CITE = re.compile(r"\[([^\[\]]{3,160})\]")


def cited_sources(text: str, sources: list[Source]) -> list[tuple[int, str]]:
    """(source index, pinpoint) for every bracketed citation that names an attached document."""
    out: list[tuple[int, str]] = []
    for m in _CITE.finditer(text or ""):
        inner = norm(m.group(1))
        for i, s in enumerate(sources):
            t = norm(s.title)
            if t and inner.lower().startswith(t.lower()):
                pin = inner[len(t):].strip(" ,;:-")
                if (i, pin) not in out:
                    out.append((i, pin))
                break
    return out


def for_display(text: str, intent: str = "") -> str:
    """What the lawyer reads: a draft as a quote block, and each proposed edit as a short labelled block naming its
    document (the edit cards beside the answer carry the same change to accept or reject)."""
    def sub(m: re.Match) -> str:
        kind = (m.group(1) or "").lower()
        if kind == "edit":
            d = parse_edit(m.group(2))
            if not d.get("before") or intent in DRAFTS:
                return ""
            doc = f" to {d['document']}" if d.get("document") else ""
            return (f"**Proposed edit{doc}** (shown for your review; nothing is saved until you decide)\n"
                    f"> Before: {d['before']}\n>\n> After: {d.get('after', '')}\n")
        if kind == "draft":
            return "\n".join("> " + ln if ln.strip() else ">" for ln in m.group(2).strip().splitlines()) + "\n"
        return m.group(0)
    return re.sub(r"\n{3,}", "\n\n", _FENCE.sub(sub, text or "")).strip()
