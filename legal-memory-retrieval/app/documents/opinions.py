"""Recognize source boundaries from headings in indexed judgments."""
from __future__ import annotations

import re
from dataclasses import dataclass

DECISION_TYPE = r"(^|[ -])(judg(e)?ment|award|order|decision|ruling)$"
_OTHER_VOICE = re.compile(
    r"\b(?:syllabus|dissent(?:ing)?|concurr(?:ence|ing)|submissions? (?:of|for|on behalf)|"
    r"(?:appellant|respondent|petitioner).?s (?:submissions?|arguments?))\b",
    re.I,
)
_SEPARATE_HEADER = re.compile(r"^\s*(?:syllabus\s*$|[A-Z .’'-]+,\s*(?:C\.\s*)?J\.,\s*(?:dissenting|concurring)\b)", re.M)
_OPERATIVE = re.compile(
    r"\b(?:it is so ordered|no order as to costs?|hereby (?:ordered|dismissed|set aside|allowed|directed)|"
    r"(?:appeal|petition|judgment|order)\b[^.!?]{0,65}\b(?:is|are)\s+(?:partly\s+)?"
    r"(?:allowed|affirmed|reversed|vacated|remanded|dismissed|set aside)|"
    r"is (?:hereby )?(?:affirmed|set aside|found to be legally tenable)|"
    r"we (?:therefore |accordingly )?(?:reverse|vacate|affirm|remand|dismiss)|"
    r"we (?:do not reach|have no occasion to address)|"
    r"the (?:appellant|respondent) is directed to approach)\b",
    re.I,
)
_FINDING = re.compile(
    r"\b(?:we (?:therefore |accordingly |thus )?(?:hold|find|conclude|agree)|"
    r"this court (?:holds|finds|concludes)|the tribunal (?:finds|holds|concludes)|"
    r"(?:we|the tribunal) (?:are|is) of the (?:considered )?view)\b",
    re.I,
)
_ATTRIBUTED_ARGUMENT = re.compile(
    r"\b(?:counsel|applicant|appellant|respondent|petitioner)\b[^.!?]{0,75}"
    r"\b(?:submits?|submitted|contends?|contended|argues?|argued|urges?|urged)\b",
    re.I,
)
_EARLIER_DECISION = re.compile(
    r"\b(?:lower court|court below|court of appeals|commission|trial court)\b[^.!?]{0,70}"
    r"\b(?:held|found|stated|concluded|ruled)\b",
    re.I,
)

_COURT = re.compile(
    r"^(?:opinion (?:of|for) the court|majority (?:opinion|judgment)|per curiam)[.:]?$", re.I,
)
_DELIVERED = re.compile(
    r"^(?:justice |judge )?([A-Z][A-Za-z .’'-]{1,40}?)\s+delivered the opinion of the court\b",
)
_SEPARATE = re.compile(
    r"^(?:(?:JUSTICE|JUDGE|LORD|LADY)\s+)?([A-Z][A-Za-z .’'-]{1,38}?),\s*"
    r"(?:(?:C\.\s*)?J\.,\s*)?"
    r"(concurring in part and dissenting|dissenting in part and concurring|concurring|dissenting)\b",
)
_SECONDARY = re.compile(
    r"^(syllabus|headnote|summary of (?:the )?(?:judgment|opinion)|"
    r"appendi(?:x|ces)|annex(?:ure)?)(?:\s+(?:[A-Z]|\d+))?[.:]?$", re.I,
)


@dataclass(frozen=True)
class Opinion:
    role: str
    author: str | None = None

    @property
    def label(self) -> str:
        role = {"court": "Opinion of the court", "dissent": "Dissent",
                "concurrence": "Concurrence", "separate": "Separate opinion"}[self.role]
        return f"{role} ({self.author.title()})" if self.author else role


def opinion_header(text: str) -> Opinion | None:
    """Return an explicit role or a boundary for secondary material."""
    court = None
    for raw in text.splitlines()[:10]:
        line = " ".join(raw.split())
        if match := _SEPARATE.match(line):
            author, phrase = match.groups()
            role = "separate" if " in part and " in phrase else ("dissent" if phrase == "dissenting" else "concurrence")
            return Opinion(role, author.casefold())
        if match := _SECONDARY.fullmatch(line):
            return Opinion("summary" if match[1].lower().startswith(("syllabus", "headnote", "summary")) else "annex")
        if match := _DELIVERED.match(line):
            return Opinion("court", match[1].casefold())
        if _COURT.fullmatch(line):
            court = Opinion("court")
    return court


def update_opinion(active: Opinion | None, header: Opinion | None) -> Opinion | None:
    if header and active and header.role == active.role and header.author is None:
        return active
    return header or active


def passage_role(text: str, section: str = "") -> str | None:
    """Identify explicit deciding language conservatively in an attributed passage."""
    if _OTHER_VOICE.search(section) or _SEPARATE_HEADER.search("\n".join(text.splitlines()[:10])):
        return None
    flat = " ".join(text.split())
    for role, pattern in (("Operative order", _OPERATIVE), ("Deciding finding", _FINDING)):
        for match in pattern.finditer(flat):
            prior = flat[max(0, match.start() - 120):match.start()]
            if not (_ATTRIBUTED_ARGUMENT.search(prior) or _EARLIER_DECISION.search(prior)):
                return role
    return None
