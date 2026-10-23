"""Plain language into the search operators (plan 32, phase 4).

    "share purchase agreements for Northbridge from 2023 by Helena Voss"
        -> type:"Share Purchase Agreement" client:"Northbridge Capital" date:2023 author:"Helena Voss"

The result is ordinary operator text for ``app.search_query``, so there is one way to filter and the page can show
every filter as a chip the person removes. Nothing here searches.

Two passes. The first is rules, with no model: dates ("last month", "since March 2024", "between 2022 and 2023"),
the firm's own document types, clients, matters and people, file types and status words. The second, off by default
(``NL_FILTERS_LLM``), asks the model only when the rules found nothing, and sends it only the person's words and
today's date, never a name from the firm.

Names are matched against what **this person may see**: a client on a matter behind a wall is not in the list, so a
walled client's name can neither be recognised nor echoed back in an explanation.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from app import clock, search_query
from app.api.acl import ACL_CLAUSE
from app.config import settings

log = logging.getLogger(__name__)

_MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_MONTHS = {**{n: i for i, n in enumerate(_MONTH_NAMES, 1)}, **{n[:3]: i for i, n in enumerate(_MONTH_NAMES, 1)}, "sept": 9}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_YEAR = r"((?:19|20)\d{2})"
_B = r"(?<![\w-])"          # word edges that do not split a hyphenated word
_E = r"(?![\w-])"
_UNITS = {"day": 1, "week": 7, "month": 30, "year": 365}

# Words that only join the phrase together; dropped from what is left once at least one filter was found.
_FILLER = {"find", "show", "me", "us", "get", "list", "give", "fetch", "search", "look", "pull", "for", "from", "in", "of", "on", "by", "the",
           "a", "an", "all", "any", "every", "please", "with", "that", "are", "is", "which", "documents", "document", "files", "file",
           "docs", "doc", "about", "regarding", "to", "and", "during", "dated", "since", "before", "after", "until", "between", "our", "my"}

_SYNONYMS = {"nda": "non-disclosure", "ndas": "non-disclosure", "spa": "share purchase", "spas": "share purchase", "sha": "shareholders",
             "shas": "shareholders", "mou": "memorandum", "mous": "memorandum", "msa": "master services", "msas": "master services",
             "sow": "statement of work", "loe": "engagement"}
_STATUS = {"final": "final", "finals": "final", "draft": "draft", "drafts": "draft", "developing": "developing"}
_STATUS_CONTEXT = re.compile(r"^\s*(?:version|versions|document|documents|file|files|copy|copies)\b", re.I)
_EXT = [(r"pdfs?", "pdf"), (r"(?:docx|word (?:docs?|documents?|files?))", "docx"),
        (r"(?:xlsx|excel(?: sheets?| files?)?|spreadsheets?)", "xlsx"), (r"(?:pptx|powerpoints?|slide decks?)", "pptx")]
_LEGAL_SUFFIX = re.compile(r"(?:[,\s]+(?:ltd\.?|limited|llc|l\.l\.c\.|llp|inc\.?|incorporated|plc|pvt\.?|private|corp\.?|corporation|co\.?|gmbh|s\.a\.|b\.v\.|n\.v\.))+\s*$", re.I)
_ISO = "%Y-%m-%d"


@dataclass
class Applied:
    operator: str
    value: str
    phrase: str          # the words the person wrote
    because: str         # why the system read them that way

    def as_dict(self) -> dict:
        return {"operator": self.operator, "value": self.value, "phrase": self.phrase, "because": self.because}


@dataclass
class Interpretation:
    original: str
    query: str                      # operator text plus the words left: what search_query.parse reads
    residual: str = ""
    applied: list[Applied] = field(default_factory=list)
    used_llm: bool = False

    def as_dict(self) -> dict:
        return {"original": self.original, "query": self.query, "residual": self.residual, "used_llm": self.used_llm,
                "applied": [a.as_dict() for a in self.applied]}


@dataclass
class Vocabulary:
    types: list[str] = field(default_factory=list)
    clients: list[str] = field(default_factory=list)              # names the person may see
    matters: list[tuple[str, str, str]] = field(default_factory=list)   # (title, number, code)
    people: list[str] = field(default_factory=list)


# ── dates ────────────────────────────────────────────────────────────────────

def _first(y: int, m: int) -> date:
    return date(y, m, 1)


def _next_month(y: int, m: int) -> date:
    return date(y + (m == 12), m % 12 + 1, 1)


def _month_start_before(today: date, back: int) -> date:
    y, m = today.year, today.month - back
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _ym(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def _date_rules(today: date):
    """(regex, handler(match) -> [(operator, value)], reason). The most specific phrases come first."""
    mo = lambda s: _MONTHS[s.lower()]                       # noqa: E731
    iso = lambda d: d.strftime(_ISO)                         # noqa: E731
    return [
        (re.compile(_B + r"(?:between|from)\s+" + _YEAR + r"\s+(?:and|to|until|through|-)\s+" + _YEAR + _E, re.I),
         lambda m: [("after", f"{m[1]}-01-01"), ("before", f"{int(m[2]) + 1}-01-01")], "a range of years"),
        (re.compile(_B + r"(?:since|starting|beginning)\s+" + _MONTH + r"\s+" + _YEAR + _E, re.I),
         lambda m: [("after", f"{m[2]}-{mo(m[1]):02d}-01")], "since a month"),
        (re.compile(_B + r"since\s+" + _YEAR + _E, re.I), lambda m: [("after", f"{m[1]}-01-01")], "since a year"),
        (re.compile(_B + r"(?:before|until|prior to|earlier than)\s+" + _MONTH + r"\s+" + _YEAR + _E, re.I),
         lambda m: [("before", f"{m[2]}-{mo(m[1]):02d}-01")], "before a month"),
        (re.compile(_B + r"(?:before|until|prior to|earlier than)\s+" + _YEAR + _E, re.I), lambda m: [("before", f"{m[1]}-01-01")], "before a year"),
        (re.compile(_B + r"after\s+" + _MONTH + r"\s+" + _YEAR + _E, re.I),
         lambda m: [("after", iso(_next_month(int(m[2]), mo(m[1]))))], "after a month"),
        (re.compile(_B + r"after\s+" + _YEAR + _E, re.I), lambda m: [("after", f"{int(m[1]) + 1}-01-01")], "after a year"),
        (re.compile(_B + r"(?:(?:in|during|of|from|dated|on)\s+)?" + _MONTH + r"\s+" + _YEAR + _E, re.I),
         lambda m: [("date", f"{m[2]}-{mo(m[1]):02d}")], "a month"),
        (re.compile(_B + r"(?:last|past|previous)\s+(\d{1,3})\s+(day|week|month|year)s?" + _E, re.I),
         lambda m: [("after", iso(today - timedelta(days=int(m[1]) * _UNITS[m[2].lower()])))], "a recent period"),
        (re.compile(_B + r"(?:last|previous)\s+week" + _E, re.I),
         lambda m: [("after", iso(_monday(today) - timedelta(days=7))), ("before", iso(_monday(today)))], "last week"),
        (re.compile(_B + r"this\s+week" + _E, re.I), lambda m: [("after", iso(_monday(today)))], "this week"),
        (re.compile(_B + r"(?:last|previous)\s+month" + _E, re.I), lambda m: [("date", _ym(_month_start_before(today, 1)))], "last month"),
        (re.compile(_B + r"this\s+month" + _E, re.I), lambda m: [("date", _ym(today))], "this month"),
        (re.compile(_B + r"(?:last|previous)\s+year" + _E, re.I), lambda m: [("date", str(today.year - 1))], "last year"),
        (re.compile(_B + r"this\s+year" + _E, re.I), lambda m: [("date", str(today.year))], "this year"),
        (re.compile(_B + r"yesterday" + _E, re.I), lambda m: [("date", iso(today - timedelta(days=1)))], "yesterday"),
        (re.compile(_B + r"today" + _E, re.I), lambda m: [("date", iso(today))], "today"),
        (re.compile(_B + r"(?:(?:in|during|of|from|dated)\s+)?" + _YEAR + _E, re.I), lambda m: [("date", m[1])], "a year"),
    ]


def read_dates(text: str, today: date) -> tuple[str, list[Applied]]:
    """The date phrases in ``text`` as filters, and the text with those phrases taken out."""
    found: list[Applied] = []
    for pattern, handler, reason in _date_rules(today):
        def take(m: re.Match) -> str:
            for op, value in handler(m):
                found.append(Applied(op, value, m.group(0).strip(), f"read as {reason}"))
            return " "
        text = pattern.sub(take, text)
    return text, found


# ── names ────────────────────────────────────────────────────────────────────

def _plural(name: str) -> str:
    esc = re.escape(name)
    return esc[:-1] + "(?:y|ies)" if name.endswith("y") else esc + "(?:s|es)?"


def _take(text: str, pattern: str, *, ignore_case: bool = True) -> tuple[str, str | None]:
    m = re.search(_B + pattern + _E, text, re.I if ignore_case else 0)
    if not m:
        return text, None
    return text[:m.start()] + " " + text[m.end():], m.group(0).strip()


def _strip_suffix(name: str) -> str:
    return _LEGAL_SUFFIX.sub("", name).strip()


def _quote(value: str) -> str:
    value = value.replace('"', "")
    return f'"{value}"' if re.search(r"\s", value) else value


def read_names(text: str, vocab: Vocabulary) -> tuple[str, list[Applied]]:
    """People, matters and clients that the person may see, named in the text. Read before dates, so a year inside
    a matter's title stays part of the title."""
    found: list[Applied] = []

    # people first: "by Helena Voss" must not leave "Helena Voss" to be mistaken for a client
    for name in sorted(vocab.people, key=len, reverse=True):
        text, phrase = _take(text, r"(?:by|authored by|written by|drafted by|prepared by|from)\s+" + re.escape(name))
        if phrase:
            found.append(Applied("author", name, phrase, "a person in the firm"))
    for title, number, code in sorted(vocab.matters, key=lambda t: len(t[0] or ""), reverse=True):
        for ref, why in ((number, "a matter number"), (code, "a matter reference"), (title, "a matter you can open")):
            if ref and len(ref) >= 5:
                text, phrase = _take(text, re.escape(ref))
                if phrase:
                    found.append(Applied("matter", ref, phrase, why))
                    break
    first_words: dict[str, int] = {}
    for name in vocab.clients:
        first = _strip_suffix(name).split(" ")[0]
        first_words[first.lower()] = first_words.get(first.lower(), 0) + 1
    for name in sorted(vocab.clients, key=len, reverse=True):
        for form in dict.fromkeys((name, _strip_suffix(name))):
            if len(form) >= 4:
                text, phrase = _take(text, re.escape(form) + r"(?:'s|’s)?")
                if phrase:
                    found.append(Applied("client", name, phrase, "a client you can open"))
                    break
        else:
            # "for Northbridge": the first word of a name is enough when it is written as a name and no other client starts with it
            first = _strip_suffix(name).split(" ")[0]
            if len(first) >= 4 and first[0].isupper() and first_words.get(first.lower()) == 1 and first.lower() not in _FILLER:
                text, phrase = _take(text, re.escape(first) + r"(?:'s|’s)?", ignore_case=False)
                if phrase:
                    found.append(Applied("client", name, phrase, "the start of a client's name"))
    return text, found


