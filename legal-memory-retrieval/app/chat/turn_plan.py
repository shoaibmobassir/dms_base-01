"""Work out what a question is about before the Assistant answers it (plan 38, phase 2).

The lawyer types a question; nothing has to be set first. For each turn this module decides:

- **scope**: one matter, one client's matters, the whole firm, only the attached files (or the workbench workspace);
- **mode**: cite, reason, research or review (the answer shapes in ``system_prompt._MODE_INSTRUCTIONS``);
- **forum**: the legal system and court the answer is for (drives binding labels in research);
- **sources**: firm records, authorities, attached files, web (web arrives with phase 4 and stays off here);
- **deliverable**: answer, memo, table, tracked edits or a new document.

Each decision carries a confidence and a plain ``why``, and the result is streamed as the turn's first event so the
composer chips can show what was used. Stages run cheapest first:

1. deterministic: the lawyer's own choices (chips, the conversation's matter), attachments, matter codes, matter and
   document numbers, docket numbers, and wording;
2. resolver: matter and client names against the matter directory, with the ethical-wall ACL in SQL, so a matter the
   member cannot see never resolves and is never offered as a candidate;
3. optionally a small model, only for mode and deliverable when the wording leaves them open. It never picks a matter.

Confidence policy: high and medium choices are applied (medium is shown as an assumption the lawyer can change); a
low-confidence scope is not guessed: the plan carries ``ask`` with the candidate matters and the turn asks which one.
A choice the lawyer made stays until they change it; the planner never overrides it.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

log = logging.getLogger(__name__)

MODES = ("cite", "reason", "research", "review")
DELIVERABLES = ("answer", "memo", "table", "edits", "document", "presentation")
LEGAL_SYSTEMS = ("international", "india", "us")
SCOPE_KINDS = ("matter", "client", "firm", "attachments")

HIGH, MEDIUM, LOW = "high", "medium", "low"


@dataclass
class ScopeChoice:
    kind: str = "firm"  # matter | client | firm | attachments | workspace
    matter_ids: list[str] = field(default_factory=list)
    label: str = "All matters you can access"
    confidence: str = HIGH
    why: str = "No matter or client is named, so the whole firm's records are searched."
    source: str = "default"  # lawyer | conversation | workspace | text | docket | resolver | earlier_turn | default
    matters: list[dict[str, Any]] = field(default_factory=list)  # {matter_id, matter_code, title, client_name, ...}
    client: str | None = None
    note: str | None = None  # e.g. the question names another matter than the one the conversation is limited to


@dataclass
class ModeChoice:
    value: str = "cite"
    confidence: str = MEDIUM
    why: str = "A question about the records: every statement is tied to a quoted passage."
    source: str = "default"


@dataclass
class ForumChoice:
    legal_system: str | None = None
    court: str | None = None
    label: str = "Not set"
    confidence: str = HIGH
    why: str = "No matter or legal system is named."
    source: str = "default"


@dataclass
class DeliverableChoice:
    value: str = "answer"
    confidence: str = HIGH
    why: str = "A written answer."
    source: str = "default"


@dataclass
class TurnPlan:
    scope: ScopeChoice = field(default_factory=ScopeChoice)
    mode: ModeChoice = field(default_factory=ModeChoice)
    forum: ForumChoice = field(default_factory=ForumChoice)
    deliverable: DeliverableChoice = field(default_factory=DeliverableChoice)
    sources: dict[str, Any] = field(default_factory=lambda: {"firm": True, "authorities": False,
                                                            "attachments": False, "web": "off"})
    # Set when the scope is too uncertain to guess: what to ask and the choices to offer.
    ask: dict[str, Any] | None = None
    ms: dict[str, float] = field(default_factory=dict)

    def to_event(self) -> dict[str, Any]:
        out = asdict(self)
        out["type"] = "turn_plan"
        return out

    @property
    def matter(self) -> dict[str, str] | None:
        """The one matter this turn is limited to, in the shape the agent's prompt and tools take."""
        if self.scope.kind != "matter" or len(self.scope.matters) != 1:
            return None
        m = self.scope.matters[0]
        out = {"matter_id": m["matter_id"], "matter_code": m.get("matter_code") or m["matter_id"],
               "title": m.get("title") or ""}
        if self.forum.source in ("lawyer", "text") and self.forum.legal_system:
            out["legal_system"] = self.forum.legal_system
        return out


# ---------------------------------------------------------------------------
# Wording
# ---------------------------------------------------------------------------

def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


# The lawyer points at what they attached.
_DEICTIC = _rx(
    r"\b(attached|enclosed|uploaded|the above|(this|these|the|my) (document|file|agreement|contract|draft|note|"
    r"letter|memo|pdf|clause|deed|lease|policy|nda|term sheet|spa|sha|judgment|order|petition|page)s?)\b"
    r"|^\s*(please\s+)?(summari[sz]e|review|check|explain|translate|redline|mark up)\s+(this|these|it)\b"
)
# The lawyer means one particular matter without giving its code ("the Chorzow case", "our deal with Acme").
_NAMES_A_MATTER = _rx(
    r"\b(the|our|that|this)\s+(?:[\w'.-]+\s+){0,5}?(case(?!\s+law)|matter|deal|arbitration|dispute|appeal|"
    r"petition|proceedings?|transaction|mandate|financing|litigation)\b|\s(v|vs|versus)\.?\s"
)

