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


# These layouts provide attribution in the front matter and name the author
# again when the reasons begin. Use both signals before accepting a court voice.
_NAME = r"[^\W\d_]+(?:[’'\-][^\W\d_]+)*"
_SCC_COVER = re.compile(r"^\s*SUPREME COURT OF CANADA\s*$", re.I | re.M)
_SCC_SEPARATE = re.compile(
    rf"^[ \t]*(dissenting|concurring)\s+(?:reasons\s*:\s*)?({_NAME})\s+(?:C\s*\.\s*)?J\.",
    re.I | re.M,
)
_SCC_AUTHOR_NAME = rf"{_NAME}(?: and {_NAME})*"
_SCC_COVER_SPLIT = re.compile(
    rf"^[ \t]*(?:joint )?reasons[ \t]{{2,}}({_SCC_AUTHOR_NAME})[ \t]+(?:C\s*\.\s*)?JJ?\.[^\n]*"
    r"\n[ \t]*(dissenting|concurring)\b",
    re.I | re.M,
)
_SCC_DELIVERY = re.compile(
    r"^[ \t]*The (?P<lead>judgment of .{1,240}?|reasons of .{1,200}?|following are the (?:[a-z]+ )?reasons)"
    r"(?:\s+(?:was|were))?\s+delivered\s+by[ \t]*$",
    re.I | re.M | re.S,
)
_SCC_AUTHOR = re.compile(rf"\s*({_SCC_AUTHOR_NAME})[ \t]+(?:C\s*\.\s*)?JJ?\.[ \t]*[—–-]", re.I)
_UK_CITATION = re.compile(r"^[ \t]*\[20\d{2}\]\s+(?:UKSC|UKPC)\s+\d+", re.I | re.M)
_UK_PANEL = re.compile(r"^[ \t]*before:?\s*(.+?)^[ \t]*judgment given on\b", re.I | re.M | re.S)
_UK_TITLE = rf"(?:Lord|Lady|Sir)\s+{_NAME}"
_UK_AUTHOR = re.compile(rf"\b({_UK_TITLE})", re.I)
_UK_HEADING = re.compile(
    rf"^[ \t]*(?P<lead>{_UK_TITLE}(?:[ \t]+and[ \t]+{_UK_TITLE})*)"
    r"(?:\s*\((?P<note>[^():]{1,230})\))?[ \t]*:[ \t]*$",
    re.I | re.M,
)


def _scc_boundaries(text: str) -> list[tuple[int, Opinion]]:
    # The reported headnote can itself say "Held" or summarize a dissent.
    # Start a judicial voice only where the full reasons identify their author.
    cover = text[:3200]
    declared = {author.casefold(): "dissent" if role.casefold() == "dissenting" else "concurrence"
                for role, author in _SCC_SEPARATE.findall(cover)}
    declared.update({author.casefold(): "dissent" if role.casefold() == "dissenting" else "concurrence"
                     for author, role in _SCC_COVER_SPLIT.findall(cover)})
    results = [(0, Opinion("summary"))]
    for match in _SCC_DELIVERY.finditer(text):
        name = _SCC_AUTHOR.match(text[match.end():match.end() + 160])
        author = name[1].casefold() if name else None
        lead = match["lead"].casefold()
        role = declared.get(author)
        if role is None:
            if "dissenting reasons" in lead:
                role = "dissent"
            elif "concurring reasons" in lead:
                role = "concurrence"
            else:
                court = lead.startswith("judgment of ") or lead == "reasons of the court"
                role = "court" if author and court else "separate"
        results.append((match.start(), Opinion(role, author)))
    return results


def _uk_boundaries(text: str) -> list[tuple[int, Opinion]]:
    cover = text[:4200]
    panel = _UK_PANEL.search(cover)
    line_break = r"(?<=\w)-[ \t]*\r?\n[ \t]*(?=\w)"
    judges = {m[1].split()[-1].casefold() for m in _UK_AUTHOR.finditer(
        re.sub(line_break, "-", panel[1]))} if panel else set()
    headings = list(_UK_HEADING.finditer(text))
    results = [(0, Opinion("summary"))]
    for match in headings:
        author = " ".join(match["lead"].casefold().split())
        note = re.sub(line_break, "-", match["note"] or "").casefold()
        if re.search(r"\bdissent", note):
            role = "dissent"
        elif re.search(r"\bconcurr", note):
            role = "concurrence"
        else:
            joined = note if re.match(r"with whom\b", note) and re.search(r"\bagree(?:s)?\b", note) else ""
            votes = {m[1].split()[-1].casefold() for m in _UK_AUTHOR.finditer(author + " " + joined)}
            # Each judge may vote with different opinions on different issues.
            # Treat an unknown split as a separate voice unless a majority is stated.
            majority = bool(judges) and len(judges & votes) > len(judges) // 2
            sole_reasons = bool(judges) and len(headings) == 1 and bool(judges & votes) and not note
            role = "court" if majority or sole_reasons else "separate"
        results.append((match.start(), Opinion(role, author)))
    return results


def opinion_regions(parts: list[str]) -> list[list[tuple[str, Opinion | None]]]:
    """Annotate pieces in reading order, splitting a piece at an internal role boundary."""
    joined = "\n\n".join(parts)
    if _SCC_COVER.search(joined[:1200]):
        declared = _scc_boundaries(joined)
    elif _UK_CITATION.search(joined[:1200]) and _UK_PANEL.search(joined[:4200]):
        declared = _uk_boundaries(joined)
    else:
        declared = []

    # Keep the existing header path for ordinary slip opinions. The document
    # profile takes precedence when a cover identifies a supported layout.
    boundaries = iter(declared)
    upcoming = next(boundaries, None)
    active = None
    offset = 0
    indexed = []
    for part in parts:
        segments = []
        position = 0
        if not declared:
            active = update_opinion(active, opinion_header(part))
        elif (header := opinion_header(part)) and header.role == "annex":
            active = header
        while upcoming and upcoming[0] < offset + len(part):
            start, voice = upcoming
            cut = max(0, start - offset)
            if cut > position:
                segments.append((part[position:cut], active))
            position, active = cut, voice
            upcoming = next(boundaries, None)
        segments.append((part[position:], active))
        indexed.append(segments)
        offset += len(part) + 2
    return indexed