def read_kinds(text: str, vocab: Vocabulary) -> tuple[str, list[Applied]]:
    """Document types, file types and status words that the firm's own lists name."""
    found: list[Applied] = []

    # document types: the longest name wins, so "share purchase agreement" is not also "agreement"
    for name in sorted(vocab.types, key=len, reverse=True):
        m = re.search(_B + _plural(name.lower()) + _E, text, re.I)
        if m:
            text = text[:m.start()] + " " + text[m.end():]
            found.append(Applied("type", name, m.group(0).strip(), "one of the firm's document types"))
    for alias, needle in _SYNONYMS.items():
        text, phrase = _take(text, re.escape(alias))
        if phrase:
            hits = [t for t in vocab.types if needle in t.lower()]
            if hits:
                found += [Applied("type", t, phrase, f"{phrase} is short for {needle}") for t in hits]
            else:
                text += f" {phrase}"          # not a type this firm has: leave it as a word
    for pattern, ext in _EXT:
        text, phrase = _take(text, pattern)
        if phrase:
            found.append(Applied("ext", ext, phrase, "a file type"))

    # status words count only next to a document: "final agreements", "drafts of ...", "final versions"
    for m in list(re.finditer(_B + r"(final|finals|drafts?|developing)" + _E, text, re.I)):
        word = m.group(1).lower()
        after = text[m.end():]
        next_word = re.match(r"\s+(\w+)", after)
        near_type = any(a.operator == "type" for a in found)
        if _STATUS_CONTEXT.match(after) or (near_type and (not next_word or next_word.group(1).lower() in _FILLER)) or \
                re.search(r"\b(?:only|status)\s*$", text[:m.start()], re.I):
            found.append(Applied("status", _STATUS[word], m.group(0), "a status word next to a document"))
            text = text[:m.start()] + " " + text[m.end():]
            break
    return text, found