_MODE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("cite", _rx(r"\b(quote|verbatim|exact (words|wording|language)|with citations|cite (the|each|every)|"
                 r"where (exactly )?does (it|the \w+) say|which (clause|paragraph|section|page) says)\b"),
     "The question asks for the exact words of the source."),
    ("review", _rx(r"\b(review|red ?flags?|flag|risky|problematic|unfavou?rable|one-sided|non-standard|deviat\w*|"
                   r"mark ?up|redline|negotiat\w*|push back|checklist|issues do you see|any issues)\b"),
     "The question asks for issues in the documents."),
    ("research", _rx(r"\b(binding|authorit(y|ies)|precedents?|case ?law|jurisprudence|research|legal position|"
                     r"(still )?good law|leading (cases?|decisions?)|persuasive|ratio|obiter|statutory|"
                     r"under (indian|international|[a-z]+) law|what is the law|what does (the )?(\w+ )?law (say|provide)|"
                     r"law say|(has|have) (the|any) (\w+ ){0,4}(courts?|tribunals?) (\w+ ){0,3}held|"
                     r"(did|do) the courts hold|courts? (have|has) held|memo(randum)?)\b"),
     "The question asks for the legal position and authorities."),
    ("reason", _rx(r"\b(should (we|i|the client|our client|clients)|advise (on|whether|the client|us|me|clients)|"
                   r"advice on|strategy|strategic|assess|analy[sz]e|evaluate|compare|comparison|pros and cons|"
                   r"options|recommend\w*|likely|chances?|prospects|weigh|implications?|what happens if|"
                   r"consequences?|is it worth|worth (challenging|pursuing|appealing))\b"),
     "The question asks for a judgement, so the answer explains its reasoning first."),
)
# Risk words are a review only when there are documents to review ("assess the risk that the court ..." is not).
_RISK_WORDS = _rx(r"\b(risks?|exposure|issues? (in|with)|problems? (in|with)|weakness\w*|gaps?|inconsisten\w+|"
                  r"liabilit(y|ies) (in|under))\b")
_DOCUMENT_WORDS = _rx(r"\b(attached|clauses?|contract|agreement|draft|documents?|pleadings?|petition|memorandum|"
                      r"term sheet|spa|sha|nda|lease|policy|deed|letter|terms|filing|transaction documents)\b")

_DELIVERABLE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("presentation", _rx(r"\b(slides?|slide deck|deck|power ?point|pptx|presentation|pitch deck)\b"),
     "The question asks for slides."),
    ("edits", _rx(r"\b(redline|mark ?up|tracked? changes|suggest (changes|edits|wording)|propose (changes|edits|"
                  r"wording)|(amend|revise|edit|rewrite|tighten|fix|reword) (this|the|that|clause|section|paragraph|"
                  r"draft|wording))\b"),
     "The question asks for changes to a document."),
    ("document", _rx(r"\b(draft|prepare|write|create|generate|produce)\s+(me\s+)?(an?|the|our)?\s*(short\s+|first\s+)?"
                     r"(letter|notice|reply|response|agreement|contract|petition|application|affidavit|email|"
                     r"brief|submissions?|clause|document|word document|docx|board resolution|undertaking|"
                     r"rejoinder|written statement|legal notice)\b"),
     "The question asks for a new document."),
    ("table", _rx(r"\b(table|spreadsheet|excel|chronology|timeline|tabulate|matrix|tracker|"
                  r"side[- ]by[- ]side|with columns)\b"),
     "The question asks for a table."),
    ("memo", _rx(r"\b(memo(randum)?|research note|note on the law|opinion on)\b"),
     "The question asks for a memo."),
)

# Explicit legal systems and courts in the question.
# A court of "*" means the words found name the court (a US circuit or district).
_US_STATES = (r"new york|california|delaware|texas|florida|illinois|massachusetts|new jersey|pennsylvania|"
              r"washington|georgia|ohio|michigan|virginia")
_FORUM_RULES: tuple[tuple[str, str | None, re.Pattern[str]], ...] = (
    ("us", "Supreme Court of the United States",
     _rx(r"\bSCOTUS\b|\bsupreme court of the united states\b|\bU\.\s?S\. supreme court\b|\bUS supreme court\b")),
    ("us", "*", _rx(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|D\.C\.|federal) "
                    r"circuit\b|\b\d{1,2}(?:st|nd|rd|th|d) Cir\.")),
    ("us", "*", re.compile(r"\b[NSEWCM]\.D\.\s?(?:N\.Y|Cal|Tex|Ill|Fla|Pa|Va|Ga|Mich|Ohio|Wash|La|Ala|Tenn|Ind|Okla|Wis|"
                           r"Mo|N\.C)\.?|\bD\.\s?(?:Del|Mass|N\.J|Md|Colo|Ariz|Conn|Minn|Or|Nev|D\.C)\.")),
    ("us", None, _rx(r"\b(?:US|U\.S\.|United States|American) (?:federal )?law\b|\bunder (?:" + _US_STATES + r") law\b|"
                     r"\b\d+ U\.S\.C\.|\bFRCP\b|\bfederal rules of civil procedure\b|\bFERC\b|\bSEC rule\b|"
                     r"\b\d{1,4} U\.S\. \d{1,4}\b|\b\d{1,4} F\.\s?(?:2d|3d|4th) \d{1,5}\b|\bF\. Supp\.")),
    ("india", "Supreme Court of India", _rx(r"\bsupreme court of india\b|\bSCI\b")),
    ("india", "Appellate Tribunal for Electricity", _rx(r"\bAPTEL\b|appellate tribunal for electricity")),
    ("india", "Central Electricity Regulatory Commission", _rx(r"\bCERC\b|central electricity regulatory commission")),
    ("india", None, _rx(r"\b(indian law|under indian|in india|india's|electricity act|companies act,? 2013|"
                        r"arbitration and conciliation act|SEBI|NCLT|NCLAT|high court|[A-Z]{0,3}ERC)\b")),
    ("international", "Permanent Court of International Justice",
     _rx(r"\bPCIJ\b|permanent court of international justice")),
    ("international", "United Nations Security Council",
     _rx(r"\b(UNSC|security council|chapter vii)\b|\bresolutions? \d{1,4} ?\(\d{4}\)")),
    ("international", None, _rx(r"\b(international law|public international|ICJ|league of nations|treaty law|"
                                r"customary international)\b")),
)
_SYSTEM_LABEL = {"international": "International", "india": "India", "us": "United States"}
# The lawyer asks for the web; the question needs current outside facts.
_WEB_ASKED = _rx(r"\b(search (the )?(web|internet)|(on|from) the (web|internet)|online|google|look (it |this )?up "
                 r"online|news (reports?|coverage)|web search)\b")
