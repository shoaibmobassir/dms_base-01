"""What kind of KM question is this? Cheap regex classification.

A question may carry several needs at once ("who is on the Acme deal and
what is the long stop date?"), so this returns flags, not a single label.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

_PEOPLE_RE = re.compile(
    r"\bwho\b[^?]{0,40}\b(work|working|worked|staff|staffed|lead|leads|led|leading|handl|responsible|"
    r"in the firm|at the firm|in our firm|on the team|on this|expert|specialis|specializ|sits|based|"
    r"acted for|act for|advised|contact|ran|involved|assigned)"
    r"|\b(lawyers?|partners?|associates?|counsel|people|colleagues?)\b[^?]{0,15}\b(on|for|who|involved|assigned)\b"
    r"|\bwhich (partner|associate|counsel|lawyer|member|attorney|colleague|paralegal|junior|person|people)s?\b"
    r"|\b(our|the|matter|deal) team\b|\bteam members?\b|\bstaffed\b|\bexperts? (in|on)\b"
    r"|\bspeciali[sz](e|es|ed|ing|ation|ist)\b|\bknowledge manager\b|\bpoint of contact\b",
    re.I,
)
_OVERVIEW_RE = re.compile(
    r"^\s*(please\s+)?(explain|summari[sz]e|overview|describe|brief me|walk me through|tell me about|"
    r"what is this|what's this|what is going on|status|give me (an|a) (overview|summary|brief))\b",
    re.I,
)
_LIST_RE = re.compile(
    r"\b(which|what|list|all|any)\b[^?]{0,20}\b(matters|cases|deals|mandates|transactions|work|engagements|"
    r"disputes|arbitrations|proceedings)\b"
    r"|\bhave we (done|handled|acted|advised|worked)\b|\bwork (we have|we've) done\b|\bmatters? (involv|for|with)\b",
    re.I,
)

_LEGAL_SPELLINGS = (
    (re.compile(r"\bforce[ -]+(?:majuere|majure|majuer|majeur)\b", re.I), "force majeure"),
    (re.compile(r"\bliqudated damages\b", re.I), "liquidated damages"),
)
_DECISION_QUESTION = re.compile(
    r"\bheld\s+(?:(?:not\s+)?to|that)\b|\b(?:judg(?:e)?ment|ruling|dismissed|upheld)\b"
    r"|\b(?:court|tribunal|arbitrator)\b[^?.!]{0,60}"
    r"\b(?:rules?|ruled|holds?|finds?|found|decid\w*|conclud\w*)\b",
    re.I,
)
_DECISION_FRAMING = re.compile(
    r"\b(?:held|holds?|rules?|ruled|ruling|finds?|found|decid\w*|conclud\w*|judg(?:e)?ment|"
    r"court|tribunal|arbitrator|cases?|constitut\w*|qualif\w*|event|dismissed|upheld|"
    r"following|whether|where|when|how|show|give|list)\b|['’]s\b",
    re.I,
)
_HOLDING_QUESTION = re.compile(
    r"\bheld\s+(?:(?:not\s+)?to|that)\b|\b(?:upheld|affirmed|set aside|remanded|dismissed)\b"
    r"|\b(?:court|tribunal|arbitrator|majority|bench)\b[^?.!]{0,60}"
    r"\b(?:holds?|held|rules?|ruled|finds?|found|decid\w*|conclud\w*|award\w*|settl\w*|"
    r"grant\w*|den(?:y|ied)|dismiss\w*|affirm\w*|reject\w*|adjudicat\w*)\b"
    r"|\bhow did .{0,65}\b(?:dispose of|rule on)\b"
    r"|\b(?:did|does)\b[^?.!]{0,75}\b(?:uphold|remand|vacate|award costs|grant a stay)\b"
    r"|\b(?:what|where)\s+(?:was|is)\s+(?:the\s+)?(?:holding|ruling|disposition|outcome)\b"
    r"|\b(?:was|were)\b[^?.!]{0,100}\bbinding\b[^?.!]{0,60}\b(?:appeal|petition)\b"
    r"|\bdelay\s+(?:was\s+)?(?:excused|condoned)\b",
    re.I,
)
_REASONING_QUESTION = re.compile(
    r"\bwhy\b|\b(?:require[sd]?|requirements?|need(?:s|ed)?|prerequisite|mandatory|proof|criterion|burden|threshold)\b"
    r"|\b(?:what|which)\s+(?:legal |evidentiary )?(?:test|standard|evidence|reason)\b",
    re.I,
)


def normalize_legal_spelling(question: str) -> str:
    """Correct specific legal phrases without rewriting names, amounts or scope."""
    for pattern, spelling in _LEGAL_SPELLINGS:
        question = pattern.sub(spelling, question)
    return question


def decision_topic(question: str) -> str | None:
    """Terms for an additional, high-precision lookup of outcome evidence."""
    if len(question) > 500 or not _DECISION_QUESTION.search(question):
        return None
    topic = _DECISION_FRAMING.sub(" ", question).strip()
    return topic or None


def asks_for_holding(question: str) -> bool:
    """Recognize requests for an outcome or finding, including terse research queries."""
    return len(question) <= 500 and bool(_HOLDING_QUESTION.search(question))


def asks_about_reasoning(question: str) -> bool:
    return bool(_REASONING_QUESTION.search(question))


@dataclass
class KMIntent:
    people: bool = False
    overview: bool = False
    matter_list: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def classify(question: str, *, scoped: bool = False) -> KMIntent:
    q = (question or "").strip()
    words = len(q.split())
    overview = bool(_OVERVIEW_RE.search(q)) or (scoped and words <= 3)
    return KMIntent(
        people=bool(_PEOPLE_RE.search(q)),
        overview=overview,
        matter_list=bool(_LIST_RE.search(q)),
    )