def read_vocabulary_phrases(text: str, vocab: Vocabulary) -> tuple[str, list[Applied]]:
    """Everything the firm's lists name, in the order that keeps names whole (names, then kinds)."""
    text, names = read_names(text, vocab)
    text, kinds = read_kinds(text, vocab)
    return text, names + kinds


# ── the firm's lists, as this person may see them ────────────────────────────

def load_vocabulary(conn, member_id: str | None) -> Vocabulary:
    types = [r["document_type"] for r in conn.execute(
        "SELECT DISTINCT document_type FROM documents WHERE document_type IS NOT NULL AND archived_at IS NULL ORDER BY 1 LIMIT 500")]
    seen = conn.execute(
        f"""SELECT DISTINCT m.client_name, m.title, m.matter_number, m.matter_code
              FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
             WHERE {ACL_CLAUSE} LIMIT 3000""", {"member_id": member_id}).fetchall()
    people = [r["name"] for r in conn.execute("SELECT name FROM members WHERE active AND NOT is_service AND name IS NOT NULL")]
    clients = sorted({r["client_name"] for r in seen if r["client_name"]})
    matters = [(r["title"], r["matter_number"], r["matter_code"]) for r in seen]
    return Vocabulary(types=types, clients=clients, matters=matters, people=people)