_CURRENT = _rx(r"\b(latest|current(ly)?|recent(ly)?|today|this (week|month|year)|new (rules?|regulations?|circular|"
               r"notification|amendment)|amended|amendment|notification|circular|press release|in force now|"
               r"still in force|any changes?)\b")


def plan_web(conn, question: str, scope_ids: list[str], choice: str | None = None) -> tuple[str, str]:
    """off | suggest | on for this turn, with why. The lawyer's chip ("on"/"off") decides within the firm's rules."""
    from app.research.web import policy

    try:
        mode = policy.mode(conn)
        opted = policy.opted_out(conn, scope_ids)
    except Exception:  # a settings problem leaves the web off, never fails the turn
        return "off", "Web research is not available."
    if mode == "off":
        return "off", "Web research is off for this firm."
    if opted:
        return "off", "A matter in play is marked 'no external research'."
    if choice == "off":
        return "off", "You turned web search off for this conversation."
    if choice == "on":
        return "on", "You turned web search on for this conversation."
    if _WEB_ASKED.search(question or ""):
        return "on", "You asked to search the web."
    if _CURRENT.search(question or ""):
        return ("on", "The question needs current outside facts.") if mode == "auto" else (
            "suggest", "Current outside facts may help: the Assistant will offer to search the web.")
    return "off", "The firm's records and authorities should answer this."
KM_PEOPLE = _rx(r"^\s*who\b|\bwho (led|leads|handled|worked|is (an )?expert)|\bexperts? (in|on)\b|"
                r"\bwhich (partner|associate|counsel|lawyer)s?\b")


def classify_wording(question: str) -> tuple[ModeChoice, DeliverableChoice]:
    """Mode and deliverable from the question's wording alone (stage 1)."""
    q = question or ""
    modes = [(m, why) for m, rx, why in _MODE_RULES if rx.search(q)]
    if _RISK_WORDS.search(q) and _DOCUMENT_WORDS.search(q) and not any(m == "review" for m, _ in modes):
        modes.insert(next((i for i, (m, _) in enumerate(modes) if m != "cite"), len(modes)),
                     ("review", "The question asks for issues in the documents."))
    if KM_PEOPLE.search(q):  # "who led our work on X?" is a lookup, whatever words follow
        modes = [(m, why) for m, why in modes if m == "cite"]
    deliverables = [(d, why) for d, rx, why in _DELIVERABLE_RULES if rx.search(q)]

    deliverable = DeliverableChoice()
    if deliverables:
        d, why = deliverables[0]
        deliverable = DeliverableChoice(d, HIGH if len(deliverables) == 1 else MEDIUM, why, "text")

    if modes:
        m, why = modes[0]  # rules are in priority order: an explicit ask for quotes wins
        confidence = HIGH if len(modes) == 1 else MEDIUM
        mode = ModeChoice(m, confidence, why, "text")
    elif deliverable.value == "memo":
        mode = ModeChoice("research", MEDIUM, "A memo sets out the legal position with its authorities.", "text")
    elif deliverable.value == "edits":
        mode = ModeChoice("review", MEDIUM, "Changes to a document start from its issues.", "text")
    else:
        mode = ModeChoice()
    if deliverable.value == "memo" and mode.value != "research" and mode.source == "text" and mode.confidence == HIGH:
        mode = ModeChoice(mode.value, MEDIUM, mode.why, "text")
    return mode, deliverable


def forum_in_text(question: str) -> ForumChoice | None:
    for system, court, rx in _FORUM_RULES:
        hit = rx.search(question or "")
        if hit:
            if court == "*":
                court = " ".join(hit.group(0).split())
                court = court[0].upper() + court[1:]
            label = court or _SYSTEM_LABEL[system]
            return ForumChoice(system, court, label, HIGH, f"The question names {hit.group(0).strip()}.", "text")
    return None


def _forum_from_matters(matters: list[dict[str, Any]], confidence: str) -> ForumChoice | None:
    from app.research.legal_systems import forum_from_matter

    forums = {(f.legal_system, f.court) for f in (forum_from_matter(m) for m in matters) if f.legal_system}
    systems = {s for s, _ in forums}
    if len(systems) != 1:
        return None
    system = systems.pop()
    courts = {c for _, c in forums if c}
    court = courts.pop() if len(courts) == 1 else None
    label = court or _SYSTEM_LABEL.get(system, system.title())
    why = ("From the matter's jurisdiction and court." if len(matters) == 1
           else "Every matter in scope is before the same legal system.")
    return ForumChoice(system, court, label, confidence, why, "matter")


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

