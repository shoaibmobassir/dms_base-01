"""Same-matter agreement families and verbatim clause changes from separate instruments."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

_WORD_DATE = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
DATE_TEXT = rf"(?:\d{{1,2}}\s*(?:st|nd|rd|th)\s+day\s+of\s+{_WORD_DATE}\s*,?\s+\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|{_WORD_DATE}\s+\d{{1,2}}\s*,?\s+\d{{4}}|\d{{1,2}}\s+{_WORD_DATE}\s*,?\s+\d{{4}})"
_DATE = re.compile(DATE_TEXT, re.I)

_TITLE = re.compile(r"^(?:(?:\w+|\d+)\s+)?(?:amendment|addendum)(?:\s+(?:no\.?\s*)?\d+)?\s+to\s+(.+)$", re.I)
_REFERENCE = re.compile(
    rf"\b(?P<title>[\w’'&-]+(?:\s+[\w’'&-]+){{0,9}}\s+Agreement|Agreement|Lease)"
    rf"\s+(?:originally\s+)?dated\s+(?P<date>{DATE_TEXT})\b",
    re.I,
)
_AMENDS = re.compile(r"\b(?:hereby\s+amends?|amends)\s+(?:section|clause|article)\s+[\d.]+\s+of\s+(?:the\s+)?", re.I)
_BASE_STOP = re.compile(r"\s+(?:dated|by and between|as of|effective)\b|[,(]", re.I)
_BASE_PREFIX = re.compile(r"^(?:(?:that certain|the|original|to|of)\s+)+", re.I)
_PLEADING = re.compile(r"\b(?:application|written statement|pleading|petition|motion|tribunal)\b", re.I)
_NUMBER = r"\d+(?:\.\d+)*(?:\([a-z]\))?"
_REFERENCE_ID = re.compile(rf"\b(?:section|clause|article)\s+({_NUMBER})\b", re.I)
_NUMBERED = re.compile(rf"^({_NUMBER})[.\t ]\s*(?=\D)", re.I)
_EDIT = re.compile(r"\b(?:hereby (?:amended|deleted|replaced|extended|restated|added)|"
                   r"(?:amends|replaces|restates|deletes|extends)\s+(?:section|clause|article))\b", re.I)
_TABLE = re.compile(r"^\s*existing date\s*\n\s*(?:extended|amended|replacement|new) date\s*$", re.I | re.M)
_TABLE_ROW = re.compile(r"^[ \t]*\(([^\n()]{6,100})\)[ \t]*[–—-][^\n]*\n[ \t]*([^\n]+)", re.M)


@dataclass(frozen=True)
class AgreementDocument:
    document_id: str
    matter_id: str
    title: str
    text: str
    recorded_at: datetime
    version_id: str | None = None


@dataclass(frozen=True)
class AgreementLink:
    amendment: AgreementDocument
    agreement: AgreementDocument
    quote: str


@dataclass(frozen=True)
class ClauseEdit:
    document: AgreementDocument
    clause: str
    quote: str
    value: str


def parsed_date(text: str) -> date | None:
    value = re.sub(r"\s*,\s*", " ", " ".join(text.split()))
    value = re.sub(r"^(\d{1,2})\s*(?:st|nd|rd|th)\s+day\s+of\s+", r"\1 ", value, flags=re.I)
    for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _title(text: str) -> str:
    return re.sub(r"\.(?:pdf|docx?|txt|html?)$", "", text.strip(), flags=re.I)


def _key(text: str) -> str:
    text = _BASE_PREFIX.sub("", _title(text))
    text = _BASE_STOP.split(text, 1)[0]
    key = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    return "lease agreement" if key == "lease" else key


def _intent(doc: AgreementDocument) -> tuple[str, date | None, str] | None:
    if _PLEADING.search(doc.title):
        return None
    title = _TITLE.match(_title(doc.title))
    given_clause = _AMENDS.search(doc.text[:10000])
    if not (title or given_clause):
        return None
    target = _key(title[1]) if title else ""
    if target:
        if target == "lease agreement":
            name = r"lease(?:\s+agreement)?"
        else:
            name = r"\s+".join(map(re.escape, target.split()))
        exact = re.compile(rf"\b{name}\s+(?:originally\s+)?dated\s+(?P<date>{DATE_TEXT})", re.I)
        matching = [(m, target) for m in exact.finditer(doc.text[:14000])
                    if not re.search(r"(?:amendment|addendum)\s+to\s*$", doc.text[max(0, m.start()-28):m.start()], re.I)]
    else:
        # Only the named agreement immediately after the operative phrase is a candidate.
        assert given_clause is not None
        ref = _REFERENCE.match(doc.text, given_clause.end())
        matching = [(ref, _key(ref["title"]))] if ref else []
    if matching:
        ref, key = matching[0]
        return target or key, parsed_date(ref["date"]), ref[0]
    return (target, None, title[0]) if title and target else None


def _base_date(doc: AgreementDocument) -> date | None:
    opening = doc.text[:8500]
    matches = re.finditer(rf"\b(?:effective date\s*:\s*|dated\s+(?:as of\s+)?|made\s+as of\s+)({DATE_TEXT})",
                          opening, re.I)
    return next((day for m in matches if (day := parsed_date(m[1]))), None)


def _matches(target: str, title: str) -> bool:
    return target == title or title.startswith(target + " ")


def link_amendments(documents: list[AgreementDocument]) -> list[AgreementLink]:
    """Link only to a unique identified base in the same matter."""
    bases: dict[str, list[AgreementDocument]] = defaultdict(list)
    pending = []
    for doc in documents:
        intent = _intent(doc)
        if intent:
            pending.append((doc, intent))
        elif not _TITLE.match(_title(doc.title)) and not _PLEADING.search(doc.title):
            bases[doc.matter_id].append(doc)
    links = []
    for doc, (target, asserted_date, quote) in pending:
        same_matter = bases[doc.matter_id]
        candidates = [other for other in same_matter if _matches(target, _key(other.title))]
        if target == "agreement" and asserted_date:
            candidates = [other for other in same_matter if re.search(r"\bagreement\b", other.title, re.I)]
        if asserted_date:
            dated = [(other, _base_date(other)) for other in candidates]
            matching_date = [other for other, day in dated if day == asserted_date]
            candidates = matching_date or [other for other, day in dated if day is None]
        if len(candidates) == 1:
            links.append(AgreementLink(doc, candidates[0], quote))
    return links


def _clause_label(label: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", label.lower()))


def amendment_edits(doc: AgreementDocument) -> list[ClauseEdit]:
    out = []
    # EDGAR reports can flatten a two-column amendment table into successive lines.
    if table := _TABLE.search(doc.text):
        segment = doc.text[table.end():].split("\n 3.", 1)[0]
        for m in _TABLE_ROW.finditer(segment):
            value = m[2].strip()
            if _DATE.fullmatch(value) or re.match(r"^\d+\s+(?:business\s+)?days?\b", value, re.I):
                out.append(ClauseEdit(doc, _clause_label(m[1]), m[0].strip(), value))
    for line in doc.text.splitlines():
        text = line.strip()
        if len(text) < 25 or not _EDIT.search(text):
            continue
        refs = list(dict.fromkeys(m[1].lower() for m in _REFERENCE_ID.finditer(text)))
        # A paragraph naming multiple sections does not say which one supplies its edit.
        if len(refs) == 1:
            out.append(ClauseEdit(doc, refs[0], text, text))
    return out


def family_edits(agreement: AgreementDocument, links: list[AgreementLink]) -> list[ClauseEdit]:
    """Return the base wording plus operative edits from its linked instruments."""
    base = [
        ClauseEdit(agreement, m[1].lower(), text, text)
        for line in agreement.text.splitlines() if (text := line.strip())
        if (m := _NUMBERED.match(text)) and len(text[m.end():].split()) >= 3
    ]
    return base + [
        edit for link in links if link.agreement.document_id == agreement.document_id
        for edit in amendment_edits(link.amendment)
    ]