# ── the optional model pass ──────────────────────────────────────────────────

def _ask_model(text: str, today: date) -> list[Applied] | None:
    """Only the person's words and the date go out. The reply is checked against the operators we have."""
    from app.llm import chat_gateway

    if not chat_gateway.chat_configured():
        return None
    allowed = {k: v[0] for k, v in search_query.DOCUMENT_OPERATORS.items() if k not in ("is", "number")}
    system = ("Turn a lawyer's request for documents into search filters. Reply with JSON only: "
              '{"filters":[{"operator":"...","value":"..."}],"words":"what is left to search for"}. '
              "Operators: " + "; ".join(f"{k} = {v}" for k, v in allowed.items()) + ". "
              "Dates are YYYY, YYYY-MM or YYYY-MM-DD. Use only what the request says; add nothing. Today is " + today.isoformat() + ".")
    try:
        reply = chat_gateway.chat_complete([{"role": "system", "content": system}, {"role": "user", "content": text[:500]}],
                                           json_mode=True, max_tokens=300, timeout=20.0)
        data = json.loads(reply.get("content") or "{}")
    except Exception as exc:  # noqa: BLE001 - the rules' answer (no filters) stands
        log.warning("natural-language filter model pass failed: %s", exc)
        return None
    out: list[Applied] = []
    for f in (data.get("filters") or [])[:8]:
        op, value = str(f.get("operator", "")).lower(), str(f.get("value", "")).strip()
        op = search_query.ALIASES.get(op, op)
        if op not in allowed or not value:
            continue
        if op in ("before", "after", "date") and search_query.day_range(value) is None:
            continue
        out.append(Applied(op, value, text, "read by the model"))
    if out:
        out.append(Applied("_words", str(data.get("words") or "").strip(), "", ""))
    return out or None


# ── the whole thing ──────────────────────────────────────────────────────────

def _clean(text: str, had_filters: bool) -> str:
    """The words left once the filters are out. Quote marks and punctuation that surrounded a taken phrase go with it,
    or they are left behind as stray tokens ("What is the fee on ' '?") and spoil the search."""
    words = [re.sub(r"^[\s'\"“”‘’`.,;:?!()\[\]{}\-–—]+|[\s'\"“”‘’`.,;:?!()\[\]{}\-–—]+$", "", w) for w in re.split(r"\s+", text.strip())]
    words = [w for w in words if w and re.search(r"\w", w)]
    if had_filters:
        words = [w for w in words if w.lower() not in _FILLER]
    return " ".join(words).strip()


def interpret(conn, member_id: str | None, text: str | None, *, today: date | None = None, use_llm: bool | None = None) -> Interpretation:
    """Read a request in plain words. Operators already in the text are kept as typed and never read again."""
    original = (text or "").strip()
    today = today or clock.today()
    typed_ops, free = search_query.split_tokens(original)
    # "an exact phrase" is searched as written: never read for dates or names
    phrases = re.findall(r'"[^"]*"?', free)
    free_words = re.sub(r'"[^"]*"?', " ", free).strip()
    if not free_words:
        return Interpretation(original, original, free, [])

    vocab = load_vocabulary(conn, member_id)
    rest, applied = read_names(free_words, vocab)
    rest, dated = read_dates(rest, today)
    rest, kinds = read_kinds(rest, vocab)
    applied += dated + kinds
    used_llm = False
    if not applied and (settings.nl_filters_llm if use_llm is None else use_llm) and len(free_words.split()) >= 4:
        modelled = _ask_model(free_words, today)
        if modelled:
            used_llm = True
            words = next((a.value for a in modelled if a.operator == "_words"), "")
            applied = [a for a in modelled if a.operator != "_words"]
            rest = words

    if not applied:
        return Interpretation(original, original, free, [])
    typed_pairs = set()
    for token in typed_ops:
        name, _, value = token.lstrip("-").partition(":")
        typed_pairs.add((search_query.ALIASES.get(name.lower(), name.lower()), value.strip('"').lower()))
    applied = [a for a in applied if (a.operator, a.value.lower()) not in typed_pairs]
    residual = " ".join([_clean(rest, True)] + phrases).strip()
    parts = typed_ops + [f"{a.operator}:{_quote(a.value)}" for a in applied] + ([residual] if residual else [])
    return Interpretation(original, " ".join(parts), residual, applied, used_llm)