def _matter_dict(m: Any) -> dict[str, Any]:
    d = m.to_dict() if hasattr(m, "to_dict") else dict(m)
    keep = ("matter_id", "matter_code", "matter_number", "title", "client_name", "jurisdiction", "court")
    return {k: d.get(k) for k in keep}


def _shown(m: dict[str, Any]) -> str:
    return (m.get("title") or "").split(" — ")[0].strip() or (m.get("matter_number") or m.get("matter_code") or m["matter_id"])


def _label(matters: list[dict[str, Any]]) -> str:
    return ", ".join(_shown(m) for m in matters[:3]) + (f" and {len(matters) - 3} more" if len(matters) > 3 else "")


def _accessible(conn, ids: list[str], member_id: str | None) -> list[dict[str, Any]]:
    from app.km.scope import matters_by_ids_or_codes

    with_forum = {m.matter_id: m for m in matters_by_ids_or_codes(conn, ids, member_id)}
    return [_matter_dict(with_forum[i]) for i in ids if i in with_forum]


def _with_forum_fields(conn, matters: list[dict[str, Any]], member_id: str | None) -> list[dict[str, Any]]:
    """Resolver candidates lack jurisdiction/court; read them (and re-check access) in one query."""
    if not matters:
        return []
    return _accessible(conn, [m["matter_id"] for m in matters], member_id)


def _scope_from_choice(conn, choice: dict[str, Any], member_id: str | None, has_attachments: bool) -> ScopeChoice:
    from app.km.scope import resolve_scope_value

    kind = (choice.get("kind") or "").lower()
    value = str(choice.get("value") or "").strip()
    if kind == "firm":
        return ScopeChoice(why="You chose to search every matter you can access.", source="lawyer")
    if kind == "attachments":
        if has_attachments:
            return ScopeChoice("attachments", label="Attached files only", source="lawyer",
                               why="You chose to work only from the attached files.")
        return ScopeChoice(why="You chose the attached files, but nothing is attached, so the firm's records are "
                               "searched.", source="lawyer", confidence=MEDIUM)
    if kind in ("matter", "client") and value:
        res = resolve_scope_value(conn, kind, value, member_id)
        if res.matters:
            matters = [_matter_dict(m) for m in res.matters]
            if res.kind == "client":
                return ScopeChoice("client", [m["matter_id"] for m in matters], res.label, HIGH,
                                   f"You chose the client {res.label}.", "lawyer", matters, client=res.label)
            return ScopeChoice("matter", [m["matter_id"] for m in matters], _label(matters), HIGH,
                               "You chose this matter.", "lawyer", matters)
    return ScopeChoice(why="The scope you chose is not available to you, so every matter you can access is searched.",
                       source="lawyer", confidence=MEDIUM)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _case_family(conn, question: str, resolution: Any, member_id: str | None, mentions: bool) -> tuple[list[dict], str]:
    """Matters that are proceedings of one case: they share a client and the leading words of their title
    ("Chorzow Factory", "Chorzow Factory Indemnities", "Chorzow Factory Interpretation").

    Found when the question quotes those leading words, or (for a question that plainly means one case) when the
    resolver's near-tied best matches share them. Returns (matters, confidence); ([], "") when there is no family.
    """
    from app.km.scope import ACL_SQL, _MATTER_COLS, _fetch

    top = resolution.top_score
    near = [c for c in resolution.candidates if c["score"] >= top - 0.05 and c.get("client_name")]
    if not near or len({c["client_name"] for c in near}) != 1:
        return [], ""
    stems = [_norm(_shown(c)).split() for c in near]
    prefix: list[str] = []
    for column in zip(*stems):
        if len(set(column)) != 1:
            break
        prefix.append(column[0])
    asked = _norm(question).split()
    quoted = prefix[: next((i for i, w in enumerate(prefix) if w not in asked), len(prefix))]
    if quoted and len(" ".join(quoted)) >= 5:
        stem, confidence = quoted, HIGH if quoted == prefix else MEDIUM
    elif prefix and mentions and top >= 0.55 and len(" ".join(prefix)) >= 5:
        stem, confidence = prefix, MEDIUM
    else:
        return [], ""
    # "I L O Competence Persons Agriculture" when this member can only open the other I L O Competence matters:
    # the question names a matter outside the family, so the family is not what was asked about.
    if stem[0] in asked:
        at = asked.index(stem[0]) + len(stem)
        family_words = {w for st in stems for w in st}
        if any(len(w) >= 4 and w not in family_words and w not in _NOT_A_NAME for w in asked[at:at + 2]) \
                and not _MATTER_NOUN_WORD.match(" ".join(asked[at:at + 1])):
            return [], ""
    rows = _fetch(conn, f"""
        SELECT {_MATTER_COLS}
        FROM matters m JOIN clients cl ON cl.client_id = m.client_id JOIN permissions p ON p.matter_id = m.matter_id
        WHERE {ACL_SQL} AND cl.name = %(client)s
          AND lower(regexp_replace(m.title, '[^A-Za-z0-9]+', ' ', 'g')) LIKE %(stem)s || '%%'
        ORDER BY m.matter_id LIMIT 9""",
        {"member_id": member_id, "client": near[0]["client_name"], "stem": " ".join(stem)})
    if not 2 <= len(rows) <= 8:  # one matter is not a family; dozens (a year-by-year series) are not one case
        return [], ""
    return [_matter_dict(r) for r in rows], confidence


# "the Lotus judgment", "the Danzig matter", "our work on Neuilly?": the words naming a case.
_MATTER_NOUNS = (r"case(?!\s+law)|cases|matters?|judg(e)?ments?|(advisory )?opinions?|orders?|awards?|claims?|"
                 r"disputes?|rulings?|decisions?|proceedings?|appeals?|petitions?|deals?|financing|arbitrations?|"
                 r"transactions?|mandates?|litigation|filings?|pleadings")
_NAMED_CASE = _rx(r"\b(?:the|our|that|this|in|on)\s+((?:[\w'.-]+\s+){1,6}?)(?:" + _MATTER_NOUNS + r")\b")
_WORK_ON = _rx(r"\b(?:work|worked|working|argument)\s+(?:on|for|in)\s+(.{3,90}?)\s*\??\s*$")
_MATTER_NOUN_WORD = _rx(r"^(" + _MATTER_NOUNS + r")$")
# A capitalised word that starts a matter title ("the Acme closing", "titled Order — Wimbledon"), unless it names a
# doctrine rather than the matter ("the Lotus principle").
_PROPER_WORD = re.compile(r"(?<![.?!]\s)(?<!^)\b([A-Z][a-zA-Z]{3,})\b(?!\s+(principle|doctrine|rule|test|standard))")
_NOT_A_NAME = frozenset("""a an and the our this that these those of in on for to with by from at its their his her
    my your same other last first second recent current new old present earlier above attached court courts
    tribunal two three both whole entire relevant main key client's court's firm's""".split())


def _norm(text: str) -> str:
    """Lower-case words joined by single spaces, with spelled-out initials joined ("I L O" -> "ilo")."""
    out: list[str] = []
    run: list[str] = []
    for w in _words(text) + [""]:
        if len(w) == 1 and w.isalpha():
            run.append(w)
            continue
        out.extend(["".join(run)] if len(run) >= 2 else run)
        run = []
        if w:
            out.append(w)
    return " " + " ".join(out) + " "


def _names(question: str) -> list[tuple[str, bool]]:
    """Names the question gives to a case, each with whether it was written as a proper name (capitalised)."""
    found = [m.group(1) for m in _NAMED_CASE.finditer(question or "")]
    found += [m.group(1) for m in _WORK_ON.finditer(question or "")]
    out = []
    for raw in found:
        words = [w for w in _norm(raw).split() if w not in _NOT_A_NAME]
        while words and words[-1] in _NOT_A_NAME:
            words.pop()
        if words and len(" ".join(words)) >= 4:
            proper = any(w[:1].isupper() for w in raw.split() if w.lower() not in _NOT_A_NAME)
            out.append((" ".join(words), proper))
    return out


def _named_case(conn, question: str, member_id: str | None) -> tuple[list[dict], str, list[dict], bool]:
    """Matters the question names by their title. Returns (matters, confidence, ask_options, named).

    ``named`` is True when the question plainly names a case: if nothing accessible matches, the caller searches
    firm-wide rather than guessing from loose word matches (it may be a matter this member cannot see).
    """
    from app.km.resolver import _accessible_ids, _get_index, _short_title

    idx = _get_index(conn)
    allowed = _accessible_ids(conn, member_id)
    qn = _norm(question)
    names = _names(question)
    shorts: dict[str, str] = {}
    fulls: dict[str, str] = {}
    for mid, meta in idx.meta.items():
        if mid in allowed:
            fulls[mid] = _norm(meta["title"])
            shorts[mid] = _norm(_short_title(meta["title"]))

    def matters(ids: list[str]) -> list[dict]:
        return _accessible(conn, sorted(ids), member_id)

    full_hits = [mid for mid, f in fulls.items() if f != shorts[mid] and len(f) > 14 and f in qn]
    if full_hits:
        return matters(full_hits), HIGH, [], True

    # Short titles quoted in the question: several words, or one word that is itself the name used.
    name_text = " ".join(f" {n} " for n, _ in names)
    quoted = {mid: t for mid, t in shorts.items()
              if t in qn and (len(t.split()) >= 2 and len(t) > 10 or t in name_text)}
    if quoted:
        picked: set[str] = set()
        for phrase in sorted(set(quoted.values()), key=len, reverse=True):
            if any(phrase in shorts[m] for m in picked):
                continue  # "chorzow factory" inside an already chosen "chorzow factory indemnities"
            group = [m for m, t in shorts.items() if t == phrase]
            phases = [m for m, t in shorts.items() if t.startswith(phrase) and t != phrase
                      and idx.meta[m]["client_name"] == idx.meta[group[0]]["client_name"]]
            if not any(t != phrase and t.startswith(phrase) for t in quoted.values()):
                group += phases  # "the Chorzow Factory judgment": the case and its later phases
            if len(group) > 8:  # a series ("UN Security Council resolutions"): narrow by a year in the question
                years = set(re.findall(r"\b(1[89]\d\d|20\d\d)\b", question or ""))
                group = [m for m in group if years & set(re.findall(r"\b\d{4}\b", fulls[m]))]
            picked.update(group)
        if 0 < len(picked) <= 8:
            return matters(list(picked)), HIGH, [], True

    for name, proper in names:
        # The whole name inside a title, or (for a short name) one of its words.
        tokens = [name] + ([w for w in sorted(name.split(), key=len, reverse=True)
                            if len(w) >= 4 and w != name and not w.isdigit() and not any(c.isdigit() for c in w)]
                           if len(name.split()) <= 3 else [])
        for token in tokens:
            hits = [m for m, t in shorts.items() if f" {token} " in t]
            if not hits:
                continue
            distinct = sorted({shorts[m] for m in hits}, key=len)
            base = distinct[0]
            one_case = (len({idx.meta[m]["client_name"] for m in hits}) == 1
                        and all(t.startswith(base) for t in distinct) and len(hits) <= 8)
            if len(distinct) > 1 and not one_case:
                return [], "", matters(hits)[:6], True
            # One case. Several words of its title are enough; a single word only when written as a name that
            # starts the title ("the Lotus judgment", not "the electricity appeal" or "the CERC matter").
            if token == name and len(name.split()) >= 2:
                return matters(hits), HIGH if len(distinct) == 1 else MEDIUM, [], True
            if proper and base.startswith(f" {token} ") and _belongs_to_one_client(idx, token, hits):
                return matters(hits), HIGH if token == name and len(distinct) == 1 else MEDIUM, [], True
            break
    # A capitalised word that starts the title of exactly one case ("Acme", "Wimbledon").
    starts: dict[str, set[str]] = {}
    for mid, t in shorts.items():
        starts.setdefault(t.split()[0], set()).add(mid)
    for m in _PROPER_WORD.finditer(question or ""):
        ids = starts.get(m.group(1).lower(), set())
        distinct = {shorts[i] for i in ids}
        if ids and len(ids) <= 8 and _belongs_to_one_client(idx, m.group(1).lower(), ids) \
                and all(t.startswith(min(distinct, key=len)) for t in distinct):
            return matters(list(ids)), MEDIUM, [], True
    return [], "", [], any(proper for _, proper in names)


def _belongs_to_one_client(idx: Any, word: str, ids: Any) -> bool:
    """True when every matter whose title, client or opposing party contains ``word`` is the same client's as
    ``ids``: "Acme" or "Wimbledon" point at one case; "Electricity" appears across many clients' matters."""
    stem = word[:7]
    clients = {idx.meta[i]["client_name"] for i in ids}
    if len(clients) != 1:
        return False
    for mid, fields in idx.fields.items():
        if stem in fields["title"] or stem in fields["client"] or stem in fields["opposing"]:
            if idx.meta[mid]["client_name"] not in clients:
                return False
    return True


def _ask_for(options: list[dict]) -> dict[str, Any]:
    return {
        "question": "Which matter do you mean?",
        "options": [{"kind": "matter", "value": m["matter_id"], "label": m.get("title") or _shown(m),
                     "detail": " · ".join(x for x in (m.get("matter_number"), m.get("client_name")) if x)}
                    for m in options]
        + [{"kind": "firm", "value": "", "label": "All matters I can access", "detail": ""}],
    }


def _previous_scope(previous: dict[str, Any] | None) -> dict[str, Any] | None:
    scope = (previous or {}).get("scope") or {}
    if scope.get("kind") in ("matter", "client") and scope.get("matter_ids") and scope.get("source") != "lawyer":
        return scope
    return None


def plan_scope(
    conn,
    question: str,
    *,
    member_id: str | None,
    conversation_matter: str | None = None,
    workspace: dict[str, str] | None = None,
    attached_now: bool = False,
    attached_before: bool = False,
    choice: dict[str, Any] | None = None,
    previous: dict[str, Any] | None = None,
    ms: dict[str, float] | None = None,
) -> tuple[ScopeChoice, dict[str, Any] | None]:
    """The scope for this turn, and a question to ask instead of guessing (or None)."""
    from app.km.docket import pin_docket
    from app.km.intent import classify as km_intent
    from app.km.resolver import resolve_matter
    from app.km.scope import client_named_in, resolve_scope

    ms = ms if ms is not None else {}
    q = (question or "").strip()
    has_attachments = attached_now or attached_before

    if workspace:
        return ScopeChoice("workspace", [], workspace.get("label") or workspace["id"], HIGH,
                           "This conversation belongs to a workspace.", "workspace"), None
    if choice:
        return _scope_from_choice(conn, choice, member_id, has_attachments), None

    t = time.perf_counter()
    named = resolve_scope(conn, q, None, member_id)  # codes, matter/document numbers, "CODE: question"
    named_matters = [_matter_dict(m) for m in named.matters]
    ms["codes_ms"] = round((time.perf_counter() - t) * 1000, 1)

    if conversation_matter:
        matters = _accessible(conn, [conversation_matter], member_id)
        if matters:
            scope = ScopeChoice("matter", [conversation_matter], _label(matters), HIGH,
                                "This conversation is limited to this matter.", "conversation", matters)
            others = [m for m in named_matters if m["matter_id"] != conversation_matter]
            if others:
                scope.note = (f"The question names {_label(others)}, but this conversation is limited to "
                              f"{_label(matters)}. Change the scope to search it.")
            return scope, None

    if named_matters:
        how = {"inline_document": "The question names a document in this matter.",
               "prefix_client": "The question starts with the client's name."}.get(
            named.method, "The question names this matter.")
        if named.kind == "client":
            return ScopeChoice("client", named.matter_ids, named.label, HIGH, how, "text", named_matters,
                               client=named.label), None
        return ScopeChoice("matter", named.matter_ids, _label(named_matters), HIGH, how, "text", named_matters), None

    t = time.perf_counter()
    titled, _copies, docket = pin_docket(conn, q, member_id)
    ms["docket_ms"] = round((time.perf_counter() - t) * 1000, 1)
    if titled and docket:
        matters = [_matter_dict(titled[0])]
        return ScopeChoice("matter", [matters[0]["matter_id"]], _label(matters), HIGH,
                           f"The question names proceeding {docket.label}.", "docket", matters), None

    if attached_now and _DEICTIC.search(q):
        return ScopeChoice("attachments", label="Attached files only", confidence=HIGH, source="text",
                           why="The question is about the files attached to it."), None

    t = time.perf_counter()
    intent = km_intent(q)
    client_matters, client = client_named_in(conn, q, member_id)
    ms["client_ms"] = round((time.perf_counter() - t) * 1000, 1)
    if client_matters and intent.matter_list:
        matters = [_matter_dict(m) for m in client_matters]
        if len(matters) == 1:
            return ScopeChoice("matter", [matters[0]["matter_id"]], _label(matters), HIGH,
                               f"{client} has one matter you can access.", "text", matters), None
        return ScopeChoice("client", [m["matter_id"] for m in matters], client, HIGH,
                           f"The question asks about the client {client}.", "text", matters, client=client), None
    t = time.perf_counter()
    by_name, name_confidence, options, named_a_case = _named_case(conn, q, member_id)
    ms["names_ms"] = round((time.perf_counter() - t) * 1000, 1)
    if by_name:
        why = "The question names this matter." if len(by_name) == 1 else (
            f"The question names a case the firm holds as {len(by_name)} matters."
            if len({_shown(m) for m in by_name}) == 1 or name_confidence == MEDIUM else "The question names these matters.")
        return ScopeChoice("matter", [m["matter_id"] for m in by_name], _label(by_name), name_confidence, why, "text",
                           by_name), None
    if len(options) == 1:
        return ScopeChoice("matter", [options[0]["matter_id"]], _label(options), MEDIUM,
                           "Only one matter you can access has that name.", "text", options), None
    if options:
        return ScopeChoice(confidence=LOW, source="text", why="Several matters you can access have that name.",
                           matters=options), _ask_for(options)

    if named_a_case:
        # A case named in the question matches nothing this member can open: search firm-wide, never guess from
        # looser word matches (and say the same whether or not such a matter exists).
        return ScopeChoice(why="No matter you can access has that name, so every matter you can access is searched.",
                           source="text"), None

    carried = _previous_scope(previous)
    mentions = bool(_NAMES_A_MATTER.search(q))
    t = time.perf_counter()
    resolution = resolve_matter(conn, q, member_id)
    ms["resolver_ms"] = round((time.perf_counter() - t) * 1000, 1)

    family, family_confidence = _case_family(conn, q, resolution, member_id, mentions)
    if family:
        return ScopeChoice("matter", [m["matter_id"] for m in family], _label(family), family_confidence,
                           f"The question describes a case the firm holds as {len(family)} matters.", "resolver",
                           family), None

    # A word match narrows the search only when the question plainly means one matter ("the case where Germany went
    # against Poland"); a legal term shared with one matter's facts ("force majeure") is not a reason to.
    if resolution.resolved and mentions:
        matters = _with_forum_fields(conn, resolution.resolved, member_id)
        if matters:
            return ScopeChoice("matter", [m["matter_id"] for m in matters], _label(matters), MEDIUM,
                               "The question's names and facts match this matter best.", "resolver", matters), None

    if carried:
        matters = _accessible(conn, list(carried["matter_ids"]), member_id)
        if matters:
            kind = "client" if carried.get("kind") == "client" else "matter"
            label = (carried.get("client") or _label(matters)) if kind == "client" else _label(matters)
            return ScopeChoice(kind, [m["matter_id"] for m in matters], label, MEDIUM,
                               "Continuing with the scope of your earlier question.", "earlier_turn", matters,
                               client=carried.get("client")), None

    if mentions and resolution.method == "ambiguous":
        close = [c for c in resolution.candidates if c["score"] >= resolution.top_score - 0.15][:4]
        options = _with_forum_fields(conn, close, member_id)
        if len(options) >= 2:
            return ScopeChoice(confidence=LOW, source="resolver", why="Several matters fit the question equally well.",
                               matters=options), _ask_for(options)

    if attached_now:
        return ScopeChoice("attachments", label="Attached files only", confidence=MEDIUM, source="text",
                           why="Files are attached and no matter is named, so the answer works from them."), None
    if has_attachments and _DEICTIC.search(q):
        return ScopeChoice("attachments", label="Attached files only", confidence=MEDIUM, source="earlier_turn",
                           why="The question refers to the files attached earlier in this conversation."), None
    return ScopeChoice(), None


# ---------------------------------------------------------------------------
# Optional small-model stage for mode and deliverable
# ---------------------------------------------------------------------------

_CLASSIFIER_PROMPT = """\
You label one question a lawyer asked a legal assistant. Reply with JSON only:
{"mode": "cite"|"reason"|"research"|"review", "deliverable": "answer"|"memo"|"table"|"edits"|"document"}
mode: cite = facts from the firm's documents, each with a quote; reason = a judgement or advice that needs reasoning;
research = the law and authorities; review = issues or risks in documents.
deliverable: what the lawyer wants back. edits = changes to an existing document; document = a new document.
"""


def model_classifier(question: str) -> dict[str, str] | None:
    """Ask a small model for mode and deliverable. None when not configured, slow, or not valid JSON."""
    from app.config import settings
    from app.llm.chat_gateway import chat_complete, chat_configured

    if not settings.turn_plan_model or not chat_configured():
        return None
    try:
        res = chat_complete(
            [{"role": "system", "content": _CLASSIFIER_PROMPT}, {"role": "user", "content": question[:2000]}],
            model=settings.turn_plan_model, max_tokens=60, json_mode=True,
            timeout=settings.turn_plan_model_timeout,
        )
        data = json.loads(res.get("content") or "{}")
    except Exception as exc:  # the planner never fails a turn
        log.info("turn plan classifier skipped: %s", exc)
        return None
    out = {}
    if data.get("mode") in MODES:
        out["mode"] = data["mode"]
    if data.get("deliverable") in DELIVERABLES:
        out["deliverable"] = data["deliverable"]
    return out or None


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def plan_turn(
    conn,
    question: str,
    *,
    member_id: str | None,
    conversation_matter: str | None = None,
    workspace: dict[str, str] | None = None,
    attached_now: bool = False,
    attached_before: bool = False,
    choices: dict[str, Any] | None = None,
    previous: dict[str, Any] | None = None,
    classifier: Callable[[str], dict[str, str] | None] | None = model_classifier,
) -> TurnPlan:
    """Plan one turn. ``choices`` are the lawyer's own settings ({scope: {kind, value}, mode, forum}); each one
    present wins over anything inferred. ``previous`` is the earlier turn's plan event (for follow-ups)."""
    started = time.perf_counter()
    choices = choices or {}
    plan = TurnPlan()

    plan.scope, plan.ask = plan_scope(
        conn, question, member_id=member_id, conversation_matter=conversation_matter, workspace=workspace,
        attached_now=attached_now, attached_before=attached_before, choice=choices.get("scope"),
        previous=previous, ms=plan.ms,
    )

    plan.mode, plan.deliverable = classify_wording(question)
    if classifier and (plan.mode.confidence != HIGH or plan.deliverable.confidence != HIGH) \
            and not choices.get("mode"):
        t = time.perf_counter()
        got = classifier(question) or {}
        plan.ms["classifier_ms"] = round((time.perf_counter() - t) * 1000, 1)
        if got.get("mode") and plan.mode.confidence != HIGH:
            plan.mode = ModeChoice(got["mode"], MEDIUM, "Judged from the question as a whole.", "model")
        if got.get("deliverable") and plan.deliverable.confidence != HIGH:
            plan.deliverable = DeliverableChoice(got["deliverable"], MEDIUM, "Judged from the question as a whole.",
                                                 "model")
    if choices.get("mode") in MODES:
        plan.mode = ModeChoice(choices["mode"], HIGH, "You chose this mode.", "lawyer")

    chosen_forum = choices.get("forum")
    if chosen_forum in LEGAL_SYSTEMS:
        plan.forum = ForumChoice(chosen_forum, None, _SYSTEM_LABEL[chosen_forum], HIGH,
                                 "You chose this legal system.", "lawyer")
    elif chosen_forum == "none":
        plan.forum = ForumChoice(why="You chose no particular forum.", source="lawyer")
    else:
        from_scope = (_forum_from_matters(plan.scope.matters, plan.scope.confidence)
                      if plan.scope.kind in ("matter", "client") else None)
        plan.forum = forum_in_text(question) or from_scope or ForumChoice()

    research = plan.mode.value == "research" or plan.deliverable.value == "memo" or plan.forum.source == "text"
    web, web_why = plan_web(conn, question, plan.scope.matter_ids, choices.get("web")) if conn is not None else ("off", "")
    plan.sources = {
        "firm": plan.scope.kind != "attachments",
        "authorities": research,
        "attachments": attached_now or attached_before,
        "web": web,
        "web_why": web_why,
    }
    plan.ms["total_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return plan


def previous_plan(history: list[Any]) -> dict[str, Any] | None:
    """The plan of the latest earlier assistant turn, from its saved events."""
    for msg in reversed(history or []):
        if getattr(msg, "role", None) != "assistant":  # MessageRole is a str enum
            continue
        for event in getattr(msg, "events", None) or []:
            if isinstance(event, dict) and event.get("type") == "turn_plan":
                return event
    return None


def turn_note(plan: TurnPlan) -> str:
    """What the agent's system prompt is told about this turn's plan (beyond the matter limit it already states)."""
    lines = []
    s = plan.scope
    if s.kind == "client":
        lines.append(f"This turn is limited to the matters of the client {s.client or s.label}: {_label(s.matters)}. "
                     "Searches return only these matters' records.")
    elif s.kind == "matter" and len(s.matters) > 1:
        lines.append(f"This turn is limited to these matters: {_label(s.matters)}.")
    elif s.kind == "attachments":
        lines.append("Answer from the attached files only. Do not search the firm's records unless the user asks.")
    if s.note:
        lines.append(s.note + " Tell the user this in one sentence.")
    if plan.forum.legal_system:
        court = f", {plan.forum.court}" if plan.forum.court else ""
        lines.append(f"Forum for this answer: {_SYSTEM_LABEL.get(plan.forum.legal_system, plan.forum.legal_system)}"
                     f"{court}. Pass legal_system=\"{plan.forum.legal_system}\" to research tools.")
    if plan.sources.get("web") == "on":
        lines.append("You may search the web (search_web, then read_web_page) for current outside facts; prefer "
                     "official publishers; never put a client's, party's, person's or matter's name in a query.")
    elif plan.sources.get("web") == "suggest":
        lines.append("Web research is available but was not run. If current outside facts would help, say so in "
                     "one sentence and offer to search the web.")
    if plan.deliverable.value == "memo":
        lines.append("The user wants a memo: use headings.")
    elif plan.deliverable.value == "table":
        lines.append("The user wants the result as a table.")
    elif plan.deliverable.value == "presentation":
        lines.append("The user wants slides: build them with create_presentation, one point per slide, with "
                     "speaker notes and the documents each slide relies on.")
    elif plan.deliverable.value == "document":
        lines.append("The user wants a new document: draft it and offer it as a Word document.")
    elif plan.deliverable.value == "edits":
        lines.append("The user wants changes to a document: propose them as edits.")
    return ("\n\nTHIS TURN:\n" + "\n".join(f"- {line}" for line in lines)) if lines else ""
